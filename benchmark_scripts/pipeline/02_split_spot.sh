#!/usr/bin/env bash
# Step 2: Split raw Spot sessions into fixed-duration subsessions.
#
# Set env vars before running:
#   export CAPTURE_DIR=/media/HD18TB/armadillo/capture
#   export LOCATION=HGE

set -e

CAPTURE_DIR="${CAPTURE_DIR:?[ERROR] Set CAPTURE_DIR}"
LOCATION="${LOCATION:?[ERROR] Set LOCATION}"
SANDBOX="/local/home/tim/armadillo-2004_sandbox"

CAPTURE="${CAPTURE_DIR}/${LOCATION}"

echo "=== 02 split_spot: ${LOCATION} ==="
echo "  Capture: ${CAPTURE}"
echo ""

# ── 2a. Split spot sessions ───────────────────────────────────────────────────
echo "[2a] Running run_split_spot ..."
singularity exec --nv \
  --bind "${CAPTURE_DIR}:/workspace/capture" \
  "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
cd /workspace/software/lamar-benchmark-spot
python -m scantools.run_split_spot \
  --capture_path /workspace/capture/${LOCATION} \
  --max_session_duration 120
INNEREOF
echo "[2a] run_split_spot done."

echo ""
echo "Done. Spot sessions split for ${LOCATION}."
