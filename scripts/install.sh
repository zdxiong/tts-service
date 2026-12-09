#!/usr/bin/env bash
set -euo pipefail

ENVDIR="${VOXCPM_ENV:-/home/xiongzhendong/miniconda3/envs/qwen3-tts}"
MIRROR="${PIP_MIRROR:-https://pypi.tuna.tsinghua.edu.cn/simple}"

echo "=== 安装 VoxCPM2 ==="
"$ENVDIR/bin/python" -m pip install --upgrade pip
"$ENVDIR/bin/python" -m pip install "voxcpm==2.0.3" modelscope -i "$MIRROR"
echo "VoxCPM2 安装完成"
