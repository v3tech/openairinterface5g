#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
p=$PWD/simde_cpu
w=$(mktemp -d ./.isac-build.XXXXXXXX)
trap 'rm -rf -- "$w"' EXIT
ccflags=(-O3 -fPIC -fno-lto -Wall -Wextra -Werror -Wno-psabi -ffp-contract=off -fvisibility=hidden)
levels=(0)
base=(-DBASE_ONLY)
if [[ $(uname -m) == x86_64 ]]; then
  levels=(0 3)
  base=(-march=x86-64)
fi
for k in "${levels[@]}";do
  case $k in
    0) isa=("${base[@]}");;
    3) isa=(-march=x86-64-v3 -mprefer-vector-width=256);;
  esac
  for f in "$p/kernels.c" "iq_fast.c";do
    gcc "${ccflags[@]}" "${isa[@]}" -fopenmp-simd -DLEVEL=$k -Disac_gram=gram_$k -Disac_scores=scores_$k \
      -c "$f" -o "$w/$(basename "$f").$k.o"
  done
done
gcc "${ccflags[@]}" "${base[@]}" -shared -Wl,-z,defs "$p/dispatch.c" "$w"/*.o -lm -o "$w/libisac_iq.so"
gcc "${ccflags[@]}" "${base[@]}" -DTEST "$p/test_dispatch.c" "$p/dispatch.c" "$w"/*.o -lm -o "$w/select"
"$w/select"
cp simde_ops.py "$w/"
(
  cd "$w"
  PYTHONPATH= ISAC_SIMDE=1 OPENBLAS_NUM_THREADS=1 python3 -B -c '
import simde_ops
assert simde_ops.native is not None
print("SIMDe tier", simde_ops.tier)'
)
mv -fT "$w/libisac_iq.so" libisac_iq.so
