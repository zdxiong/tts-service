#!/usr/bin/env bash
set -euo pipefail

MAIN_UNIT="voxcpm2.service"

if [[ $EUID -ne 0 ]]; then
  exec sudo -E bash "$0" "$@"
fi

systemctl stop "$MAIN_UNIT" "$@"
echo "声笺音频服务已停止；开机自启设置保持不变。"