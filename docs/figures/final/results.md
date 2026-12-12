# Final comparison

Test reconstruction NRMSE on every cell (every 10th snapshot). Lower is better.

| variant | group | u | v | w | p |
|---|---|---|---|---|---|
| supernode (baseline) | seen mesh m00, new schedules | 0.2147 | 0.1064 | 0.1353 | 0.2541 |
| supernode (baseline) | never-seen m02, new schedules | 0.3004 | 0.1636 | 0.1772 | 0.2669 |
| supernode (baseline) | never-seen m02, training schedules | 0.1771 | 0.1210 | 0.0998 | 0.0892 |
| supernode (baseline) | seen m00, new, without s11 | 0.0407 | 0.0331 | 0.0315 | 0.0728 |
| supernode (baseline) | never-seen m02, new, without s11 | 0.1587 | 0.1062 | 0.0897 | 0.0810 |
| supernode + mirror | seen mesh m00, new schedules | 0.1281 | 0.0772 | 0.0867 | 0.1336 |
| supernode + mirror | never-seen m02, new schedules | 0.1269 | 0.0887 | 0.0866 | 0.1409 |
| supernode + mirror | never-seen m02, training schedules | 0.0656 | 0.0569 | 0.0441 | 0.0780 |
| supernode + mirror | seen m00, new, without s11 | 0.0435 | 0.0333 | 0.0332 | 0.0679 |
| supernode + mirror | never-seen m02, new, without s11 | 0.0439 | 0.0474 | 0.0347 | 0.0657 |
| Physics-Attention | seen mesh m00, new schedules | 0.1816 | 0.0948 | 0.1182 | 0.1952 |
| Physics-Attention | never-seen m02, new schedules | 0.2609 | 0.1492 | 0.1577 | 0.2397 |
| Physics-Attention | never-seen m02, training schedules | 0.1476 | 0.1044 | 0.0849 | 0.0900 |
| Physics-Attention | seen m00, new, without s11 | 0.0383 | 0.0309 | 0.0314 | 0.0673 |
| Physics-Attention | never-seen m02, new, without s11 | 0.1409 | 0.0983 | 0.0843 | 0.0895 |
| Physics-Attention + mirror | seen mesh m00, new schedules | 0.1079 | 0.0815 | 0.0694 | 0.1672 |
| Physics-Attention + mirror | never-seen m02, new schedules | 0.1068 | 0.0807 | 0.0655 | 0.1427 |
| Physics-Attention + mirror | never-seen m02, training schedules | 0.0658 | 0.0469 | 0.0389 | 0.0705 |
| Physics-Attention + mirror | seen m00, new, without s11 | 0.0409 | 0.0333 | 0.0337 | 0.0737 |
| Physics-Attention + mirror | never-seen m02, new, without s11 | 0.0403 | 0.0350 | 0.0311 | 0.0609 |

Unseen-mesh gap = NRMSE(m02) / NRMSE(m00), new schedules without s11 (1.0 = no gap); cost.

| variant | u | v | w | p | best val NRMSE (step) | s/step | train min |
|---|---|---|---|---|---|---|---|
| supernode (baseline) | 3.90 | 3.21 | 2.85 | 1.11 | 0.1674 (20000) | nan | nan |
| supernode + mirror | 1.01 | 1.42 | 1.05 | 0.97 | 0.1061 (20000) | 0.080 | 26.7 |
| Physics-Attention | 3.68 | 3.18 | 2.69 | 1.33 | 0.1516 (20000) | 0.107 | 35.7 |
| Physics-Attention + mirror | 0.98 | 1.05 | 0.92 | 0.83 | 0.1037 (20000) | 0.112 | 37.7 |

Mirror consistency: RMS of mirror(predict(x)) - predict(mirror(x)) / reference scale (0 = symmetric).
NRMSE on mirrored test inputs: the same test snapshots reflected x -> -x (a valid, unseen flow).

| variant | consistency u | v | w | p | mirrored NRMSE u | v | w | p |
|---|---|---|---|---|---|---|---|---|
| supernode (baseline) | 0.0217 | 0.0207 | 0.0119 | 0.0271 | 0.1330 | 0.0941 | 0.0875 | 0.1090 |
| supernode + mirror | 0.0044 | 0.0048 | 0.0024 | 0.0102 | 0.1014 | 0.0754 | 0.0729 | 0.1029 |
| Physics-Attention | 0.0186 | 0.0185 | 0.0111 | 0.0201 | 0.1237 | 0.0842 | 0.0759 | 0.1116 |
| Physics-Attention + mirror | 0.0059 | 0.0067 | 0.0033 | 0.0137 | 0.0828 | 0.0599 | 0.0520 | 0.0992 |

Wake lean: mean u [m/s] in the near wake at the last snapshot.

| run | CFD | supernode (baseline) | supernode + mirror | Physics-Attention | Physics-Attention + mirror |
|---|---|---|---|---|---|
| B_m00_s03_ramp | +0.000 | -0.017 | -0.003 | -0.034 | -0.027 |
| B_m02_s03_ramp | +0.000 | -0.083 | +0.007 | -0.076 | +0.028 |
| B_m00_s19_gust | +0.000 | -0.015 | -0.031 | -0.014 | -0.040 |
| B_m02_s19_gust | +0.000 | -0.123 | +0.044 | -0.047 | +0.045 |
| B_m02_s00_ramp | +0.000 | -0.086 | +0.045 | -0.138 | +0.060 |
| B_m02_s16_gust | +0.000 | -0.380 | -0.239 | -0.387 | -0.276 |
| B_m00_s11_yawstep | +0.000 | -8.325 | -7.868 | -6.428 | -7.545 |
| B_m02_s11_yawstep | +0.000 | -8.261 | -7.835 | -6.479 | -7.635 |

Per-run test NRMSE (u / v / w / p):

| run | supernode (baseline) | supernode + mirror | Physics-Attention | Physics-Attention + mirror |
|---|---|---|---|---|
| B_m00_s03_ramp | 0.043/0.034/0.033/0.086 | 0.040/0.032/0.032/0.074 | 0.038/0.030/0.031/0.081 | 0.039/0.031/0.032/0.080 |
| B_m00_s11_yawstep | 0.563/0.253/0.343/0.617 | 0.297/0.165/0.194/0.265 | 0.468/0.222/0.292/0.451 | 0.242/0.178/0.141/0.354 |
| B_m00_s19_gust | 0.039/0.033/0.030/0.059 | 0.047/0.035/0.034/0.062 | 0.039/0.032/0.032/0.053 | 0.043/0.035/0.035/0.067 |
| B_m02_s00_ramp | 0.194/0.130/0.109/0.113 | 0.042/0.046/0.034/0.061 | 0.143/0.104/0.082/0.085 | 0.039/0.035/0.031/0.066 |
| B_m02_s03_ramp | 0.141/0.096/0.082/0.081 | 0.042/0.046/0.034/0.063 | 0.127/0.087/0.078/0.090 | 0.038/0.034/0.030/0.058 |
| B_m02_s08_yawstep | 0.149/0.108/0.087/0.071 | 0.089/0.071/0.058/0.101 | 0.134/0.098/0.080/0.095 | 0.084/0.061/0.049/0.076 |
| B_m02_s11_yawstep | 0.584/0.278/0.352/0.639 | 0.293/0.171/0.190/0.291 | 0.501/0.251/0.304/0.540 | 0.240/0.172/0.134/0.307 |
| B_m02_s16_gust | 0.188/0.124/0.104/0.083 | 0.065/0.053/0.040/0.072 | 0.166/0.110/0.093/0.090 | 0.074/0.045/0.037/0.070 |
| B_m02_s19_gust | 0.176/0.117/0.098/0.081 | 0.046/0.049/0.036/0.069 | 0.155/0.110/0.091/0.089 | 0.042/0.036/0.032/0.063 |
