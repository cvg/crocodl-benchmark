#!/usr/bin/env bash
# Step 5: Create map/query combined sessions and prune query keyframes.
# Copies {spot,ios,hl}_{map,query}.txt from split_all/ to the location root,
# then runs run_map_query_split_manual and run_query_pruning.
#
# Prerequisite: populate split_all/{spot,ios,hl}_{map,query}.txt manually
# before running this script.
#
# Set env vars before running:
#   export CAPTURE_DIR=/media/HD18TB/armadillo/capture
#   export LOCATION=CAB

set -e

CAPTURE_DIR="${CAPTURE_DIR:?[ERROR] Set CAPTURE_DIR}"
LOCATION="${LOCATION:?[ERROR] Set LOCATION}"
SANDBOX="/local/home/tim/armadillo-2004_sandbox"

CAPTURE="${CAPTURE_DIR}/${LOCATION}"

echo "=== 05 map_query_split: ${LOCATION} ==="
echo "  Capture: ${CAPTURE}"
echo ""

# ── 5a. Copy split_all txts to location root ──────────────────────────────────
echo "[5a] Copying split_all/*.txt to ${CAPTURE}/ ..."
for f in spot_map spot_query ios_map ios_query hl_map hl_query; do
    src="${CAPTURE}/split_all/${f}.txt"
    if [ -f "${src}" ]; then
        cp "${src}" "${CAPTURE}/${f}.txt"
        echo "  ${f}.txt: $(wc -l < ${CAPTURE}/${f}.txt) sessions"
    else
        echo "  WARNING: ${src} not found — skipping"
    fi
done

# ── 5b. Run map/query split ───────────────────────────────────────────────────
echo ""
echo "[5b] Running run_map_query_split_manual ..."
singularity exec --nv \
  --bind "${CAPTURE_DIR}:/workspace/capture/" \
  "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
python -c 'import torch; print("cuda:", torch.cuda.is_available(), "| count:", torch.cuda.device_count())'
cd /workspace/software/lamar-benchmark-spot
python -m scantools.run_map_query_split_manual \
  --capture_path /workspace/capture/ \
  --location ${LOCATION} \
  --spotm --spotq --iosm --iosq --hlm --hlq
INNEREOF
echo "[5b] run_map_query_split_manual done."

# ── 5c. Run query pruning ─────────────────────────────────────────────────────
echo ""
echo "[5c] Running run_query_pruning ..."
singularity exec --nv \
  --bind "${CAPTURE}:/workspace/capture" \
  "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
python -c 'import torch; print("cuda:", torch.cuda.is_available(), "| count:", torch.cuda.device_count())'
cd /workspace/software/lamar-benchmark-spot
python -m scantools.run_query_pruning \
  --capture_path /workspace/capture
INNEREOF
echo "[5c] run_query_pruning done."

echo ""
echo "Done. Map/query split + pruning completed for ${LOCATION}."
