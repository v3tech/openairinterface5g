#!/usr/bin/env bash
# Generate one synthetic PDSCH frame without touching radio hardware.
set -euo pipefail
umask 077
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)
build="$root/build"
out="$build/isac-fixture"
mkdir -p "$out"
tmp=$(mktemp -d "$out/work.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
export LD_LIBRARY_PATH="$build${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
unset OAI_ISAC_DIR OAI_ISAC_SRS OAI_ISAC_RX_CHANNELS OAI_ISAC_TX_CHANNELS
rc=0
(cd "$tmp" && "$build/nr_dlsim" -R 273 -b 273 -m 1 -s 30 -n 1 -v 1 -w 1) >"$tmp/sim.log" 2>&1 || rc=$?
# In single-trial dump mode dlsim.c breaks before the throughput verdict.
# Require a complete 10 ms complex int16 frame and validate the waveform.
if (( rc > 1 )) || [[ ! -s "$tmp/txdata.dat" || $(stat -c %s "$tmp/txdata.dat") != 4915200 ]]; then
    tail -20 "$tmp/sim.log" >&2
    exit 1
fi
OPENBLAS_NUM_THREADS=1 python3 -B "$root/tools/isac/test_demo.py" "$tmp/txdata.dat"
mv -fT "$tmp/txdata.dat" "$out/txdata.dat"
