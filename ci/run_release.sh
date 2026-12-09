#!/usr/bin/env bash
# Run one SWAT+ executable against every scenario and extract statistics.
#
# Usage: run_release.sh EXE SCENARIOS_DIR WORK_DIR OUT_DIR
#
# For each folder in SCENARIOS_DIR that contains a file.cio, the scenario
# is copied to WORK_DIR, run with EXE, summarised by extract.py into
# OUT_DIR/<scenario>/metrics.csv (plus meta.json and the tail of the run
# log), and the copy is deleted again: a single run can write several GB.
#
# Environment:
#   RUN_TIMEOUT      seconds per scenario (default 3600)
#   CARBON_CODE_MAP  "FROM=TO": rewrite the carbon code in each scenario's
#                    codes.bsn before running, e.g. "2=1" for releases
#                    before 61.0.2.106, where CENTURY was carbon = 1.

set -uo pipefail

exe=$(realpath "$1")
scenarios=$(realpath "$2")
work=$3
out=$4
here=$(dirname "$(realpath "$0")")
timeout_s=${RUN_TIMEOUT:-3600}

mkdir -p "$work" "$out"
chmod +x "$exe"

for dir in "$scenarios"/*/; do
  [ -f "$dir/file.cio" ] || continue
  sc=$(basename "$dir")
  run="$work/$sc"
  res="$out/$sc"
  rm -rf "$run"
  mkdir -p "$run" "$res"
  cp -r "$dir". "$run/"

  patch=""
  if [ -n "${CARBON_CODE_MAP:-}" ] && [ -f "$run/codes.bsn" ]; then
    patch=$(python3 "$here/patch_codes.py" "$run/codes.bsn" carbon "$CARBON_CODE_MAP")
    [ -n "$patch" ] && echo "$sc: $patch"
  fi

  echo "::group::$sc"
  start=$(date +%s%N)
  (cd "$run" && timeout "$timeout_s" "$exe" > run.log 2>&1)
  code=$?
  end=$(date +%s%N)
  runtime=$(awk -v s="$start" -v e="$end" 'BEGIN { printf "%.1f", (e - s) / 1e9 }')

  if [ $code -eq 124 ]; then
    status="timeout"
  elif [ $code -ne 0 ]; then
    status="failed"
  elif grep -q "Execution successfully completed" "$run/run.log"; then
    status="ok"
  else
    status="incomplete"
  fi
  echo "$sc: status=$status exit=$code runtime=${runtime}s"

  tail -n 40 "$run/run.log" > "$res/run_log_tail.txt"
  [ -f "$run/diagnostics.out" ] && cp "$run/diagnostics.out" "$res/"
  if [ "$status" = "ok" ]; then
    python3 "$here/extract.py" "$run" "$res/metrics.csv" > "$res/extract.log" 2>&1 \
      || { status="extract_failed"; cat "$res/extract.log"; }
    cat "$res/extract.log"
  fi

  python3 - "$res/meta.json" "$sc" "$status" "$code" "$runtime" "$patch" <<'EOF'
import json, sys
path, sc, status, code, runtime, patch = sys.argv[1:]
meta = {"scenario": sc, "status": status, "exit_code": int(code),
        "runtime_s": round(float(runtime), 1)}
if patch:
    meta["input_patch"] = patch
json.dump(meta, open(path, "w"), indent=1)
EOF
  rm -rf "$run"
  echo "::endgroup::"
done
