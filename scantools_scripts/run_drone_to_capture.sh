#!/usr/bin/env bash

# Flags and arguments:
# --input_path  : path to the raw drone footage directory (raw/drone/)
# --capture_path: path to the capture directory
# --output_path : where to write sessions/ (optional, defaults to capture_path)
# --framerate   : frames per second to extract (default: 2)
# --run_slam    : run MASt3R global alignment to generate trajectories.txt (requires GPU)

if [ -z "$CAPTURE_DIR" ]; then
  echo "[ERROR] CAPTURE_DIR env var not set. Make sure to export CAPTURE_DIR=/path/to/data/root."
  exit 1
fi

if [ -z "$LOCATION" ]; then
  echo "[ERROR] LOCATION env var not set. Make sure to export LOCATION=location."
  exit 1
fi

CAPTURE="${CAPTURE_DIR}/${LOCATION}"
INPUT_DIR="${CAPTURE}/raw/drone"
OUTPUT_DIR="${CAPTURE}/capture/drone"
FRAMERATE=2
SLAM_DEVICE="cpu"


echo "You are running with parameters: "
echo "  Capture     : ${CAPTURE}"
echo "  Input path  : ${INPUT_DIR}"
echo "  Output      : ${OUTPUT_DIR}"
echo "  Framerate   : ${FRAMERATE} fps"
echo "  SLAM device : ${SLAM_DEVICE}"

read -p "Do you want to continue? (y/n): " answer

if [[ ! "$answer" =~ ^[Yy]$ ]]; then
    echo "Execution aborted."
    exit 1
fi

echo "Running run_drone_to_capture on $LOCATION ..."

python3 -m scantools.run_drone_to_capture \
    --input_path "$INPUT_DIR" \
    --capture_path "$CAPTURE" \
    --framerate "$FRAMERATE" \
    --output_path "$OUTPUT_DIR" \
    --run_slam \
    --slam_device "$SLAM_DEVICE" \

echo "Done, run_drone_to_capture process completed on $LOCATION."
