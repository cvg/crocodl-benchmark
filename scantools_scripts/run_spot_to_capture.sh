#!/usr/bin/env bash

# Flags and arguments:
# --input_path : path to the merged spot bagfiles directory
# --capture_path : path to the capture directory
# --output_path : where to write sessions/ (sessions written directly here as output_path/<session_id>/)
# --overwrite : overwrite existing sessions

if [ -z "$CAPTURE_DIR" ]; then
  echo "[ERROR] CAPTURE_DIR env var not set. Make sure to export CAPTURE_DIR=/path/to/data/root."
  exit 1
fi

if [ -z "$LOCATION" ]; then
  echo "[ERROR] LOCATION env var not set. Make sure to export LOCATION=location."
  exit 1
fi

CAPTURE="${CAPTURE_DIR}/${LOCATION}"
INPUT_DIR="${CAPTURE}/raw/spot/merged"
OUTPUT_DIR="${CAPTURE}/capture/spot"

echo "You are running with parameters: "
echo "  Capture   : ${CAPTURE}"
echo "  Input path: ${INPUT_DIR}"
echo "  Output    : ${OUTPUT_DIR}"

read -p "Do you want to continue? (y/n): " answer

if [[ ! "$answer" =~ ^[Yy]$ ]]; then
    echo "Execution aborted."
    exit 1
fi

echo "Running run_spot_to_capture on $LOCATION ..."

python3 -m scantools.run_spot_to_capture \
    --input_path "$INPUT_DIR" \
    --capture_path "$OUTPUT_DIR" \
    --overwrite

echo "Done, run_spot_to_capture process completed on $LOCATION."
