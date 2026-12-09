#!/usr/bin/env bash
set -euo pipefail

ROOT="${VOXCPM_ROOT:-/home/xiongzhendong/qwen3-tts}"
exec /usr/bin/python3 "$ROOT/deploy/service_manager.py" --root "$ROOT" --status