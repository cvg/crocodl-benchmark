#!/usr/bin/env bash
# Step 9: Generate Rerun visualizations (.rrd files).
# Uses host python3 (not singularity) — requires rerun-sdk installed locally.
# Produces: rerun/sessions.rrd, rerun/map_query.rrd
#
# Set env vars before running:
#   export CAPTURE_DIR=/media/HD18TB/armadillo/capture
#   export LOCATION=CAB

set -e

CAPTURE_DIR="${CAPTURE_DIR:?[ERROR] Set CAPTURE_DIR}"
LOCATION="${LOCATION:?[ERROR] Set LOCATION}"
SANDBOX="/local/home/tim/armadillo-2004_sandbox"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYPATH="${SANDBOX}/workspace/software/lamar-benchmark-spot"

CAPTURE="${CAPTURE_DIR}/${LOCATION}"

echo "=== 09 visualization (rerun): ${LOCATION} ==="
echo "  Output: ${CAPTURE}/visualizations/rerun/"
echo ""

# ── 9a. Sessions .rrd ────────────────────────────────────────────────────────
echo "[9a] rerun sessions ..."
PYTHONPATH="${PYPATH}" python3 "${REPO_DIR}/visualization/rerun_sessions.py" \
  --capture_path "${CAPTURE}" \
  --spot --ios --hl
echo "[9a] sessions.rrd done."

# ── 9b. Map/query .rrd ───────────────────────────────────────────────────────
echo ""
echo "[9b] rerun map_query ..."
PYTHONPATH="${PYPATH}" python3 "${REPO_DIR}/visualization/rerun_map_query.py" \
  --capture_path "${CAPTURE}" \
  --spot --ios --hl
echo "[9b] map_query.rrd done."

echo ""
echo "Done. Rerun files saved to: ${CAPTURE}/visualizations/rerun/"
