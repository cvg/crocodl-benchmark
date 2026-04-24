#!/bin/bash

# Flags and arguments:
# --input_path : path to the raw phone data directory
# --capture_path : path to the capture directory (where files are saved)
# --sessions : list of sessions to be merged together into a single navvis session
# --num_workers_mesh: number of processing cores to be used for merging

# If you are using this script, please consider that it uses a lot of RAM since it has to load meshes.

if [ -z "$CAPTURE_DIR" ]; then
  echo "[ERROR] CAPTURE_DIR env var not set. Make sure to export CAPTURE_DIR=/path/to/data/root."
  exit 1
fi

if [ -z "$LOCATION" ]; then
  echo "[ERROR] LOCATION env var not set. Make sure to export LOCATION=location."
  exit 1
fi

CAPTURE="${CAPTURE_DIR}/${LOCATION}"
INPUT_DIR="${CAPTURE}/raw/navvis"
NAVVIS_SESSIONS_FILE="${CAPTURE}/navvis_sessions.txt"
if [ ! -f "$NAVVIS_SESSIONS_FILE" ]; then
    echo "[ERROR] navvis_sessions.txt not found at $NAVVIS_SESSIONS_FILE"
    exit 1
fi
mapfile -t SESSIONS < "$NAVVIS_SESSIONS_FILE"

echo "You are running with parameters: "
echo "  Capture: ${CAPTURE}"
echo "  Input path: ${INPUT_DIR}"
echo "  Session(s): ${SESSIONS[@]}"

read -p "Do you want to continue? (y/n): " answer

if [[ ! "$answer" =~ ^[Yy]$ ]]; then
    echo "Execution aborted."
    exit 1
fi

echo "Running pipeline_scans on $LOCATION inside a Docker ..."

docker run --rm \
  -v "$INPUT_DIR":/data/input_dir \
  -v "$CAPTURE":/data/capture_dir \
  croco:scantools \
  python3 -m pipelines.pipeline_scans \
      --input_path /data/input_dir \
      --capture_path /data/capture_dir \
      --sessions "${SESSIONS[@]}" \
      --num_workers 2

echo "Done, pipeline_scans process completed on $LOCATION."