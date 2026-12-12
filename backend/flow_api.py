"""Transient-flow prediction API (CPU inference with the trained parc3d models).

    python -m uvicorn backend.flow_api:app --port 8002          # from the repository root

Data comes from backend/flow_model/ (written by model/export_app_data.py):
  manifest.json, checkpoints/<model>.pt [+ <model>_dyn.pt], data/<run>.npz
"""
import base64
import io
import json
import sys
import time
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "model"))
from parc3d.core import encode_rows, nrmse, predict  # noqa: E402
from parc3d.data import Normalizer  # noqa: E402
from parc3d.model import AutoEncoder, Propagator  # noqa: E402

import os
BASE = Path(os.environ.get("FLOW_MODEL_DIR", Path(__file__).resolve().parent / "flow_model"))
DEVICE = torch.device("cpu")
FIELDS = ("u", "v", "w", "p")
MAX_UPLOAD_MB = 50
MAX_POINTS = 65536
torch.set_num_threads(max(1, torch.get_num_threads()))

app = FastAPI(title="AeroGen transient flow prediction")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173",
                   "http://localhost:5174", "http://127.0.0.1:5174"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Human-readable names for the models in the manifest (unknown names are shown as-is).
LABELS = {
    "baseline": "Supernode transformer (baseline)",
    "mirror": "Supernode transformer + mirror augmentation",
    "physics": "Physics-Attention encoder (Transolver-style)",
    "physics_mirror": "Physics-Attention + mirror augmentation",
    "full": "Supernode transformer, full training (150k steps)",
}


# ---------------------------------------------------------------- loading
def _need_manifest():
    path = BASE / "manifest.json"
    if not path.exists():
        raise HTTPException(503, "No exported models found in backend/flow_model/. "
                                 "See the README section 'Model files'.")
    return path


@lru_cache(maxsize=1)
def manifest():
    return json.loads(_need_manifest().read_text())


@lru_cache(maxsize=8)
def load_model(name):
    m = manifest()["models"].get(name)
    if m is None:
        raise HTTPException(404, f"Unknown model {name!r}. Available: {list(manifest()['models'])}")
    ck = torch.load(BASE / m["file"], map_location=DEVICE, weights_only=False)
    ae = AutoEncoder(ck["model_cfg"]).to(DEVICE).eval()
    ae.load_state_dict(ck["model"])
    norm = Normalizer.from_state(ck["norm"])
    prop = None
    if m.get("dyn_file"):
        dck = torch.load(BASE / m["dyn_file"], map_location=DEVICE, weights_only=False)
        prop = Propagator(dck["model_cfg"]).to(DEVICE).eval()
        prop.load_state_dict(dck["prop"])
    return ae, norm, prop


@lru_cache(maxsize=8)
def load_run(name):
    runs = {r["name"]: r for r in manifest()["runs"]}
    if name not in runs:
        raise HTTPException(404, f"Unknown run {name!r}. Available: {list(runs)}")
    with np.load(BASE / runs[name]["file"]) as d:
        data = {k: d[k] for k in d.files}
    data["meta"] = runs[name]
    x0, x1, y0, y1 = data["extent"]
    ny, nx = (int(v) for v in data["shape"])
    X, Y = np.meshgrid(np.linspace(x0, x1, nx), np.linspace(y0, y1, ny))
    data["pixels"] = np.column_stack([X.ravel(), Y.ravel(), np.zeros(X.size)]).astype(np.float32)
    return data


def cond_of(norm, fs, times):
    return torch.from_numpy(norm.cond(SimpleNamespace(fs=fs, times=times, T=len(times))))


def b64(a):
    return base64.b64encode(np.ascontiguousarray(a, np.float32).tobytes()).decode()


def slice_nrmse(pred, gt, fluid, u_ref):
    m = fluid.ravel()
    return nrmse(pred[m], gt[m].astype(np.float32), u_ref).tolist()


# ---------------------------------------------------------------- endpoints
@app.get("/flow/health")
def health():
    ok = (BASE / "manifest.json").exists()
    return {"status": "ok" if ok else "missing_model_files", "model_dir": str(BASE)}


@app.get("/flow/manifest")
def get_manifest():
    m = manifest()
    models = {}
    for k, v in m["models"].items():
        models[k] = {**v, "label": LABELS.get(k, k), "has_rollout": bool(v.get("dyn_file"))}
    return {"fields": m["fields"], "models": models, "runs": m["runs"]}


class PredictRequest(BaseModel):
    model: str
    run: str
    frame: int              # index into the run's exported snapshots
    mode: str = "recon"     # recon | rollout


@app.post("/flow/predict")
@torch.inference_mode()
def predict_slice(req: PredictRequest):
    if req.mode not in ("recon", "rollout"):
        raise HTTPException(400, "mode must be 'recon' or 'rollout'")
    ae, norm, prop = load_model(req.model)
    d = load_run(req.run)
    frames = d["frames"]
    if not 0 <= req.frame < len(frames):
        raise HTTPException(400, f"frame must be between 0 and {len(frames) - 1}")
    if req.mode == "rollout" and prop is None:
        raise HTTPException(400, f"Model {req.model!r} has no trained propagator; use mode 'recon'.")
    k = int(frames[req.frame])
    fs = d["fs"].astype(np.float32)
    cond = cond_of(norm, fs, d["times"])
    fs_t = torch.from_numpy(fs)
    t0 = time.perf_counter()
    if req.mode == "recon":
        ctx = torch.from_numpy(d["context"][req.frame].astype(np.float32))[None]
        z = encode_rows(ae, norm, ctx, fs_t[k:k + 1], cond[k:k + 1])
    else:   # encoder sees only the first exported snapshot; the propagator steps 5 ms at a time
        k0 = int(frames[0])
        ctx = torch.from_numpy(d["context"][0].astype(np.float32))[None]
        z = encode_rows(ae, norm, ctx, fs_t[k0:k0 + 1], cond[k0:k0 + 1])
        for h in range(k0, k):
            z = prop(z, cond[h:h + 1], cond[h + 1:h + 2])
    t_enc = time.perf_counter() - t0
    pred = predict(ae, norm, z, d["pixels"], fs_t[k])
    t_all = time.perf_counter() - t0
    gt = d["gt"][req.frame].reshape(-1, 4).astype(np.float32)
    fluid = d["fluid"]
    pred[~fluid.ravel()] = np.nan
    meta = d["meta"]
    allc = meta["nrmse_all_cells"].get(req.model, {}).get(req.mode)
    return {
        "model": req.model, "run": req.run, "mode": req.mode, "frame": req.frame, "k": k,
        "time_ms": float(d["times"][k] * 1000), "speed": float(np.linalg.norm(fs[k])),
        "yaw_deg": float(np.degrees(np.arctan2(fs[k, 0], fs[k, 1]))),
        "shape": [int(v) for v in d["shape"]], "extent": [float(v) for v in d["extent"]],
        "fluid": base64.b64encode(np.packbits(fluid.ravel()).tobytes()).decode(),
        "pred": b64(pred), "gt": b64(gt),
        "nrmse_slice": slice_nrmse(np.nan_to_num(pred), gt, fluid, norm.u_ref),
        "nrmse_all_cells": allc[req.frame] if allc else None,
        "split": manifest()["models"][req.model]["split"].get(req.run, "unused"),
        "n_context": int(d["context"].shape[1]),
        "seconds": {"encode": round(t_enc, 3), "total": round(t_all, 3)},
    }


@app.get("/flow/encoder/{model}/{run}/{frame}")
@torch.inference_mode()
def encoder_view(model: str, run: str, frame: int):
    """What the encoder 'looks at' near the z = 0 plane: supernode positions (supernode encoder)
    or each point's dominant physics slice in the first Physics-Attention layer."""
    ae, norm, _ = load_model(model)
    d = load_run(run)
    if not 0 <= frame < len(d["frames"]):
        raise HTTPException(400, "frame out of range")
    k = int(d["frames"][frame])
    rows = torch.from_numpy(d["context"][frame].astype(np.float32))[None]
    enc = ae.encoder
    near = (rows[0, :, 2].abs() < 0.05).numpy()
    if enc.kind == "supernode":
        S = min(enc.n_super, rows.shape[1])
        sel = np.zeros(rows.shape[1], bool); sel[:S] = True
        sel &= near
        return {"kind": "supernode", "xy": rows[0, sel, :2].numpy().round(4).tolist(),
                "n_total": S, "n_shown": int(sel.sum())}
    fs = torch.from_numpy(d["fs"][k:k + 1].astype(np.float32))
    x, r = norm.xyz(rows[..., :3]), norm.fields(rows[..., 3:7], fs[:, None])
    h = enc.point(torch.cat([enc.embed(x), r], -1))
    blk = enc.blocks[0]
    _, w = blk.attn(blk.n1(h), return_weights=True)            # (1, H, N, M)
    w = w[0].mean(0)                                            # average over heads -> (N, M)
    slice_id = w.argmax(-1).numpy()
    return {"kind": "physics", "xy": rows[0, near, :2].numpy().round(4).tolist(),
            "slice": slice_id[near].tolist(), "n_slices": int(w.shape[-1]),
            "n_shown": int(near.sum())}


@app.get("/flow/sample/{run}/{frame}")
def sample_file(run: str, frame: int):
    """A ready-made upload file: the encoder input rows of one exported snapshot."""
    d = load_run(run)
    if not 0 <= frame < len(d["frames"]):
        raise HTTPException(400, "frame out of range")
    k = int(d["frames"][frame])
    buf = io.BytesIO()
    np.savez_compressed(buf, points=d["context"][frame].astype(np.float32),
                        inflow=d["fs"][k].astype(np.float32))
    return Response(buf.getvalue(), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{run}_t{k * 5:03d}ms.npz"'})


def _parse_upload(name, raw, inflow_text):
    """-> points (N, 7) x y z u v w p, inflow (3,). Raises HTTPException with a readable message."""
    name = (name or "").lower()
    inflow = None
    try:
        if name.endswith(".npz"):
            with np.load(io.BytesIO(raw), allow_pickle=False) as z:
                if "points" not in z.files:
                    raise HTTPException(400, f".npz must contain an array 'points' (N, 7); found {z.files}")
                pts = z["points"]
                if "inflow" in z.files:
                    inflow = z["inflow"]
        elif name.endswith(".npy"):
            pts = np.load(io.BytesIO(raw), allow_pickle=False)
        elif name.endswith(".csv") or name.endswith(".txt"):
            txt = raw.decode("utf-8", errors="replace")
            first = txt.splitlines()[0] if txt else ""
            skip = 1 if any(c.isalpha() for c in first) else 0
            pts = np.loadtxt(io.StringIO(txt), delimiter="," if "," in first else None, skiprows=skip, ndmin=2)
        else:
            raise HTTPException(400, "Unsupported file type. Use .npz, .npy or .csv.")
    except HTTPException:
        raise
    except Exception as e:  # malformed files
        raise HTTPException(400, f"Could not read the file: {e}")
    pts = np.asarray(pts, np.float32)
    if pts.ndim != 2 or pts.shape[1] != 7:
        raise HTTPException(400, f"Expected an (N, 7) array with columns x y z u v w p; got shape {pts.shape}.")
    if len(pts) < 512:
        raise HTTPException(400, f"Need at least 512 points; got {len(pts)}.")
    if not np.isfinite(pts).all():
        raise HTTPException(400, "The file contains NaN or infinite values.")
    lo, hi = np.array([-2, -3, -2]), np.array([2, 6, 2])
    out = ((pts[:, :3] < lo - 1e-3) | (pts[:, :3] > hi + 1e-3)).any(1).mean()
    if out > 0.01:
        raise HTTPException(400, f"{out:.0%} of the points lie outside the domain x∈[-2,2], y∈[-3,6], z∈[-2,2] m. "
                                 "Coordinates must be in metres, in the training domain.")
    if inflow_text:
        try:
            inflow = np.array([float(v) for v in inflow_text.replace(";", ",").split(",")], np.float32)
        except ValueError:
            raise HTTPException(400, "Inflow must be three numbers 'U,V,W' in m/s.")
    if inflow is None:
        raise HTTPException(400, "Give the inflow velocity U,V,W (m/s), or include an 'inflow' array in the .npz.")
    inflow = np.asarray(inflow, np.float32).ravel()
    if inflow.shape != (3,) or not np.isfinite(inflow).all():
        raise HTTPException(400, "Inflow must be three finite numbers U,V,W (m/s).")
    speed = float(np.linalg.norm(inflow))
    warn = []
    if not 20 <= speed <= 52:
        warn.append(f"Inflow speed {speed:.1f} m/s is outside the training range (25–47 m/s); expect larger errors.")
    yaw = float(np.degrees(np.arctan2(inflow[0], inflow[1])))
    if abs(yaw) > 16:
        warn.append(f"Yaw {yaw:.1f}° is outside the training range (±15°).")
    if len(pts) > MAX_POINTS:
        idx = np.random.default_rng(0).choice(len(pts), MAX_POINTS, replace=False)
        warn.append(f"Using a random subset of {MAX_POINTS:,} of the {len(pts):,} points as encoder input.")
        pts_in = pts[idx]
    else:
        pts_in = pts
    return pts, pts_in, inflow, speed, yaw, warn


@app.post("/flow/upload")
async def upload(file: UploadFile = File(...), model: str = Form("full"), inflow: str = Form("")):
    raw = await file.read()
    with torch.no_grad():
        return _upload(file.filename, raw, model, inflow)


def _upload(filename, raw, model, inflow):
    if len(raw) > MAX_UPLOAD_MB * 2 ** 20:
        raise HTTPException(413, f"File is larger than {MAX_UPLOAD_MB} MB.")
    if not raw:
        raise HTTPException(400, "The file is empty.")
    pts, pts_in, fs, speed, yaw, warn = _parse_upload(filename, raw, inflow)
    ae, norm, _ = load_model(model)
    fs_t = torch.from_numpy(fs)
    # a single snapshot: the inflow acceleration is unknown -> taken as 0
    c = torch.from_numpy(np.concatenate([fs / norm.u_ref, np.zeros(3, np.float32)]))[None]
    t0 = time.perf_counter()
    perm = np.random.default_rng(0).permutation(len(pts_in))      # encoder expects random row order
    z = encode_rows(ae, norm, torch.from_numpy(pts_in[perm])[None], fs_t[None], c)
    # error at every uploaded point (the uploaded values are the reference)
    pred_pts = predict(ae, norm, z, pts[:, :3], fs_t)
    err = nrmse(pred_pts, pts[:, 3:7], norm.u_ref).tolist()
    # z = 0 slice of the prediction, on the same window as the demo runs
    x0, x1, y0, y1, res = -1.0, 1.0, -0.8, 3.0, 0.01
    X, Y = np.meshgrid(np.arange(x0, x1 + 1e-9, res), np.arange(y0, y1 + 1e-9, res))
    pix = np.column_stack([X.ravel(), Y.ravel(), np.zeros(X.size)]).astype(np.float32)
    pred = predict(ae, norm, z, pix, fs_t)
    inside = (pix[:, 0] / 0.20) ** 2 + (pix[:, 1] / 0.50) ** 2 < 1.0          # ellipsoid section
    pred[inside] = np.nan
    near = np.abs(pts[:, 2]) < 0.03
    sel = np.flatnonzero(near)[:6000]
    return {
        "model": model, "n_points": int(len(pts)), "n_encoder_points": int(len(pts_in)),
        "speed": speed, "yaw_deg": yaw, "warnings": warn, "nrmse_points": err,
        "shape": list(X.shape), "extent": [x0, x1, y0, y1], "pred": b64(pred),
        "fluid": base64.b64encode(np.packbits(~inside).tobytes()).decode(),
        "points_near_plane": {"xy": pts[sel, :2].round(4).tolist(), "values": pts[sel, 3:7].round(4).tolist()},
        "seconds": round(time.perf_counter() - t0, 3),
    }
