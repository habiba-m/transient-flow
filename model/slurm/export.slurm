#!/bin/bash
# Package the trained models + six test runs for the web app (writes ../backend/flow_model).
#   sbatch --dependency=afterok:<train job ids> slurm/export.slurm
#SBATCH -A sds_baek_energetic
#SBATCH -p gpu
#SBATCH --gres=gpu:a100:1
#SBATCH -c 8
#SBATCH --mem=128G
#SBATCH -t 01:30:00
#SBATCH -o logs/%x-%j.out
set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
module load miniforge
R=/scratch/crv4jj/parc3d_v2/runs
python -u export_app_data.py --config configs/final.json \
    --model baseline=$R/final/baseline \
    --model mirror=$R/final/mirror \
    --model physics=$R/final/physics \
    --model physics_mirror=$R/final/physics_mirror \
    --model full=$R/datasetB:configs/datasetB.json \
    --out ../backend/flow_model
