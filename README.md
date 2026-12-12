# transient-flow — AeroGen

**Interactive deep-learning surrogate for transient 3D airflow.** Given a sparse sample of cells from
an OpenFOAM solution on *any* mesh, a neural network reconstructs velocity (u, v, w) and pressure p
everywhere in the domain, and a latent propagator forecasts the flow forward in time from a single
snapshot. A React + FastAPI web app lets you explore the CFD runs, compare models side by side,
inspect what the encoder looks at, and upload your own point clouds.

The app (AeroGen) also keeps the earlier F1 geometry viewer and the steady-flow ellipsoid demo.

![Transient Flow tab](docs/figures/app_explore.png)

---

## Results at a glance

Test reconstruction NRMSE (RMSE / std of the CFD field, **all cells** of the native mesh, every
10th snapshot; lower is better). All four models use the same data, split and budget (20k steps,
batch 4, one A100). Mesh m02 is **never** used for training.

| model | seen mesh m00, new schedules (u / v / w / p) | never-seen mesh m02, new schedules | m02, training schedules | s11 yaw step u (m00 / m02) | train time |
|---|---|---|---|---|---|
| supernode transformer (baseline) | 0.041 / 0.033 / 0.032 / 0.073 | 0.159 / 0.106 / 0.090 / 0.081 | 0.177 / 0.121 / 0.100 / 0.089 | 0.563 / 0.584 | 27 min |
| **+ mirror augmentation** | 0.044 / 0.033 / 0.033 / 0.068 | **0.044 / 0.047 / 0.035 / 0.066** | **0.066 / 0.057 / 0.044 / 0.078** | **0.297 / 0.293** | 30 min |
| Physics-Attention encoder | **0.038 / 0.031 / 0.031 / 0.067** | 0.141 / 0.098 / 0.084 / 0.090 | 0.148 / 0.104 / 0.085 / 0.090 | 0.468 / 0.501 | 39 min |
| Physics-Attention + mirror | PHYS_MIRROR_M00 | PHYS_MIRROR_M02 | PHYS_MIRROR_M02T | PHYS_MIRROR_S11 | PHYS_MIRROR_T |

"New schedules" = s03 ramp and s19 gust (inflow schedules never seen in training); the s11 yaw step
is reported separately because it is out of distribution for every model (see *Limitations*).

**Take-aways**
- **Mirror augmentation removes the unseen-mesh gap** (m02/m00 error ratio for u: 3.9× → 1.0×)
  and halves the yaw-step failure. The gap was not a mesh-encoding problem: at zero yaw the CFD wake
  breaks symmetry in a mesh-dependent direction, and a model trained on one lean direction bets on
  it. Seeing both mirror images teaches the model the symmetry instead.
- **Physics-Attention (Transolver-style)** is slightly more accurate on familiar meshes but does not
  close the gap and costs ~30 % more time per step.

Full tables, figures and the failure analysis are in [`docs/report.pdf`](docs/report.pdf) and
`docs/figures/`.

---

## How it works

```mermaid
flowchart LR
    A["CFD point cloud<br/>8k–16k cells, any mesh<br/>(x y z u v w p)"] --> B["Encoder<br/>supernode kNN + transformer<br/>or Physics-Attention"]
    B --> C["cross-attention to<br/>128 latent tokens (+ inflow)"]
    C --> E["tokens z<br/>128 × 192"]
    Q["any query point (x, y, z)<br/>Fourier features"] --> F["3 × cross-attention<br/>to the tokens"]
    E --> F --> G["u, v, w, p"]
    E -. "latent propagator<br/>(5 ms steps, rollout)" .-> E
```

| component | design |
|---|---|
| Input | any subset of CFD cells; fields as residuals vs the time-varying inflow, scaled per field |
| Encoder (baseline) | 1,024 random supernodes, each max-pools an MLP over its 16 nearest cells → 4 transformer blocks |
| Encoder (Physics-Attention) | every cell is softly assigned to 64 learned *slices* of similar physical state; attention between slice tokens; scattered back to cells (4 blocks). Linear in the number of cells, no kNN, no random subset ([Wu et al., ICML 2024](https://arxiv.org/abs/2402.02366)) |
| Latent | 128 learned query tokens (192-d) attend to the encoded cells, conditioned on inflow and its acceleration |
| Decoder | Fourier features of (x, y, z) → 3 cross-attention blocks to the tokens → u, v, w, p; any point, any resolution |
| Losses | reconstruction MSE + sampling-invariance + mesh-consistency of the (layer-normed) tokens |
| Mirror augmentation | each training sample is reflected x → −x with probability 0.5 (x, u, lateral inflow and its acceleration change sign) — the geometry and domain are symmetric |
| Propagator | transformer that steps the 128 tokens forward 5 ms under the known inflow (rollout from one snapshot) |

---

## Repository layout

```
├── src/                      React front end (Vite)
│   └── components/FlowLab.jsx, FlowUpload.jsx, FlowCharts.jsx   ← Transient Flow tab
├── backend/
│   ├── flow_api.py           FastAPI: transient-flow inference (port 8002)
│   ├── flow_model/           exported checkpoints + 6 demo test runs (manifest.json, checkpoints/, data/)
│   ├── toy_api.py            steady-flow ellipsoid demo (port 8001)
│   └── main.py               F1 viewer annotations, SQLite (port 8000)
├── model/                    training / evaluation code (PyTorch)
│   ├── parc3d/               model.py, data.py, trainers.py, core.py, viz.py
│   ├── train_ae.py, train_dyn.py, evaluate.py
│   ├── analyze_final.py      comparison tables + figures + diagnostics
│   ├── export_app_data.py    packages models and test runs for the app
│   ├── configs/              final.json (this comparison), ablation.json, datasetB.json (full training)
│   ├── slurm/                Rivanna job scripts
│   └── cfd/                  OpenFOAM case generation and export
└── docs/                     report and figures
```

---

## Running the app

Requirements: Python ≥ 3.10, Node ≥ 18. No GPU needed (inference runs on CPU in about a second).

```bash
git clone https://github.com/habiba-m/transient-flow.git
cd transient-flow
npm install
pip install -r backend/requirements.txt
```

Start everything with one command (three API servers + the web app):

```bash
./start.sh
```

or in separate terminals, from the repository root:

```bash
python -m uvicorn backend.flow_api:app --port 8002     # transient flow (required for the main tab)
python -m uvicorn backend.toy_api:app --port 8001      # steady-flow demo
cd backend && python -m uvicorn main:app --port 8000   # F1 viewer annotations
npm run dev
```

Open http://localhost:5173. The app opens on the **Transient Flow** tab.

### Using the Transient Flow tab
1. **Choose a model** (sidebar). The card shows its encoder, augmentation, size and validation error.
2. **Choose a CFD run.** Runs are grouped by mesh: m00 was seen in training, m02 never was. All six
   runs use inflow schedules that are held out; a badge warns if a run was in the chosen model's
   training set.
3. **Choose a mode.** *Reconstruct*: the encoder sees 16,384 CFD cells at that instant.
   *Forecast* (fully trained model only): the encoder sees only the first snapshot and the propagator
   steps the flow forward 5 ms at a time.
4. **Drag the time slider** and pick a field (u, v, w, p). The three panels show CFD, prediction and
   absolute error on the z = 0 plane; the table gives NRMSE on the plane and on all cells.
5. **Tick "Show what the encoder looks at"** to overlay the supernodes (baseline) or the learned
   physics slices (Physics-Attention).
6. Below: error over time for every model, a per-field model comparison and the training curves.

**Upload data** (sidebar button): upload a CFD snapshot as `.npz` (array `points` (N, 7) and
optionally `inflow` (3,)), `.npy` (N, 7) or `.csv` with columns `x y z u v w p` (metres, m/s,
kinematic pressure). Give the inflow `U,V,W` if the file has none. Use *Download a sample file* to get
a valid example. The app checks the shape, NaN/inf values, the domain bounds and the inflow range,
and reports problems in plain language.

---

## Model files

`backend/flow_model/` (in the repository) holds everything the app needs: five autoencoder
checkpoints (~19 MB each), the propagator of the fully trained model, and six test runs (encoder
inputs and the CFD on the z = 0 plane at every 50 ms). It is produced on the cluster by

```bash
cd model
sbatch slurm/export.slurm      # runs export_app_data.py, writes ../backend/flow_model
```

## Reproducing the experiments

The CFD dataset (96 OpenFOAM runs, ~1 TB) is generated with `model/cfd/` (see its README) and is not
in the repository. With the exports in place (`data.root` in the configs):

```bash
cd model
sbatch -J mirror         slurm/final.slurm mirror ae.mirror=0.5
sbatch -J physics        slurm/final.slurm physics model.encoder=physics
sbatch -J physics_mirror slurm/final.slurm physics_mirror model.encoder=physics ae.mirror=0.5
# baseline: slurm/alpha.slurm 0.0 (identical code path), linked as runs/final/baseline
sbatch slurm/analyze.slurm     # tables, figures, diagnostics -> runs/final/summary/
```

Any config value can be overridden from the command line, e.g.
`python train_ae.py --config configs/final.json --set model.encoder=physics model.n_slices=32`.

**Data split** (`configs/final.json`): train = 6 inflow schedules (one per family: ramp, speed sine,
yaw step, yaw sine, gust, combined) on meshes m00, m01, m03; validation = 3 held-out schedules on
m01; test = the same 3 held-out schedules on m00 (seen mesh) and m02 (never-seen mesh), plus 3
training schedules on m02.

---

## Limitations

- **One geometry.** Every run is the same ellipsoid; the model does not generalize to new shapes.
- **Out-of-distribution inflow.** The s11 yaw step is a different yaw-step schedule from the single
  one in training; every model fails on it (u NRMSE 0.3–0.6), mirror augmentation least.
- **One seed per setting** and a 20k-step budget; differences of a few percent are within noise.
- **CFD itself differs between meshes** (wake symmetry breaking at zero yaw), so part of any
  "unseen-mesh error" is a property of the reference solutions, not the network.

## Tech stack

React, Vite, Three.js · FastAPI, Uvicorn, SQLite · PyTorch, NumPy, SciPy, Matplotlib · OpenFOAM on
UVA Rivanna (A100).

## AI assistance

Claude (Anthropic) was used for code development (the Physics-Attention encoder, mirror
augmentation, export/analysis scripts, the Transient Flow tab and its API), debugging and drafting
documentation. ChatGPT was used earlier in the project for debugging and documentation. All
experiments were run, checked and interpreted by the author. Details are in the report.

---

DS 7400 Deep Learning · University of Virginia, School of Data Science
