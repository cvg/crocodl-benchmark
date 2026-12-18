#!/usr/bin/env bash
# Step 4: Run NavVis reference triangulation.
# REF_ID is looked up from a table by LOCATION; override by setting REF_ID env var.
#
# Set env vars before running:
#   export CAPTURE_DIR=/media/HD18TB/armadillo/capture
#   export LOCATION=CAB
#   export REF_ID=...   (optional — auto-resolved from table below)

set -e

CAPTURE_DIR="${CAPTURE_DIR:?[ERROR] Set CAPTURE_DIR}"
LOCATION="${LOCATION:?[ERROR] Set LOCATION}"
SANDBOX="/local/home/tim/armadillo-2004_sandbox"

if [ -z "${REF_ID}" ]; then
  case "${LOCATION}" in
    LIN)          REF_ID="2022-07-03_08.30.21" ;;
    CAB)          REF_ID="2022-06-21_09.28.22+2022-06-25_11.14.36" ;;
    HGE)          REF_ID="2022-02-06_12.55.11+2022-02-26_16.21.10" ;;
    ARCHE_D2)     REF_ID="2023-07-13_16.10.09" ;;
    ARCHE_B3)     REF_ID="2023-07-12_11.28.35+2023-07-12_13.36.16" ;;
    ARCHE_B4)     REF_ID="2023-07-11_09.23.13" ;;
    ARCHE_B5)     REF_ID="2023-07-11_13.29.03" ;;
    ARCHE_GRANDE) REF_ID="2023-07-12_20.16.03" ;;
    ARCHE_STPA)   REF_ID="2023-07-14_09.38.48" ;;
    HYDRO)        REF_ID="2023-11-03_10.31.58+2023-11-03_13.51.06" ;;
    SUCCULENT)    REF_ID="2023-12-15_12.20.33+2023-12-15_13.47.02+2023-12-15_14.52.57" ;;
    DESIGN)       REF_ID="2023-12-08_10.51.38+2023-12-08_14.01.04+2023-12-08_14.54.05" ;;
    *)            echo "[ERROR] Unknown LOCATION: ${LOCATION}. Set REF_ID manually."; exit 1 ;;
  esac
fi

echo "=== 04 reference_triangulation: ${LOCATION} ==="
echo "  Capture: ${CAPTURE_DIR}/${LOCATION}"
echo "  Ref ID:  ${REF_ID}"
echo ""

singularity exec --nv \
  --bind "${CAPTURE_DIR}/${LOCATION}:/workspace/capture" \
  "${SANDBOX}" bash -s << INNEREOF
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
python -c 'import torch; print("cuda:", torch.cuda.is_available(), "| count:", torch.cuda.device_count())'
cd /workspace/software/lamar-benchmark-spot
python -m scantools.run_reference_triangulation \
  --capture_path /workspace/capture \
  --ref_id "${REF_ID}"
INNEREOF

echo ""
echo "Done. Reference triangulation completed for ${LOCATION}."
