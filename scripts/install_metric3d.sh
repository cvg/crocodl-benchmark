#!/usr/bin/env bash

root_folder=$(realpath $(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/..)
source ${root_folder}/scripts/load_env.sh

# Install Metric3Dv2 inference dependencies declared in pyproject.toml
# [project.optional-dependencies.metric3d]: mmengine, mmcv-lite, timm, xformers.
# mmcv-lite is pure Python — no CUDA compilation or openmim needed.
python -m pip install -e "${root_folder}[metric3d]"

# Pre-download Metric3Dv2 ViT-Large weights into the torch hub cache so the
# first benchmark run doesn't need internet access.
python - <<'EOF'
import torch
print("Downloading Metric3Dv2 ViT-Large weights via torch.hub ...")
torch.hub.load('yvanyin/metric3d', 'metric3d_vit_large', pretrain=True,
               force_reload=True)
print("Done.")
EOF
