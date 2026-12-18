#!/usr/bin/env bash
# Extract CAB spot .bag files into capture_spot/ sessions.
# Run after each batch of bags is downloaded to raw/spot/.
# Usage: bash run_extract_cab_spot.sh

set -e

BAG_DIR=/media/HD18TB/armadillo/capture/CAB/raw/spot
NORMALIZED_DIR=/media/HD18TB/armadillo/capture/CAB/raw/spot_normalized
CAPTURE_DIR=/media/HD18TB/armadillo/capture

echo "=== Creating normalized bag symlinks (relative, so they resolve inside singularity) ==="
mkdir -p "$NORMALIZED_DIR"
for bag in "$BAG_DIR"/*.bag; do
    [ -f "$bag" ] || continue
    name=$(basename "$bag")
    date="${name:0:16}"
    normalized="${date}-CAB.bag"
    # relative symlink: spot_normalized/ sits next to spot/
    ln -sf "../spot/${name}" "$NORMALIZED_DIR/$normalized"
    echo "  $name  ->  $normalized"
done

echo ""
echo "=== Running extraction inside singularity ==="
singularity exec --nv \
  --bind "$CAPTURE_DIR:/workspace/capture" \
  /local/home/tim/armadillo-2004_sandbox bash -c "
    set -e
    export TORCH_LIBDIR=\$(python -c \"import torch, os; print(os.path.join(os.path.dirname(torch.__file__), 'lib'))\")
    export LD_LIBRARY_PATH=\"\$TORCH_LIBDIR:\$LD_LIBRARY_PATH\"
    export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libGLX.so.0:/usr/lib/x86_64-linux-gnu/libGLdispatch.so.0:/usr/lib/x86_64-linux-gnu/libOpenGL.so.0
    cd /workspace/software/lamar-benchmark-spot
    python -m scantools.process_recordings \
      --input_path /workspace/capture/CAB/raw/spot_normalized \
      --capture_path /workspace/capture/CAB/capture_spot \
      --overwrite
  "

echo ""
echo "=== Cleaning up normalized symlink dir ==="
rm -rf "$NORMALIZED_DIR"

echo ""
echo "=== Done! Sessions extracted to: $CAPTURE_DIR/CAB/capture_spot/ ==="
ls /media/HD18TB/armadillo/capture/CAB/capture_spot/
