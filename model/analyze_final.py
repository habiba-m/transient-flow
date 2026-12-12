#!/usr/bin/env python3
"""Final comparison: baseline vs mirror augmentation vs Physics-Attention encoder (vs both).

    python analyze_final.py --config configs/final.json --root /scratch/.../runs/final

Reads <root>/<variant>/ae/{best.pt, log.csv} and <root>/<variant>/eval/metrics.csv and writes
<root>/summary/:
  results.md / results.json   test NRMSE by group (with and without the s11 yaw step), unseen-mesh
                              gap, cost, mirror-consistency, wake-lean diagnostic
  test_nrmse.png              grouped bars per field and variant
  training_curves.png         training loss and validation NRMSE vs step
  wake_lean.png               mean lateral velocity in the wake: CFD vs each model (failure analysis)

Two diagnostics run on the GPU here:
  mirror consistency  predict(mirror(input)) vs mirror(predict(input)) on all cells: a model that
                      respects the x -> -x symmetry of the problem gives 0
  wake lean           mean u in the near wake (0.6 < y < 2.5, |x| < 0.4, |z| < 0.3 m) at the last
                      snapshot, CFD vs prediction: at zero yaw the CFD wake leans by a mesh-dependent
                      symmetry break that no model can know from the inflow
"""
import argparse
import csv
import json
import re
from pathlib import Path

import numpy as np
import torch

from parc3d import config
from parc3d.core import FIELDS, encode_rows, load_ae, nrmse, predict
from parc3d.data import Dataset
from parc3d.viz import plt

VARIANTS = ("baseline", "mirror", "physics", "physics_mirror")
LABEL = {"baseline": "supernode (baseline)", "mirror": "supernode + mirror",
         "physics": "Physics-Attention", "physics_mirror": "Physics-Attention + mirror"}
HELD = ("s03_ramp", "s11_yawstep", "s19_gust")
GROUPS = {
    "seen mesh m00, new schedules": [f"B_m00_{s}" for s in HELD],
    "never-seen m02, new schedules": [f"B_m02_{s}" for s in HELD],
    "never-seen m02, training schedules": [f"B_m02_{s}" for s in ("s00_ramp", "s08_yawstep", "s16_gust")],
    "seen m00, new, without s11": ["B_m00_s03_ramp", "B_m00_s19_gust"],
    "never-seen m02, new, without s11": ["B_m02_s03_ramp", "B_m02_s19_gust"],
}
SEEN, UNSEEN = "seen m00, new, without s11", "never-seen m02, new, without s11"
WAKE_RUNS = ["B_m00_s03_ramp", "B_m02_s03_ramp", "B_m00_s19_gust", "B_m02_s19_gust",
             "B_m02_s00_ramp", "B_m02_s16_gust", "B_m00_s11_yawstep", "B_m02_s11_yawstep"]

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--config", default="configs/final.json")
ap.add_argument("--root", default="/scratch/crv4jj/parc3d_v2/runs/final")
ap.add_argument("--logs", default="logs")
ap.add_argument("--frame-stride", type=int, default=20, help="snapshots used by the GPU diagnostics")
args = ap.parse_args()
cfg = config.load(args.config)
root = Path(args.root)
out = root / "summary"
out.mkdir(parents=True, exist_ok=True)
variants = [v for v in VARIANTS if (root / v / "eval" / "metrics.csv").exists()]
print("variants:", variants, flush=True)
dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")


def read_csv(path):
    with open(path) as fh:
        return list(csv.DictReader(fh))


# ---------------- test metrics from evaluate.py ----------------
res = {}
for v in variants:
    d = root / v
    r = dict(groups={}, gap={})
    rows = read_csv(d / "eval" / "metrics.csv")
    for g, names in GROUPS.items():
        sel = [x for x in rows if x["run"] in names and x["mode"] == "recon"]
        r["groups"][g] = {f: float(np.mean([float(x[f"nrmse_{f}"]) for x in sel])) for f in FIELDS}
    for f in FIELDS:
        r["gap"][f] = r["groups"][UNSEEN][f] / r["groups"][SEEN][f]
    r["per_run"] = {}
    for name in sorted({x["run"] for x in rows}):
        sel = [x for x in rows if x["run"] == name and x["mode"] == "recon"]
        r["per_run"][name] = {f: float(np.mean([float(x[f"nrmse_{f}"]) for x in sel])) for f in FIELDS}
    log = read_csv(d / "ae" / "log.csv")
    best = min(log, key=lambda x: float(x["val_nrmse"]))
    r["best_step"], r["best_val_nrmse"] = int(best["step"]), float(best["val_nrmse"])
    r["log"] = log
    r["s_per_step"] = r["train_minutes"] = None
    for lf in sorted(Path(args.logs).glob(f"{v}-*.out")):
        s = lf.read_text(errors="replace")
        sp = re.findall(r"([\d.]+) s/step", s)
        tm = re.findall(r"autoencoder done in ([\d.]+) min", s)
        if sp:
            r["s_per_step"] = float(np.median([float(x) for x in sp]))
        if tm:
            r["train_minutes"] = float(tm[-1])
    res[v] = r

# ---------------- GPU diagnostics ----------------
first_ae, norm0, _ = load_ae(root / variants[0] / "ae" / "best.pt", dev)
ds = Dataset(cfg, dev, normalizer=norm0, verbose=False)
n_ctx = cfg["ae"]["n_context"][1]
SR = torch.tensor([-1, 1, 1, -1, 1, 1, 1.0], device=dev)


def wake_mask(xyz):
    return (xyz[:, 1] > 0.6) & (xyz[:, 1] < 2.5) & (np.abs(xyz[:, 0]) < 0.4) & (np.abs(xyz[:, 2]) < 0.3)


wake = {"cfd": {}}
for v in variants:
    ae, norm, _ = load_ae(root / v / "ae" / "best.pt", dev)
    mc, mirr_acc, wl = [], [], {}
    for name in sorted(set(GROUPS["seen mesh m00, new schedules"] + GROUPS["never-seen m02, new schedules"]) | set(WAKE_RUNS)):
        i = ds.index[name]
        run = ds.runs[i]
        cond = torch.from_numpy(norm.cond(run)).to(dev)
        ks = list(range(0, run.T, args.frame_stride))
        if name in WAKE_RUNS:
            ks = sorted(set(ks) | {run.T - 1})
        for k in ks:
            gen = torch.Generator(device=dev).manual_seed(0)
            rows = ds.context(i, k, n_ctx, gen)[None]
            fs = ds.fs[i][k:k + 1]
            gt = run.frame(k)
            with torch.no_grad():
                z = encode_rows(ae, norm, rows, fs, cond[k:k + 1])
                p = predict(ae, norm, z, gt[:, :3], fs[0])
                if k == run.T - 1 and name in WAKE_RUNS:
                    m = wake_mask(gt[:, :3])
                    wl[name] = float(p[m, 0].mean())
                    wake["cfd"][name] = float(gt[m, 0].mean())
                if k % args.frame_stride == 0:
                    sf = torch.tensor([-1, 1, 1.0], device=dev)
                    sc = torch.tensor([-1, 1, 1, -1, 1, 1.0], device=dev)
                    zm = encode_rows(ae, norm, rows * SR, fs * sf, cond[k:k + 1] * sc)
                    xm = gt[:, :3] * np.array([-1, 1, 1], np.float32)
                    pm = predict(ae, norm, zm, xm, fs[0] * sf)
                    pm_back = pm * np.array([-1, 1, 1, 1], np.float32)     # map back: u -> -u
                    ref = np.array([norm.u_ref] * 3 + [0.5 * norm.u_ref ** 2])
                    mc.append(np.sqrt(((pm_back - p) ** 2).mean(0)) / ref)
                    gtm = gt[:, 3:7] * np.array([-1, 1, 1, 1], np.float32)
                    mirr_acc.append(nrmse(pm, gtm, norm.u_ref))
    res[v]["mirror_consistency"] = dict(zip(FIELDS, np.mean(mc, 0).round(5).tolist()))
    res[v]["nrmse_on_mirrored_test_inputs"] = dict(zip(FIELDS, np.mean(mirr_acc, 0).round(4).tolist()))
    wake[v] = wl
    print(f"{v}: mirror consistency {res[v]['mirror_consistency']}", flush=True)

# ---------------- figures ----------------
groups_plot = ["seen m00, new, without s11", "never-seen m02, new, without s11",
               "never-seen m02, training schedules", "seen mesh m00, new schedules"]
fig, ax = plt.subplots(1, 4, figsize=(17, 4))
w = 0.8 / len(variants)
for j, f in enumerate(FIELDS):
    for vi, v in enumerate(variants):
        ax[j].bar(np.arange(len(groups_plot)) + (vi - (len(variants) - 1) / 2) * w,
                  [res[v]["groups"][g][f] for g in groups_plot], w, label=LABEL[v])
    ax[j].set_xticks(range(len(groups_plot)), ["m00\nnew", "m02\nnew", "m02\ntrain sched.", "m00 new\n+ s11"], fontsize=8)
    ax[j].set_title(f"{f}: test NRMSE (all cells)")
ax[0].legend(fontsize=7)
fig.tight_layout(); fig.savefig(out / "test_nrmse.png", dpi=150); plt.close(fig)

fig, ax = plt.subplots(1, 2, figsize=(12, 4))
for v in variants:
    log = res[v]["log"]
    st = [int(x["step"]) for x in log]
    ax[0].plot(st, [float(x["rec"]) for x in log], label=LABEL[v])
    ax[1].plot(st, [float(x["val_nrmse"]) for x in log], label=LABEL[v])
ax[0].set_yscale("log"); ax[0].set_title("training reconstruction loss (normalized MSE)")
ax[1].set_title("validation NRMSE (all cells, mesh m01, new schedules)")
for x in ax:
    x.set_xlabel("step"); x.legend(fontsize=8)
fig.tight_layout(); fig.savefig(out / "training_curves.png", dpi=150); plt.close(fig)

fig, ax = plt.subplots(figsize=(11, 4))
names = [n for n in WAKE_RUNS if n in wake["cfd"]]
w = 0.8 / (len(variants) + 1)
ax.bar(np.arange(len(names)) - 0.4 + w / 2, [wake["cfd"][n] for n in names], w, color="k", label="CFD")
for vi, v in enumerate(variants):
    ax.bar(np.arange(len(names)) - 0.4 + w * (vi + 1.5), [wake[v].get(n, np.nan) for n in names], w, label=LABEL[v])
ax.axhline(0, color="0.5", lw=0.8)
ax.set_xticks(range(len(names)), [n.replace("B_", "").replace("_", "\n", 1) for n in names], fontsize=8)
ax.set_ylabel("mean u in near wake [m/s]"); ax.legend(fontsize=7, ncol=3)
ax.set_title("Wake lean at t = 550 ms: CFD vs prediction (yaw-step runs lean strongly by design)")
fig.tight_layout(); fig.savefig(out / "wake_lean.png", dpi=150); plt.close(fig)

# ---------------- tables ----------------
L = ["# Final comparison", "", "Test reconstruction NRMSE on every cell (every 10th snapshot). Lower is better.", ""]
L += ["| variant | group | u | v | w | p |", "|---|---|---|---|---|---|"]
for v in variants:
    for g in GROUPS:
        L.append(f"| {LABEL[v]} | {g} | " + " | ".join(f"{res[v]['groups'][g][f]:.4f}" for f in FIELDS) + " |")
L += ["", "Unseen-mesh gap = NRMSE(m02) / NRMSE(m00), new schedules without s11 (1.0 = no gap); cost.", "",
      "| variant | u | v | w | p | best val NRMSE (step) | s/step | train min |", "|---|---|---|---|---|---|---|---|"]
for v in variants:
    r = res[v]
    L.append(f"| {LABEL[v]} | " + " | ".join(f"{r['gap'][f]:.2f}" for f in FIELDS)
             + f" | {r['best_val_nrmse']:.4f} ({r['best_step']}) | {r['s_per_step'] or float('nan'):.3f}"
             + f" | {r['train_minutes'] or float('nan'):.1f} |")
L += ["", "Mirror consistency: RMS of mirror(predict(x)) - predict(mirror(x)) / reference scale (0 = symmetric).",
      "NRMSE on mirrored test inputs: the same test snapshots reflected x -> -x (a valid, unseen flow).", "",
      "| variant | consistency u | v | w | p | mirrored NRMSE u | v | w | p |", "|---|---|---|---|---|---|---|---|---|"]
for v in variants:
    a, b = res[v]["mirror_consistency"], res[v]["nrmse_on_mirrored_test_inputs"]
    L.append(f"| {LABEL[v]} | " + " | ".join(f"{a[f]:.4f}" for f in FIELDS) + " | "
             + " | ".join(f"{b[f]:.4f}" for f in FIELDS) + " |")
L += ["", "Wake lean: mean u [m/s] in the near wake at the last snapshot.", "",
      "| run | CFD | " + " | ".join(LABEL[v] for v in variants) + " |", "|---|---|" + "---|" * len(variants)]
for n in names:
    L.append(f"| {n} | {wake['cfd'][n]:+.3f} | " + " | ".join(f"{wake[v].get(n, np.nan):+.3f}" for v in variants) + " |")
L += ["", "Per-run test NRMSE (u / v / w / p):", "", "| run | " + " | ".join(LABEL[v] for v in variants) + " |",
      "|---|" + "---|" * len(variants)]
for n in sorted(res[variants[0]]["per_run"]):
    L.append(f"| {n} | " + " | ".join("/".join(f"{res[v]['per_run'][n][f]:.3f}" for f in FIELDS) for v in variants) + " |")
(out / "results.md").write_text("\n".join(L) + "\n")
for v in variants:
    res[v].pop("log")
(out / "results.json").write_text(json.dumps({"variants": res, "wake": wake}, indent=1, default=str))
print("\n".join(L))
print("\nwrote", out)
