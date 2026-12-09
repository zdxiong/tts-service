#!/usr/bin/env bash
set -euo pipefail

ROOT="${VOXCPM_ROOT:-/home/xiongzhendong/qwen3-tts}"
MAIN_UNIT="voxcpm2.service"
CONTROL_UNIT="qwen3-tts-control.service"
HEALTH_URL="http://127.0.0.1:8010/api/health"

if [[ $EUID -ne 0 ]]; then
  exec sudo -E bash "$0" "$@"
fi

cd "$ROOT"
chmod +x deploy/*.sh deploy/service_manager.py

install -m 0644 deploy/voxcpm2.service "/etc/systemd/system/$MAIN_UNIT"
install -m 0644 deploy/qwen3-tts-control.service "/etc/systemd/system/$CONTROL_UNIT"
systemctl daemon-reload

systemctl enable "$CONTROL_UNIT"
if ! systemctl is-active --quiet "$CONTROL_UNIT"; then
  systemctl start "$CONTROL_UNIT"
fi

systemctl enable "$MAIN_UNIT"
if ! systemctl restart "$MAIN_UNIT"; then
  echo "音频服务启动失败。管理端仍可访问：http://localhost:8011/" >&2
  echo "请检查 port 8010 是否被其他进程占用：" >&2
  ss -ltnp | grep ':8010' || true
  exit 1
fi

for _ in $(seq 1 40); do
  if curl -fsS "$HEALTH_URL" >/dev/null 2>&1; then
    echo "声笺音频服务已安装并启动：http://localhost:8010"
    echo "本机管理端已启动：http://localhost:8011"
    exit 0
  fi
  sleep 0.5
done

echo "systemd 已启动音频服务，但健康检查尚未通过。" >&2
journalctl -u "$MAIN_UNIT" -n 30 --no-pager >&2 || true
exit 1