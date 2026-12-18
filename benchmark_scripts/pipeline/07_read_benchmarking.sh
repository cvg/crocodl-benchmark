#!/usr/bin/env bash
# Step 7: Read benchmarking results and print recall confusion matrices.
# Reads from benchmarking_all/ by default; override with BENCHMARKING_DIR env var.
#
# Set env vars before running:
#   export CAPTURE_DIR=/media/HD18TB/armadillo/capture
#   export LOCATION=CAB
#   export BENCHMARKING_DIR=benchmarking_all   (optional, this is the default)

set -e

CAPTURE_DIR="${CAPTURE_DIR:?[ERROR] Set CAPTURE_DIR}"
LOCATION="${LOCATION:?[ERROR] Set LOCATION}"
SANDBOX="/local/home/tim/armadillo-2004_sandbox"
BENCHMARKING_DIR="${BENCHMARKING_DIR:-benchmarking_all}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
READ_SCRIPT="${REPO_DIR}/lamar/read_benchmarking_dir.py"

CAPTURE="${CAPTURE_DIR}/${LOCATION}"

echo "=== 07 read_benchmarking: ${LOCATION} ==="
echo "  Benchmarking dir: ${BENCHMARKING_DIR}"
echo ""

singularity exec --nv \
  --bind "${CAPTURE}:/workspace/capture" \
  --bind "${REPO_DIR}:/workspace/repo" \
  "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
cd /workspace/software/lamar-benchmark-spot
python /workspace/repo/lamar/read_benchmarking_dir.py \
  --benchmarking_dir /workspace/capture/${BENCHMARKING_DIR} \
  --capture_path /workspace/capture \
  --conf_matrix
INNEREOF

echo "Done."
