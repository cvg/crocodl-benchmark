#!/usr/bin/env bash
# Step 1: Process raw Spot .bag files into capture sessions.
# Includes nano_to_micro timestamp conversion if a nano/ subdir is found.
#
# Set env vars before running:
#   export CAPTURE_DIR=/media/HD18TB/armadillo/capture
#   export LOCATION=CAB
#
# Expected layout:
#   $CAPTURE_DIR/$LOCATION/raw/spot/     - raw .bag files
#   $CAPTURE_DIR/$LOCATION/capture_spot/ - output (created by this script)

set -e

CAPTURE_DIR="${CAPTURE_DIR:?[ERROR] Set CAPTURE_DIR}"
LOCATION="${LOCATION:?[ERROR] Set LOCATION}"
SANDBOX="/local/home/tim/armadillo-2004_sandbox"

CAPTURE="${CAPTURE_DIR}/${LOCATION}"
BAG_DIR="${CAPTURE}/raw/spot"
NORMALIZED_DIR="${CAPTURE}/raw/spot_normalized"
CAPTURE_SPOT="${CAPTURE}/capture_spot"

echo "=== 01 spot_to_capture: ${LOCATION} ==="
echo "  BAG dir:  ${BAG_DIR}"
echo "  Output:   ${CAPTURE_SPOT}"
echo ""

# ── 1a. Normalize bag filenames via symlinks ──────────────────────────────────
# process_recordings requires bags named with a date prefix.
echo "[1a] Creating normalized bag symlinks ..."
mkdir -p "${NORMALIZED_DIR}"
count=0
for bag in "${BAG_DIR}"/*.bag; do
    [ -f "$bag" ] || { echo "  No .bag files found in ${BAG_DIR}"; break; }
    name=$(basename "$bag")
    date="${name:0:16}"
    ln -sf "../spot/${name}" "${NORMALIZED_DIR}/${date}-${LOCATION}.bag"
    echo "  ${name} -> ${date}-${LOCATION}.bag"
    count=$((count+1))
done
echo "  ${count} bag(s) linked."

# ── 1b. Extract bags → capture_spot ──────────────────────────────────────────
echo ""
echo "[1b] Running process_recordings ..."
singularity exec --nv \
  --bind "${CAPTURE_DIR}:/workspace/capture" \
  "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:/opt/ros/noetic/lib:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
export PYTHONPATH=/opt/ros/noetic/lib/python3/dist-packages:\$PYTHONPATH
cd /workspace/software/lamar-benchmark-spot
python -m scantools.process_recordings \
  --input_path /workspace/capture/${LOCATION}/raw/spot_normalized \
  --capture_path /workspace/capture/${LOCATION}/capture_spot \
  --overwrite
INNEREOF

# ── 1c. Clean up normalized symlinks ─────────────────────────────────────────
rm -rf "${NORMALIZED_DIR}"
echo "[1c] Symlinks cleaned up."

# ── 1d. nano_to_micro (if nano/ subdir produced by extraction) ───────────────
NANO_DIR="${CAPTURE_SPOT}/nano"
if [ -d "${NANO_DIR}" ]; then
  echo ""
  echo "[1d] Running nano_to_micro on ${NANO_DIR} ..."
  singularity exec \
    --bind "${NANO_DIR}:/workspace/capture_path" \
    "${SANDBOX}" bash -s << INNEREOF
cd /workspace/software/lamar-benchmark-spot
python -m scantools.run_nano_to_micro \
  --capture_path /workspace/capture_path
INNEREOF
  echo "[1d] nano_to_micro done."
else
  echo "[1d] No nano/ subdir found — skipping nano_to_micro."
fi

echo ""
echo "Done. Sessions in: ${CAPTURE_SPOT}/"
ls "${CAPTURE_SPOT}/"
