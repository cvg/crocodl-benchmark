#!/usr/bin/env bash
# Run all visualizations for LIN and CAB.
# Skips run_vis_map_query_renders.sh (video renders from mesh — too heavy).
#
# Usage: bash run_vis_all_locations.sh
# Run from: /local/home/tim/

set -e

CAPTURE_DIR="/media/HD18TB/armadillo/capture"
LOCATIONS=("LIN" "CAB")
SANDBOX="/local/home/tim/armadillo-2004_sandbox"
PYPATH="${SANDBOX}/workspace/software/lamar-benchmark-spot"

sing() {
  # sing <capture_bind> <python_module_and_args...>
  local bind="$1"; shift
  singularity exec --nv \
    --bind "${bind}:/workspace/capture/" \
    "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
cd /workspace/software/lamar-benchmark-spot
$@
INNEREOF
}

for LOCATION in "${LOCATIONS[@]}"; do
  CAPTURE="${CAPTURE_DIR}/${LOCATION}"
  echo ""
  echo "============================================================"
  echo "  Location: ${LOCATION}"
  echo "============================================================"

  # ── 1. map_query PNGs ────────────────────────────────────────────
  echo "[${LOCATION}] run_visualize_map_query ..."
  sing "${CAPTURE}" \
    python -m scantools.run_visualize_map_query \
      --capture_path /workspace/capture/ \
      --ios --spot --hl
  echo "[${LOCATION}] map_query done."

  # ── 2. map_query matrix PNGs ─────────────────────────────────────
  echo "[${LOCATION}] run_visualize_map_query_matrix (all device combos) ..."
  for pair in "--ios --spot" "--ios --hl" "--spot --hl"; do
    sing "${CAPTURE}" \
      python -m scantools.run_visualize_map_query_matrix \
        --capture_path /workspace/capture/ \
        $pair
  done
  sing "${CAPTURE}" \
    python -m scantools.run_visualize_map_query_matrix \
      --capture_path /workspace/capture/ \
      --ios --spot --hl
  echo "[${LOCATION}] map_query matrix done."

  # ── 3. trajectories ──────────────────────────────────────────────
  echo "[${LOCATION}] run_visualize_trajectories ..."
  sing "${CAPTURE_DIR}" \
    python -m scantools.run_visualize_trajectories \
      --capture_path /workspace/capture/ \
      --location ${LOCATION} \
      --spot --ios --hl
  echo "[${LOCATION}] trajectories done."

  # ── 4. rerun sessions ────────────────────────────────────────────
  echo "[${LOCATION}] rerun sessions ..."
  PYTHONPATH="${PYPATH}" python3 /local/home/tim/rerun_sessions.py \
    --capture_path "${CAPTURE}" \
    --spot --ios --hl
  echo "[${LOCATION}] rerun sessions done."

  # ── 5. rerun map_query ───────────────────────────────────────────
  echo "[${LOCATION}] rerun map_query ..."
  PYTHONPATH="${PYPATH}" python3 /local/home/tim/rerun_map_query.py \
    --capture_path "${CAPTURE}" \
    --spot --ios --hl
  echo "[${LOCATION}] rerun map_query done."

done

echo ""
echo "All visualizations complete for: ${LOCATIONS[*]}"
