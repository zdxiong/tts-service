#!/usr/bin/env bash
set -euo pipefail

ROOT="${VOXCPM_ROOT:-/home/xiongzhendong/qwen3-tts}"
ENVDIR="${VOXCPM_ENV:-/home/xiongzhendong/miniconda3/envs/qwen3-tts}"

cd "$ROOT"
export VOXCPM_ROOT="$ROOT"
exec "$ENVDIR/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port 8010
