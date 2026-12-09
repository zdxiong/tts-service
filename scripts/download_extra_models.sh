#!/usr/bin/env bash
set -euo pipefail

echo "VoxCPM2 使用单一模型，不需要额外下载音色或语言模型。"
exec bash "$(dirname "$0")/download_models.sh"
