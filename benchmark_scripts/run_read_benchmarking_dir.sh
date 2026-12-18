#!/bin/bash

# Reads recall results directly from a benchmarking output directory (pose_estimation/).
# Does not require a redirected stdout file.
#
# Usage: $0 <benchmarking_dir> <capture_path>
# Example:
#   ./run_read_benchmarking_dir.sh /path/to/LIN/benchmarking_all /path/to/LIN

BENCHMARKING_DIR="$1"
CAPTURE_PATH="$2"

if [ -z "$BENCHMARKING_DIR" ] || [ -z "$CAPTURE_PATH" ]; then
  echo "Usage: $0 <benchmarking_dir> <capture_path>"
  echo "Example: $0 /local/home/plukovic/mnt/capture/LIN/benchmarking_all /local/home/plukovic/mnt/capture/LIN"
  exit 1
fi

echo "Reading benchmarking results from: ${BENCHMARKING_DIR}"
echo "Capture path: ${CAPTURE_PATH}"

python -m lamar.read_benchmarking_dir \
  --benchmarking_dir "$BENCHMARKING_DIR" \
  --capture_path "$CAPTURE_PATH" \
  --conf_matrix
