#!/usr/bin/env bash
# Step 3: Run full alignment pipeline (pipeline_sequence).
# Aligns all device sessions to the NavVis reference frame.
#
# Set env vars before running:
#   export CAPTURE_DIR=/media/HD18TB/armadillo/capture
#   export LOCATION=CAB

set -e

CAPTURE_DIR="${CAPTURE_DIR:?[ERROR] Set CAPTURE_DIR}"
LOCATION="${LOCATION:?[ERROR] Set LOCATION}"
SANDBOX="/local/home/tim/armadillo-2004_sandbox"

echo "=== 03 align: ${LOCATION} ==="
echo "  Capture root: ${CAPTURE_DIR}"
echo "  Location:     ${LOCATION}"
echo ""

singularity exec --nv \
  --bind "${CAPTURE_DIR}:/workspace/capture" \
  "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
python -c 'import torch; print("cuda:", torch.cuda.is_available(), "| count:", torch.cuda.device_count())'
cd /workspace/software/lamar-benchmark-spot
python -m pipelines.pipeline_sequence \
  --capture_root /workspace/capture \
  --scene ${LOCATION}
INNEREOF

echo ""
echo "Done. Alignment completed for ${LOCATION}."
