import os, csv, math
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from scipy.spatial import cKDTree
import matplotlib.pyplot as plt

# =========================================================
# DATA
# =========================================================

FILES = {
    "coarse0": "/scratch/crv4jj/ellipsoid_mesh_test/ellipsoid_coarse_u34/ellipsoid_coarse_u34_points.npy",
    "fine0":   "/scratch/crv4jj/ellipsoid_mesh_test/ellipsoid_fine_u34/ellipsoid_fine_u34_points.npy",
    "fine15":  "/scratch/crv4jj/ellipsoid_mesh_test/ellipsoid_fine_aoa15/ellipsoid_fine_aoa15_points.npy",
}

MEDIUM_FILE = "/scratch/crv4jj/ellipsoid_mesh_test/ellipsoid_medium_u34/ellipsoid_medium_u34_points.npy"

FREESTREAM = {
    "coarse0": np.array([0.0, 34.3, 0.0, 0.0], dtype=np.float32),
    "fine0":   np.array([0.0, 34.3, 0.0, 0.0], dtype=np.float32),
    "fine15":  np.array([8.87749324701646, 33.13125584171504, 0.0, 0.0], dtype=np.float32),
    "medium0": np.array([0.0, 34.3, 0.0, 0.0], dtype=np.float32),
}

OUT = "/scratch/crv4jj/parc3d/car_pointcloud/results_final_mesh_independent"
os.makedirs(OUT, exist_ok=True)

BOUNDS = np.array([
    [-2.0, 2.0],
    [-3.0, 6.0],
    [-2.0, 2.0],
], dtype=np.float32)

U_REF = 34.3
P_REF = 0.5 * U_REF**2

A, B, C = 0.20, 0.50, 0.15

# =========================================================
# SETTINGS
# =========================================================

N_CONTEXT = 8192
N_QUERY = 8192

K = 16
LATENT_DIM = 128

WIDTH = 256
DEPTH = 5
OMEGA0 = 30.0

EPOCHS = 2000
LR = 1e-4

LAMBDA_CONSISTENCY = 0.1

SEED = 42

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

print("device:", device)

rng = np.random.default_rng(SEED)
torch.manual_seed(SEED)

# =========================================================
# NORMALIZATION
# =========================================================

def normalize_state(a):

    x = a.astype(np.float32, copy=True)

    for d in range(3):
        lo, hi = BOUNDS[d]

        x[:,d] = (
            2.0 * (x[:,d] - lo)
            / (hi - lo)
            - 1.0
        )

    x[:,3:6] /= U_REF
    x[:,6] /= P_REF

    return x


def normalize_xyz(xyz):

    x = xyz.astype(np.float32, copy=True)

    for d in range(3):
        lo, hi = BOUNDS[d]

        x[:,d] = (
            2.0 * (x[:,d] - lo)
            / (hi - lo)
            - 1.0
        )

    return x


def residual(name, a):

    return (
        a[:,3:7]
        - FREESTREAM[name][None,:]
    ).astype(np.float32)

# =========================================================
# PHYSICS REGIONS
# =========================================================

def region_masks(a):

    x = a[:,0]
    y = a[:,1]
    z = a[:,2]

    rho = np.sqrt(
        (x/A)**2
        + (y/B)**2
        + (z/C)**2
    )

    near = (
        (rho >= 1.0)
        & (rho <= 3.0)
    )

    wake = (
        (y >= 0.4)
        & (y <= 2.5)
        & (np.abs(x) <= 0.8)
        & (np.abs(z) <= 0.6)
        & (~near)
    )

    rest = ~(near | wake)

    return near, wake, rest

# =========================================================
# LOAD ALL DATA
# =========================================================

raw = {}
norm = {}
regions = {}

for name, path in FILES.items():

    a = np.asarray(
        np.load(path, mmap_mode="r"),
        dtype=np.float32
    )

    raw[name] = a
    norm[name] = normalize_state(a)
    regions[name] = region_masks(a)

    near, wake, rest = regions[name]

    print(
        name,
        a.shape,
        "near", int(near.sum()),
        "wake", int(wake.sum())
    )

# unseen test mesh
medium_raw = np.asarray(
    np.load(MEDIUM_FILE, mmap_mode="r"),
    dtype=np.float32
)

medium_norm = normalize_state(
    medium_raw
)

regions["medium0"] = region_masks(
    medium_raw
)

print(
    "medium0 UNSEEN:",
    medium_raw.shape
)

# =========================================================
# BALANCED SAMPLING
# =========================================================

def balanced_indices(
    name,
    a,
    n,
    local_rng
):

    near, wake, rest = regions[name]

    near_ids = np.flatnonzero(near)
    wake_ids = np.flatnonzero(wake)
    rest_ids = np.flatnonzero(rest)

    n_near = int(0.30*n)
    n_wake = int(0.30*n)
    n_rest = n - n_near - n_wake

    def take(ids, m):

        return local_rng.choice(
            ids,
            m,
            replace=(len(ids) < m)
        )

    idx = np.concatenate([
        take(near_ids, n_near),
        take(wake_ids, n_wake),
        take(rest_ids, n_rest),
    ])

    local_rng.shuffle(idx)

    return idx

# =========================================================
# SHARED TARGET SCALE
# =========================================================

scale_data = []

for i, name in enumerate(
    ["coarse0", "fine0", "fine15"]
):

    r = np.random.default_rng(
        SEED + 500 + i
    )

    idx = balanced_indices(
        name,
        raw[name],
        40000,
        r
    )

    scale_data.append(
        residual(
            name,
            raw[name][idx]
        )
    )

scale_data = np.concatenate(
    scale_data,
    axis=0
)

TARGET_SCALE = np.std(
    scale_data,
    axis=0
).astype(np.float32)

TARGET_SCALE = np.maximum(
    TARGET_SCALE,
    1e-4
)

print(
    "target scale [u',v',w',p']:",
    TARGET_SCALE
)

# =========================================================
# POINT-SET ENCODER
# =========================================================

class PointSetEncoder(nn.Module):

    def __init__(
        self,
        latent_dim=128
    ):
        super().__init__()

        self.edge_mlp = nn.Sequential(
            nn.Linear(14,128),
            nn.ReLU(),

            nn.Linear(128,256),
            nn.ReLU(),

            nn.Linear(256,256),
            nn.ReLU()
        )

        self.to_latent = nn.Sequential(
            nn.Linear(256,256),
            nn.ReLU(),

            nn.Linear(
                256,
                latent_dim
            )
        )

    def forward(
        self,
        center,
        neigh
    ):

        c = center[:,None,:].expand(
            -1,
            neigh.shape[1],
            -1
        )

        edge = torch.cat(
            [
                c,
                neigh-c
            ],
            dim=-1
        )

        h = self.edge_mlp(
            edge
        )

        # local neighborhood aggregation
        h = h.max(
            dim=1
        ).values

        # global permutation invariant aggregation
        h = h.max(
            dim=0
        ).values

        return self.to_latent(
            h
        )

# =========================================================
# CONDITIONAL SIREN
#
# Input:
#   xyz + Q
#
# Output:
#   standardized residual field
# =========================================================

class SineLayer(nn.Module):

    def __init__(
        self,
        in_features,
        out_features,
        omega_0=30.0,
        is_first=False
    ):
        super().__init__()

        self.in_features = in_features
        self.omega_0 = omega_0

        self.linear = nn.Linear(
            in_features,
            out_features
        )

        with torch.no_grad():

            if is_first:

                bound = (
                    1.0
                    / in_features
                )

            else:

                bound = (
                    math.sqrt(
                        6.0
                        / in_features
                    )
                    / omega_0
                )

            self.linear.weight.uniform_(
                -bound,
                bound
            )

    def forward(self, x):

        return torch.sin(
            self.omega_0
            * self.linear(x)
        )


class ConditionalSiren(nn.Module):

    def __init__(
        self,
        latent_dim=128
    ):
        super().__init__()

        input_dim = (
            3
            + latent_dim
        )

        layers = [
            SineLayer(
                input_dim,
                WIDTH,
                OMEGA0,
                is_first=True
            )
        ]

        for _ in range(
            DEPTH - 1
        ):

            layers.append(
                SineLayer(
                    WIDTH,
                    WIDTH,
                    OMEGA0
                )
            )

        self.hidden = nn.Sequential(
            *layers
        )

        self.final = nn.Linear(
            WIDTH,
            4
        )

        with torch.no_grad():

            bound = (
                math.sqrt(
                    6.0 / WIDTH
                )
                / OMEGA0
            )

            self.final.weight.uniform_(
                -bound,
                bound
            )

    def forward(
        self,
        q,
        xyz
    ):

        qx = q[None,:].expand(
            xyz.shape[0],
            -1
        )

        inp = torch.cat(
            [
                xyz,
                qx
            ],
            dim=-1
        )

        return self.final(
            self.hidden(inp)
        )

encoder = PointSetEncoder(
    LATENT_DIM
).to(device)

decoder = ConditionalSiren(
    LATENT_DIM
).to(device)

optimizer = torch.optim.Adam(
    list(encoder.parameters())
    + list(decoder.parameters()),
    lr=LR
)

# =========================================================
# MAKE ENCODER CONTEXT
# =========================================================

def encode_case(
    name,
    a,
    nrm
):

    idx = balanced_indices(
        name,
        a,
        N_CONTEXT,
        rng
    )

    center_raw = a[idx]
    center_norm = nrm[idx]

    # physical xyz neighbors
    tree = cKDTree(
        center_raw[:,:3]
    )

    _, nbr = tree.query(
        center_raw[:,:3],
        k=K+1
    )

    nbr = nbr[:,1:]

    center_t = torch.from_numpy(
        center_norm
    ).float().to(device)

    neigh_t = torch.from_numpy(
        center_norm[nbr]
    ).float().to(device)

    return encoder(
        center_t,
        neigh_t
    )

# =========================================================
# TRAIN
# =========================================================

best = float("inf")

for epoch in range(
    1,
    EPOCHS+1
):

    encoder.train()
    decoder.train()

    optimizer.zero_grad()

    Q = {}
    recon_losses = []

    for name in [
        "coarse0",
        "fine0",
        "fine15"
    ]:

        q = encode_case(
            name,
            raw[name],
            norm[name]
        )

        Q[name] = q

        query_idx = balanced_indices(
            name,
            raw[name],
            N_QUERY,
            rng
        )

        query_raw = raw[name][
            query_idx
        ]

        xyz = normalize_xyz(
            query_raw[:,:3]
        )

        target = (
            residual(
                name,
                query_raw
            )
            / TARGET_SCALE[
                None,:
            ]
        )

        xyz_t = torch.from_numpy(
            xyz
        ).float().to(device)

        target_t = torch.from_numpy(
            target
        ).float().to(device)

        pred = decoder(
            q,
            xyz_t
        )

        recon_losses.append(
            F.mse_loss(
                pred,
                target_t
            )
        )

    recon = torch.stack(
        recon_losses
    ).mean()

    consistency = F.mse_loss(
        Q["coarse0"],
        Q["fine0"]
    )

    loss = (
        recon
        + LAMBDA_CONSISTENCY
        * consistency
    )

    loss.backward()
    optimizer.step()

    if loss.item() < best:

        best = loss.item()

        torch.save(
            {
                "epoch":
                    epoch,

                "encoder":
                    encoder.state_dict(),

                "decoder":
                    decoder.state_dict(),

                "target_scale":
                    TARGET_SCALE,

                "loss":
                    loss.item(),

                "recon":
                    recon.item(),

                "consistency":
                    consistency.item(),
            },

            os.path.join(
                OUT,
                "best_model.pt"
            )
        )

    if (
        epoch == 1
        or epoch % 50 == 0
    ):

        print(
            f"epoch {epoch:04d} | "
            f"loss {loss.item():.7f} | "
            f"recon {recon.item():.7f} | "
            f"cons {consistency.item():.7f} | "
            f"best {best:.7f}"
        )

print("\nTRAINING DONE")

# =========================================================
# LOAD BEST
# =========================================================

ckpt = torch.load(
    os.path.join(
        OUT,
        "best_model.pt"
    ),
    map_location=device,
    weights_only=False
)

encoder.load_state_dict(
    ckpt["encoder"]
)

decoder.load_state_dict(
    ckpt["decoder"]
)

encoder.eval()
decoder.eval()

# =========================================================
# FIXED EVALUATION Q
# =========================================================

def encode_eval(
    name,
    a,
    nrm,
    seed
):

    r = np.random.default_rng(
        seed
    )

    idx = balanced_indices(
        name,
        a,
        N_CONTEXT,
        r
    )

    center_raw = a[idx]
    center_norm = nrm[idx]

    tree = cKDTree(
        center_raw[:,:3]
    )

    _, nbr = tree.query(
        center_raw[:,:3],
        k=K+1
    )

    nbr = nbr[:,1:]

    with torch.no_grad():

        q = encoder(
            torch.from_numpy(
                center_norm
            ).float().to(device),

            torch.from_numpy(
                center_norm[nbr]
            ).float().to(device)
        )

    return q

Q_eval = {}

for i,name in enumerate(
    ["coarse0","fine0","fine15"]
):

    Q_eval[name] = encode_eval(
        name,
        raw[name],
        norm[name],
        1000+i
    )

# unseen medium
Q_eval["medium0"] = encode_eval(
    "medium0",
    medium_raw,
    medium_norm,
    2000
)

# =========================================================
# LATENT DISTANCES
# =========================================================

def rel_dist(a,b):

    return float(
        torch.linalg.norm(a-b)
        / torch.linalg.norm(a)
    )

print("\nLATENT DISTANCES")

pairs = [
    ("coarse0","fine0"),
    ("medium0","coarse0"),
    ("medium0","fine0"),
    ("fine0","fine15"),
    ("medium0","fine15"),
]

for a,b in pairs:

    print(
        a,b,
        rel_dist(
            Q_eval[a],
            Q_eval[b]
        )
    )

# =========================================================
# NATIVE-MESH FIELD EVALUATION
# =========================================================

CASES = {
    "coarse0": (
        raw["coarse0"],
        Q_eval["coarse0"]
    ),

    "fine0": (
        raw["fine0"],
        Q_eval["fine0"]
    ),

    "fine15": (
        raw["fine15"],
        Q_eval["fine15"]
    ),

    # COMPLETELY UNSEEN NATIVE MESH
    "medium0": (
        medium_raw,
        Q_eval["medium0"]
    ),
}

fields = [
    "u","v","w","p"
]

metrics = []

for name, (a, q) in CASES.items():

    print(
        "\nEvaluating native mesh:",
        name,
        a.shape
    )

    xyz = normalize_xyz(
        a[:,:3]
    )

    predictions = []

    with torch.no_grad():

        for start in range(
            0,
            len(xyz),
            16384
        ):

            xyz_t = torch.from_numpy(
                xyz[
                    start:start+16384
                ]
            ).float().to(device)

            pred = decoder(
                q,
                xyz_t
            )

            predictions.append(
                pred.cpu().numpy()
            )

    pred_std = np.concatenate(
        predictions,
        axis=0
    )

    pred_res = (
        pred_std
        * TARGET_SCALE[
            None,:
        ]
    )

    pred_phys = (
        pred_res
        + FREESTREAM[
            name
        ][None,:]
    )

    gt = a[:,3:7]

    # ---------------------------------------------
    # Metrics
    # ---------------------------------------------

    for j,field in enumerate(
        fields
    ):

        diff = (
            pred_phys[:,j]
            - gt[:,j]
        )

        mse = float(
            np.mean(diff**2)
        )

        mae = float(
            np.mean(
                np.abs(diff)
            )
        )

        metrics.append([
            name,
            field,
            mse,
            mae
        ])

        print(
            field,
            "MSE",
            mse,
            "MAE",
            mae
        )

    # ---------------------------------------------
    # VISUALIZE native z≈0 points
    # ---------------------------------------------

    xyz_phys = a[:,:3]

    mask = (
        (np.abs(xyz_phys[:,0]) < 1.0)
        &
        (xyz_phys[:,1] > -0.8)
        &
        (xyz_phys[:,1] < 3.0)
        &
        (np.abs(xyz_phys[:,2]) < 0.06)
    )

    # keep figure manageable
    ids = np.flatnonzero(mask)

    if len(ids) > 15000:

        r = np.random.default_rng(
            123
        )

        ids = r.choice(
            ids,
            15000,
            replace=False
        )

    xplot = xyz_phys[
        ids,0
    ]

    yplot = xyz_phys[
        ids,1
    ]

    units = {
        "u":"m/s",
        "v":"m/s",
        "w":"m/s",
        "p":"m²/s²"
    }

    for j,field in enumerate(
        fields
    ):

        gt_plot = gt[
            ids,j
        ]

        pred_plot = pred_phys[
            ids,j
        ]

        err = np.abs(
            pred_plot
            - gt_plot
        )

        both = np.concatenate([
            gt_plot,
            pred_plot
        ])

        vmin = np.percentile(
            both,
            1
        )

        vmax = np.percentile(
            both,
            99
        )

        emax = np.percentile(
            err,
            99
        )

        fig,axes = plt.subplots(
            1,
            3,
            figsize=(12,5)
        )

        sc0 = axes[0].scatter(
            xplot,
            yplot,
            c=gt_plot,
            s=6,
            cmap="viridis",
            vmin=vmin,
            vmax=vmax
        )

        sc1 = axes[1].scatter(
            xplot,
            yplot,
            c=pred_plot,
            s=6,
            cmap="viridis",
            vmin=vmin,
            vmax=vmax
        )

        sc2 = axes[2].scatter(
            xplot,
            yplot,
            c=err,
            s=6,
            cmap="magma",
            vmin=0,
            vmax=emax
        )

        axes[0].set_title(
            "Ground Truth"
        )

        axes[1].set_title(
            "Prediction"
        )

        axes[2].set_title(
            "Absolute Error"
        )

        for ax in axes:

            ax.set_xlim(-1,1)
            ax.set_ylim(-0.8,3.0)

            ax.set_aspect(
                "equal"
            )

            ax.set_xlabel(
                "x [m]"
            )

            ax.set_ylabel(
                "y [m]"
            )

        fig.colorbar(
            sc1,
            ax=axes[:2],
            label=f"{field} [{units[field]}]"
        )

        fig.colorbar(
            sc2,
            ax=axes[2],
            label=f"|error| [{units[field]}]"
        )

        title = (
            f"{name} native mesh — {field.upper()}"
        )

        if name == "medium0":

            title += " — UNSEEN MESH"

        fig.suptitle(
            title,
            fontsize=14
        )

        plt.savefig(
            os.path.join(
                OUT,
                f"{name}_{field}.png"
            ),
            dpi=200,
            bbox_inches="tight"
        )

        plt.close()

# =========================================================
# SAVE METRICS
# =========================================================

with open(
    os.path.join(
        OUT,
        "metrics.csv"
    ),
    "w",
    newline=""
) as f:

    writer = csv.writer(f)

    writer.writerow([
        "case",
        "field",
        "mse",
        "mae"
    ])

    writer.writerows(
        metrics
    )

print(
    "\nALL RESULTS SAVED TO:",
    OUT
)
