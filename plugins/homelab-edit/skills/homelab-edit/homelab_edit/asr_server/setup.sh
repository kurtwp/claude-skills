#!/usr/bin/env bash
# Installs the transcriber into the folder this script is in (no sudo, nothing outside it).
# Usage: setup.sh [cpu]     "cpu" installs the smaller PyTorch without NVIDIA support.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
mkdir -p in out tmp
export HF_HOME="$PWD/hf" TMPDIR="$PWD/tmp" PIP_NO_CACHE_DIR=1
MODEL="${MODEL:-nyrahealth/CrisperWhisper}"

if [ ! -x .venv/bin/pip ]; then
  # Ubuntu Server ships python3 without ensurepip, so bring pip in from pypa.
  python3 -m venv --without-pip .venv
  curl -fsSL https://bootstrap.pypa.io/get-pip.py -o tmp/get-pip.py
  .venv/bin/python tmp/get-pip.py -q
fi
if [ "${1:-}" = cpu ]; then
  .venv/bin/pip install -q torch --index-url https://download.pytorch.org/whl/cpu
else
  .venv/bin/pip install -q torch
fi
.venv/bin/pip install -q "transformers>=5.27,<6" accelerate numpy
.venv/bin/python - "$MODEL" <<'PY'
import sys
from huggingface_hub import snapshot_download
print("model at", snapshot_download(sys.argv[1], ignore_patterns=["*.msgpack", "*.h5", "*.ot", "*.bin", "*fp32*"]))
PY
touch .ready
.venv/bin/python -c "import torch, transformers; print('torch', torch.__version__, 'transformers', transformers.__version__, 'cuda', torch.cuda.is_available())"
