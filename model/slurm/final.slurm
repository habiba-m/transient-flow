#!/bin/bash
# One variant of the final comparison: train the autoencoder (20k steps), then score it on the test runs.
#   sbatch -J mirror  slurm/final.slurm mirror  ae.mirror=0.5
#   sbatch -J physics slurm/final.slurm physics model.encoder=physics
#SBATCH -A sds_baek_energetic
#SBATCH -p gpu
#SBATCH --gres=gpu:a100:1
#SBATCH -c 8
#SBATCH --mem=128G
#SBATCH -t 03:00:00
#SBATCH -o logs/%x-%j.out
set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
module load miniforge
NAME=$1; shift
OUT=/scratch/crv4jj/parc3d_v2/runs/final/$NAME
python -u train_ae.py --config configs/final.json --set out=$OUT "$@"
python -u evaluate.py --config configs/final.json --set out=$OUT "$@" --modes recon --no-gif --frame-stride 10
