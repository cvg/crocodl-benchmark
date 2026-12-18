#!/usr/bin/env bash
# Step 6: Run benchmarking for all 9 device combinations (spot/ios/hl x spot/ios/hl).
# Outputs to $LOCATION/benchmarking_all/ and logs to $LOCATION/benchmarking_all_output.txt.
#
# Set env vars before running:
#   export CAPTURE_DIR=/media/HD18TB/armadillo/capture
#   export LOCATION=CAB

set -e

CAPTURE_DIR="${CAPTURE_DIR:?[ERROR] Set CAPTURE_DIR}"
LOCATION="${LOCATION:?[ERROR] Set LOCATION}"
SANDBOX="/local/home/tim/armadillo-2004_sandbox"

CAPTURE="${CAPTURE_DIR}/${LOCATION}"
OUTPUT_DIR="${CAPTURE}/benchmarking_all"
LOG_FILE="${CAPTURE}/benchmarking_all_output.txt"
QUERIES_FILE="keyframes_pruned_subsampled.txt"
LOCAL_FEATURE="superpoint"
MATCHER="lightglue"
GLOBAL_FEATURE="netvlad"
DEVICES=("spot" "ios" "hl")

mkdir -p "${OUTPUT_DIR}"

echo "=== 06 benchmarking: ${LOCATION} ===" | tee "${LOG_FILE}"
echo "  Output:  ${OUTPUT_DIR}" | tee -a "${LOG_FILE}"
echo "  Queries: ${QUERIES_FILE}" | tee -a "${LOG_FILE}"
echo "" | tee -a "${LOG_FILE}"

# Required by read_benchmarking_dir.py to locate results.
echo "Starting benchmarking for scene: ${LOCATION} and queries file: ${QUERIES_FILE}" | tee -a "${LOG_FILE}"

for ref in "${DEVICES[@]}"; do
  for query in "${DEVICES[@]}"; do

    is_rig_flag=""
    if [[ "${query}" == "hl" || "${query}" == "spot" ]]; then
      is_rig_flag="--is_rig"
    fi

    ref_id="${ref}_map"
    query_id="${query}_query"

    echo "Running with ref_id=${ref_id} and query_id=${query_id} ..." | tee -a "${LOG_FILE}"

    singularity exec --nv \
      --bind "${OUTPUT_DIR}:/workspace/output_dir" \
      --bind "${CAPTURE}:/workspace/capture_dir" \
      "${SANDBOX}" bash -s << INNEREOF 2>&1 | tee -a "${LOG_FILE}"
set -e
export XDG_CACHE_HOME=/workspace/output_dir/.cache
export TORCH_HOME=/workspace/output_dir/.cache/torch
export HF_HOME=/workspace/output_dir/.cache/huggingface
export TRANSFORMERS_CACHE=/workspace/output_dir/.cache/huggingface/transformers
mkdir -p "\$XDG_CACHE_HOME" "\$TORCH_HOME" "\$HF_HOME" "\$TRANSFORMERS_CACHE"
export TORCH_LIBDIR=\$(python -c "import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))")
export LD_LIBRARY_PATH="\$TORCH_LIBDIR:\$LD_LIBRARY_PATH"
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
cd /workspace/software/lamar-benchmark-spot
python -m lamar.run \
  --ref_id "${ref_id}" \
  --query_id "${query_id}" \
  --retrieval "${GLOBAL_FEATURE}" \
  --feature "${LOCAL_FEATURE}" \
  --matcher "${MATCHER}" \
  --capture /workspace/capture_dir \
  --outputs /workspace/output_dir \
  --query_filename "${QUERIES_FILE}" \
  ${is_rig_flag}
INNEREOF

    echo "Done: ref_id=${ref_id} query_id=${query_id}" | tee -a "${LOG_FILE}"
    echo "" | tee -a "${LOG_FILE}"
  done
done

echo "Benchmarking completed for ${LOCATION}." | tee -a "${LOG_FILE}"
echo "Log saved to: ${LOG_FILE}"
