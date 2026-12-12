import ast
import math
from functools import lru_cache
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from scipy.spatial import cKDTree

BASE = Path(__file__).resolve().parent / "toy_model" / "steady_export"
BOUNDS = np.array([[-2, 2], [-3, 6], [-2, 2]], dtype=np.float32)
FREESTREAM = np.array([0, 34.3, 0, 0], dtype=np.float32)
DEVICE = torch.device("cpu")

app = FastAPI(title="AeroGen Toy CFD Prediction")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173",
                   "http://localhost:5174", "http://127.0.0.1:5174"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@lru_cache(maxsize=1)
def load_model():
    source = BASE / "model_architecture_source.py"
    tree = ast.parse(source.read_text())
    wanted = {"PointSetEncoder", "SineLayer", "ConditionalSiren"}

    nodes = [
        n for n in tree.body
        if isinstance(n, ast.ClassDef) and n.name in wanted
    ]

    if {n.name for n in nodes} != wanted:
        raise RuntimeError("Missing model classes in exported source")

    module = ast.Module(body=nodes, type_ignores=[])
    ast.fix_missing_locations(module)

    ns = {
        "torch": torch, "nn": nn, "np": np, "math": math,
        "LATENT_DIM": 128, "WIDTH": 256, "DEPTH": 5,
        "OMEGA0": 30.0, "K": 16,
    }

    exec(compile(module, str(source), "exec"), ns)

    ckpt = torch.load(
        BASE / "phaseA_model.pt",
        map_location=DEVICE,
        weights_only=False,
    )

    encoder = ns["PointSetEncoder"](latent_dim=128).to(DEVICE)
    decoder = ns["ConditionalSiren"](latent_dim=128).to(DEVICE)

    encoder.load_state_dict(ckpt["encoder"])
    decoder.load_state_dict(ckpt["decoder"])
    encoder.eval()
    decoder.eval()

    scale = np.asarray(
        ckpt["target_scale"], dtype=np.float32
    ).reshape(4)

    return encoder, decoder, scale


def normalized_context(raw):
    result = raw.astype(np.float32, copy=True)
    result[:, :3] = (
        2 * (result[:, :3] - BOUNDS[:, 0])
        / (BOUNDS[:, 1] - BOUNDS[:, 0]) - 1
    )
    result[:, 3:6] /= 34.3
    result[:, 6] /= 0.5 * 34.3 ** 2
    return result


@torch.inference_mode()
def run_prediction(geometry):
    path = BASE / "data" / f"{geometry}_coarse_u34.npz"

    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"No exported CFD sample for {geometry}. Use G07 or G08."
        )

    with np.load(path) as data:
        raw_context = data["context"].astype(np.float32)
        xyz = data["slice_xyz"].astype(np.float32)
        triangles = data["triangles"].astype(np.int32)
        ground_truth = data["ground_truth"].astype(np.float32)

    encoder, decoder, target_scale = load_model()

    context = normalized_context(raw_context)

    tree = cKDTree(raw_context[:, :3])
    _, neighbors = tree.query(raw_context[:, :3], k=17)

    center = torch.from_numpy(context).to(DEVICE)
    neighborhood = torch.from_numpy(
        context[neighbors[:, 1:]].copy()
    ).to(DEVICE)

    q = encoder(center, neighborhood)

    xyz_normalized = (
        2 * (xyz - BOUNDS[:, 0])
        / (BOUNDS[:, 1] - BOUNDS[:, 0]) - 1
    ).astype(np.float32)

    predictions = []
    for start in range(0, len(xyz), 8192):
        batch = torch.from_numpy(
            xyz_normalized[start:start + 8192]
        ).to(DEVICE)
        predictions.append(decoder(q, batch).cpu().numpy())

    predicted = (
        np.concatenate(predictions, axis=0)
        * target_scale + FREESTREAM
    )

    return {
        "geometry": geometry,
        "field_names": ["u", "v", "w", "p"],
        "xyz": np.round(xyz, 5).tolist(),
        "triangles": triangles.tolist(),
        "ground_truth": np.round(ground_truth, 5).tolist(),
        "predicted": np.round(predicted, 5).tolist(),
        "model": "Phase A PointSetEncoder + Conditional SIREN",
        "input_points": len(raw_context),
        "prediction_points": len(xyz),
    }


@app.get("/toy/health")
def health():
    return {"status": "ok", "model_files_present": BASE.exists()}


@app.get("/toy/predict/{geometry}")
def predict(geometry: str):
    if geometry not in ("G07", "G08"):
        raise HTTPException(status_code=400, detail="Select G07 or G08.")
    return run_prediction(geometry)

# Shallow MLP training results
from fastapi.responses import FileResponse

BENCHMARK = Path(__file__).resolve().parent / "toy_model" / "benchmark"

@app.get("/toy/benchmark/results")
def benchmark_results():
    path = BENCHMARK / "results.json"
    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="Train the shallow MLP first."
        )
    import json
    return json.loads(path.read_text())

@app.get("/toy/benchmark/curve")
def benchmark_curve():
    path = BENCHMARK / "loss_curve.png"
    if not path.exists():
        raise HTTPException(status_code=404, detail="No curve available.")
    return FileResponse(path, media_type="image/png")

@app.get("/toy/phaseA/history")
def get_phaseA_training_history():
    import csv

    path = (
        Path(__file__).resolve().parent
        / "toy_model"
        / "phaseA_training_history.csv"
    )

    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Training history file missing: {path}"
        )

    with path.open() as f:
        reader = csv.DictReader(f)
        return {
            "columns": reader.fieldnames,
            "rows": list(reader)
        }

@app.get("/toy/benchmark/history")
def benchmark_history():
    import json

    path = (
        Path(__file__).resolve().parent
        / "toy_model"
        / "benchmark"
        / "training_history.json"
    )

    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="MLP training history not found."
        )

    return json.loads(path.read_text())
