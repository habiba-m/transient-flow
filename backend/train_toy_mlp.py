import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
from torch import nn

torch.manual_seed(314)
np.random.seed(314)
torch.set_num_threads(4)

BASE = Path(__file__).resolve().parent / "toy_model"
DATA = BASE / "training_data" / "mlp_data"
TEST = BASE / "steady_export" / "data"
OUT = BASE / "benchmark"
OUT.mkdir(parents=True, exist_ok=True)

SPEED = 34.3
PRESSURE_SCALE = 0.5 * SPEED**2
FIELDS = ["u", "v", "w", "p"]

class ShallowMLP(nn.Module):
    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(6, 64),
            nn.ReLU(),
            nn.Linear(64, 4),
        )

    def forward(self, x):
        return self.net(x)

def inputs(xyz, axes):
    xyz = np.asarray(xyz, dtype=np.float32)
    axes = np.asarray(axes, dtype=np.float32)
    normalized_xyz = (xyz - [-0., 1.5, 0.]) / [2., 4.5, 2.]
    dimensions = np.broadcast_to(axes, (len(xyz), 3))
    return np.column_stack([normalized_xyz, dimensions]).astype(np.float32)

def targets(field):
    values = np.asarray(field, dtype=np.float32).copy()
    values[:, 1] -= SPEED
    values[:, :3] /= SPEED
    values[:, 3] /= PRESSURE_SCALE
    return values

def dimensional(values):
    result = np.asarray(values, dtype=np.float32).copy()
    result[:, :3] *= SPEED
    result[:, 1] += SPEED
    result[:, 3] *= PRESSURE_SCALE
    return result

def load_case(geo):
    with np.load(DATA / f"{geo}.npz") as a:
        pts = a["points"]
        axes = a["axes"]
    return inputs(pts[:, :3], axes), targets(pts[:, 3:7])

train = [load_case(f"G{i:02d}") for i in range(1, 6)]
X = torch.from_numpy(np.concatenate([p[0] for p in train]))
Y = torch.from_numpy(np.concatenate([p[1] for p in train]))

vx, vy = load_case("G06")
VX = torch.from_numpy(vx)
VY = torch.from_numpy(vy)

model = ShallowMLP()
optimizer = torch.optim.Adam(model.parameters(), lr=0.001)
loss_fn = nn.MSELoss()

train_history = []
val_history = []
best_val = float("inf")

for epoch in range(1, 221):
    model.train()
    perm = torch.randperm(len(X))
    batch_losses = []

    for ids in perm.split(1024):
        optimizer.zero_grad()
        pred = model(X[ids])
        loss = loss_fn(pred, Y[ids])
        loss.backward()
        optimizer.step()
        batch_losses.append(loss.item())

    model.eval()
    with torch.no_grad():
        validation = loss_fn(model(VX), VY).item()

    training = float(np.mean(batch_losses))
    train_history.append(training)
    val_history.append(validation)

    if validation < best_val:
        best_val = validation
        torch.save(model.state_dict(), OUT / "shallow_mlp.pt")

    if epoch == 1 or epoch % 20 == 0:
        print(
            f"Epoch {epoch:3d} | "
            f"train={training:.6f} | "
            f"validation={validation:.6f}",
            flush=True
        )


# Save the real loss values for interactive frontend plotting.
(OUT / "training_history.json").write_text(
    json.dumps({
        "epochs": list(range(1, len(train_history) + 1)),
        "train": train_history,
        "val": val_history
    }, indent=2)
)

# Learning curve uses measured training history, not synthetic values.
plt.figure(figsize=(8, 4.5))
plt.plot(range(1, 221), train_history, label="Training")
plt.plot(range(1, 221), val_history, label="Validation (G06)")
plt.xlabel("Epoch")
plt.ylabel("Normalized MSE")
plt.title("Shallow MLP — Training and Validation")
plt.legend()
plt.grid(alpha=0.2)
plt.tight_layout()
plt.savefig(OUT / "loss_curve.png", dpi=160)
plt.close()

model.load_state_dict(torch.load(
    OUT / "shallow_mlp.pt",
    map_location="cpu",
    weights_only=True
))
model.eval()

results = {
    "model": "Shallow MLP (6 → 64 → 4)",
    "training_geometries": "G01–G05",
    "validation_geometry": "G06",
    "test_geometries": ["G07", "G08"],
    "best_validation_loss": best_val,
    "test": {},
}

for geo in ["G07", "G08"]:
    with np.load(TEST / f"{geo}_coarse_u34.npz") as a:
        xyz = a["slice_xyz"]
        axes = a["axes"]
        gt = a["ground_truth"]

    features = torch.from_numpy(inputs(xyz, axes))
    with torch.no_grad():
        pred = dimensional(model(features).numpy())

    rmse = np.sqrt(np.mean((pred - gt)**2, axis=0))
    results["test"][geo] = {
        field: float(rmse[i])
        for i, field in enumerate(FIELDS)
    }

    np.savez_compressed(
        OUT / f"{geo}_baseline_predictions.npz",
        xyz=xyz,
        ground_truth=gt,
        baseline_prediction=pred,
    )

    print(f"{geo} held-out RMSE:", results["test"][geo])

(OUT / "results.json").write_text(json.dumps(results, indent=2))
print("SAVED:", OUT)
