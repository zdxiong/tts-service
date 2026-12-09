#!/usr/bin/env bash
set -euo pipefail

ENVDIR="${VOXCPM_ENV:-/home/xiongzhendong/miniconda3/envs/qwen3-tts}"
ROOT="${VOXCPM_ROOT:-/home/xiongzhendong/qwen3-tts}"
MODEL_DIR="$ROOT/models/VoxCPM2"

mkdir -p "$MODEL_DIR"
"$ENVDIR/bin/python" - "$MODEL_DIR" <<'PY'
import sys
from modelscope import snapshot_download

target = sys.argv[1]
print(f"下载 OpenBMB/VoxCPM2 -> {target}")
snapshot_download("OpenBMB/VoxCPM2", local_dir=target)
print("DONE", target)
PY
