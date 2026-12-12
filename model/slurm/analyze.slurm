#!/bin/bash
# Tables, figures and example images for the report (run after the three final.slurm jobs).
#   sbatch --dependency=afterok:<train job ids> slurm/analyze.slurm
#SBATCH -A sds_baek_energetic
#SBATCH -p gpu
#SBATCH --gres=gpu:a100:1
#SBATCH -c 8
#SBATCH --mem=128G
#SBATCH -t 02:00:00
#SBATCH -o logs/%x-%j.out
set -euo pipefail
cd "$SLURM_SUBMIT_DIR"
module load miniforge
R=/scratch/crv4jj/parc3d_v2/runs
python -u analyze_final.py --config configs/final.json --root $R/final
# qualitative examples: a success (seen mesh, ramp) and two failures (yaw step; zero-yaw gust on the unseen mesh)
for V in baseline mirror physics physics_mirror; do
  python -u evaluate.py --config configs/final.json --set out=$R/final/$V/qual \
      --ae $R/final/$V/ae/best.pt --modes recon --gif-frames 12 \
      --runs B_m00_s03_ramp,B_m02_s11_yawstep,B_m02_s19_gust
done
# fully trained model: reconstruction and 110-step forecast on the unseen mesh
python -u evaluate.py --config configs/datasetB.json --set out=$R/datasetB/qual \
    --ae $R/datasetB/ae/best.pt --dyn $R/datasetB/dyn/best.pt --modes recon,rollout --gif-frames 12 \
    --runs B_m02_s19_gust,B_m02_s11_yawstep
