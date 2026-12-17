#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0
export QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
dest=$(realpath "$1")
fixture=$(realpath "$2")
cd "$dest"
for isa in base v3; do
  export ISAC_SIMD_MAX="$isa"
  python3 -B -c 'import simde_ops,os;print("Requested",os.getenv("ISAC_SIMD_MAX"),"selected",simde_ops.tier)'
  files=()
  for f in test_*.py; do
    if [[ $f != test_demo.py ]]; then files+=("$f"); fi
  done
  python3 -B -m unittest "${files[@]}"
  python3 -B test_demo.py "$fixture"
done
unset ISAC_SIMD_MAX
ISAC_SIMDE=0 python3 -B -m unittest test_clutter test_dual test_srs test_mimo_tracks
ISAC_SIMD_MAX=invalid python3 -B -c 'import simde_ops;assert simde_ops.tier==0'
python3 -B -c 'import simde_ops;assert simde_ops.tier in (0,3);print("Default tier",simde_ops.tier)'
