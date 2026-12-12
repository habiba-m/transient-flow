#!/usr/bin/env python3
"""Package trained models and a few test runs for the web app (CPU inference, no CFD needed).

    python export_app_data.py --config configs/final.json \
        --model baseline=/scratch/.../runs/final/baseline \
        --model physics=/scratch/.../runs/final/physics \
        --model full=/scratch/.../runs/datasetB:configs/datasetB.json \
        --out ../backend/flow_model

Every --model is NAME=RUN_DIR[:CONFIG] (RUN_DIR/ae/best.pt, plus RUN_DIR/dyn/best.pt if it exists;
CONFIG, when given, supplies that model's train/val/test split so the app can label each run).

Writes <out>/
  checkpoints/<name>.pt         weights + normalizer + model config (no machine paths)
  checkpoints/<name>_dyn.pt     latent propagator, if the run has one
  data/<run>.npz                for every exported snapshot: the exact encoder input rows (same
                                seed as evaluate.py), the CFD on the z = 0 slice grid, the inflow
                                schedule of every 5 ms step (for rollout)
  manifest.json                 models, runs, splits and all-cell test NRMSE per model / snapshot
"""
import argparse
import json
from pathlib import Path

import numpy as np
import torch

from parc3d import config
from parc3d.core import FIELDS, encode_rows, load_ae, load_prop, nrmse, predict
from parc3d.data import Dataset
from parc3d.trainers import rollout
from parc3d.viz import Slice

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--config", required=True)
ap.add_argument("--model", action="append", required=True, metavar="NAME=RUN_DIR[:CONFIG]")
ap.add_argument("--runs", default="B_m00_s03_ramp,B_m00_s11_yawstep,B_m00_s19_gust,"
                                  "B_m02_s03_ramp,B_m02_s11_yawstep,B_m02_s19_gust")
ap.add_argument("--frame-stride", type=int, default=10)
ap.add_argument("--n-context", type=int, default=16384)
ap.add_argument("--res", type=float, default=0.01, help="slice pixel size [m]")
ap.add_argument("--out", required=True)
args = ap.parse_args()

cfg = config.load(args.config)
dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
out = Path(args.out)
(out / "checkpoints").mkdir(parents=True, exist_ok=True)
(out / "data").mkdir(parents=True, exist_ok=True)
run_names = [r for r in args.runs.split(",") if r]

# ---------------- models ----------------
models = {}
for spec in args.model:
    name, _, rest = spec.partition("=")
    run_dir, _, split_cfg = rest.partition(":")
    run_dir = Path(run_dir)
    ae, norm, ck = load_ae(run_dir / "ae" / "best.pt", dev)
    entry = dict(file=f"checkpoints/{name}.pt", step=int(ck.get("step", 0)),
                 val_nrmse=float(ck.get("val_nrmse", float("nan"))),
                 n_params=int(sum(p.numel() for p in ae.parameters())),
                 encoder=ck["model_cfg"].get("encoder", "supernode"),
                 mirror=float(ck["config"]["ae"].get("mirror", 0.0)),
                 steps=int(ck["config"]["ae"]["steps"]), dyn_file=None)
    torch.save(dict(model=ck["model"], norm=ck["norm"], model_cfg=ck["model_cfg"], step=entry["step"]),
               out / entry["file"])
    log = run_dir / "ae" / "log.csv"
    if log.exists():
        import csv
        with open(log) as fh:
            entry["log"] = [{k: float(v) for k, v in row.items()} for row in csv.DictReader(fh)]
    prop = None
    dyn = run_dir / "dyn" / "best.pt"
    if dyn.exists():
        prop, dck = load_prop(dyn, dev)
        entry["dyn_file"] = f"checkpoints/{name}_dyn.pt"
        torch.save(dict(prop=dck["prop"], model_cfg=dck["model_cfg"], step=int(dck.get("step", 0))),
                   out / entry["dyn_file"])
    # which split each exported run belongs to, for this model
    scfg = config.load(split_cfg) if split_cfg else ck["config"]
    spec_s = scfg["data"].get("splits") or {}
    if scfg["data"].get("splits_file") and Path(scfg["data"]["splits_file"]).exists():
        spec_s = json.loads(Path(scfg["data"]["splits_file"]).read_text())
    import fnmatch
    entry["split"] = {r: next((s for s in ("train", "val", "test")
                               if any(fnmatch.fnmatch(r, p) for p in spec_s.get(s, []))), "unused")
                      for r in run_names}
    models[name] = dict(entry=entry, ae=ae, norm=norm, prop=prop)
    print(f"model {name}: {entry['n_params'] / 1e6:.2f} M params, step {entry['step']}, "
          f"propagator {'yes' if prop else 'no'}", flush=True)

# ---------------- runs ----------------
first = next(iter(models.values()))
# load every case of the config (same pools, hence the same encoder inputs, as evaluate.py)
ds = Dataset(cfg, dev, normalizer=first["norm"], need_splits=False)
runs_meta = []
for i in [ds.index[n] for n in run_names]:
    r = ds.runs[i]
    ks = list(range(0, r.T, args.frame_stride))
    if ks[-1] != r.T - 1:
        ks.append(r.T - 1)
    sl = Slice(r.xyz, res=args.res)
    ctx, gt_grid = [], []
    for k in ks:
        gen = torch.Generator(device=ds.device).manual_seed(0)              # = core.encode_frame
        ctx.append(ds.context(i, k, args.n_context, gen).cpu().numpy())
        gt_grid.append(sl.cfd(r.frame(k)))
    np.savez_compressed(out / "data" / f"{r.name}.npz",
                        frames=np.array(ks), times=r.times, fs=r.fs,
                        context=np.stack(ctx).astype(np.float32),
                        gt=np.stack(gt_grid).astype(np.float16),
                        fluid=sl.fluid, extent=np.array(sl.extent), shape=np.array(sl.shape))

    # all-cell NRMSE of every model at every exported snapshot (GPU, full native mesh)
    metrics = {}
    for name, m in models.items():
        cond_m = torch.from_numpy(m["norm"].cond(r)).to(dev)
        fs_t = torch.from_numpy(r.fs).to(dev)
        rec, ro = [], []
        zs_roll = None
        if m["prop"] is not None:
            with torch.no_grad():
                z0 = encode_rows(m["ae"], m["norm"], torch.from_numpy(ctx[0]).to(dev)[None],
                                 fs_t[ks[0]:ks[0] + 1], cond_m[ks[0]:ks[0] + 1])
                zs_roll = rollout(m["prop"], z0, cond_m[ks[0]:][None])[0]
        for j, k in enumerate(ks):
            gt = r.frame(k)
            with torch.no_grad():
                z = encode_rows(m["ae"], m["norm"], torch.from_numpy(ctx[j]).to(dev)[None],
                                fs_t[k:k + 1], cond_m[k:k + 1])
            rec.append(nrmse(predict(m["ae"], m["norm"], z, gt[:, :3], fs_t[k]), gt[:, 3:7],
                             m["norm"].u_ref).tolist())
            if zs_roll is not None:
                ro.append(nrmse(predict(m["ae"], m["norm"], zs_roll[k - ks[0]:k - ks[0] + 1], gt[:, :3], fs_t[k]),
                                gt[:, 3:7], m["norm"].u_ref).tolist())
        metrics[name] = dict(recon=rec, rollout=ro or None)
        print(f"  {r.name} {name:16s} recon NRMSE " +
              " ".join(f"{f} {x:.3f}" for f, x in zip(FIELDS, np.mean(rec, 0))), flush=True)
    yaw = np.degrees(np.arctan2(r.fs[:, 0], r.fs[:, 1]))
    runs_meta.append(dict(name=r.name, mesh=r.mesh, flow=r.flow, n_cells=int(r.N), frames=ks,
                          times=[float(r.times[k]) for k in ks],
                          speed=[float(np.linalg.norm(r.fs[k])) for k in ks],
                          yaw=[float(yaw[k]) for k in ks],
                          file=f"data/{r.name}.npz", nrmse_all_cells=metrics))
    print(f"exported {r.name}: {len(ks)} snapshots", flush=True)

manifest = dict(fields=list(FIELDS), n_context=args.n_context,
                models={n: m["entry"] for n, m in models.items()}, runs=runs_meta)
(out / "manifest.json").write_text(json.dumps(manifest, indent=1))
print("wrote", out, flush=True)
