#!/usr/bin/env bash
set -euo pipefail

ROOT="${VOXCPM_ROOT:-/home/xiongzhendong/qwen3-tts}"
MAIN_UNIT="voxcpm2.service"
HEALTH_URL="http://127.0.0.1:8010/api/health"

if [[ $EUID -ne 0 ]]; then
  exec sudo -E bash "$0" "$@"
fi

if [[ ! -f "/etc/systemd/system/$MAIN_UNIT" ]]; then
  echo "服务尚未安装，请先运行 deploy/install_service.sh。" >&2
  exit 1
fi

cd "$ROOT"
systemctl start "$MAIN_UNIT"

for _ in $(seq 1 40); do
  if curl -fsS "$HEALTH_URL" >/dev/null 2>&1; then
    echo "声笺音频服务已启动：http://localhost:8010"
    exit 0
  fi
  sleep 0.5
done

echo "服务进程已启动，但健康检查未通过。" >&2
journalctl -u "$MAIN_UNIT" -n 30 --no-pager >&2 || true
exit 1