#!/usr/bin/env bash
# Step 8: Generate standard visualizations (PNG outputs via singularity).
# Produces: map_query PNGs, map_query matrix PNGs, trajectory PNGs.
#
# Set env vars before running:
#   export CAPTURE_DIR=/media/HD18TB/armadillo/capture
#   export LOCATION=CAB

set -e

CAPTURE_DIR="${CAPTURE_DIR:?[ERROR] Set CAPTURE_DIR}"
LOCATION="${LOCATION:?[ERROR] Set LOCATION}"
SANDBOX="/local/home/tim/armadillo-2004_sandbox"

CAPTURE="${CAPTURE_DIR}/${LOCATION}"

echo "=== 08 visualization (standard): ${LOCATION} ==="
echo ""

# ── 8a. map_query PNGs ────────────────────────────────────────────────────────
echo "[8a] run_visualize_map_query ..."
singularity exec --nv \
  --bind "${CAPTURE}:/workspace/capture/" \
  "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
cd /workspace/software/lamar-benchmark-spot
python -m scantools.run_visualize_map_query \
  --capture_path /workspace/capture/ \
  --ios --spot --hl
INNEREOF
echo "[8a] map_query done."

# ── 8b. map_query matrix PNGs ─────────────────────────────────────────────────
echo ""
echo "[8b] run_visualize_map_query_matrix (all device pairs + triple) ..."
for pair in "--ios --spot" "--ios --hl" "--spot --hl"; do
  singularity exec --nv \
    --bind "${CAPTURE}:/workspace/capture/" \
    "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
cd /workspace/software/lamar-benchmark-spot
python -m scantools.run_visualize_map_query_matrix \
  --capture_path /workspace/capture/ \
  ${pair}
INNEREOF
done
singularity exec --nv \
  --bind "${CAPTURE}:/workspace/capture/" \
  "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
cd /workspace/software/lamar-benchmark-spot
python -m scantools.run_visualize_map_query_matrix \
  --capture_path /workspace/capture/ \
  --ios --spot --hl
INNEREOF
echo "[8b] matrix done."

# ── 8c. Trajectory PNGs ─────���─────────────────────────────────────────────────
echo ""
echo "[8c] run_visualize_trajectories ..."
singularity exec --nv \
  --bind "${CAPTURE_DIR}:/workspace/capture/" \
  "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
cd /workspace/software/lamar-benchmark-spot
python -m scantools.run_visualize_trajectories \
  --capture_path /workspace/capture/ \
  --location ${LOCATION} \
  --spot --ios --hl
INNEREOF
echo "[8c] trajectories done."

echo ""
echo "Done. Standard visualizations completed for ${LOCATION}."
echo "Output: ${CAPTURE}/visualizations/"
