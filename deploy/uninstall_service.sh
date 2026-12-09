#!/usr/bin/env bash
set -euo pipefail

MAIN_UNIT="voxcpm2.service"
CONTROL_UNIT="qwen3-tts-control.service"
REMOVE_MANAGER=0

for arg in "$@"; do
  case "$arg" in
    --all) REMOVE_MANAGER=1 ;;
    *) echo "未知参数：$arg" >&2; exit 2 ;;
  esac
done

if [[ $EUID -ne 0 ]]; then
  exec sudo -E bash "$0" "$@"
fi

systemctl disable --now "$MAIN_UNIT" >/dev/null 2>&1 || systemctl stop "$MAIN_UNIT" >/dev/null 2>&1 || true
rm -f "/etc/systemd/system/$MAIN_UNIT"
systemctl reset-failed "$MAIN_UNIT" >/dev/null 2>&1 || true

if [[ $REMOVE_MANAGER -eq 1 ]]; then
  systemctl disable --now "$CONTROL_UNIT" >/dev/null 2>&1 || true
  rm -f "/etc/systemd/system/$CONTROL_UNIT"
  systemctl reset-failed "$CONTROL_UNIT" >/dev/null 2>&1 || true
fi

systemctl daemon-reload
if [[ $REMOVE_MANAGER -eq 1 ]]; then
  echo "音频服务和本机管理端均已卸载；项目文件与音频文件未删除。"
else
  echo "音频服务已卸载；本机管理端仍保留在 http://localhost:8011/。"
fi