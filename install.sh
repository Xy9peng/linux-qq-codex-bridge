#!/bin/bash
# 2026/12/23 17:11:00  Maintainers  安装独立服务，不代替登录或自动启用群回复。
set -euo pipefail
cd "$(dirname "$0")"
[[ $(id -u) == 0 ]] || { echo 'Run as root'; exit 1; }
for cmd in Xvfb xauth xdotool openssl dbus-run-session gdbus runuser; do
    command -v "$cmd" >/dev/null
done
/usr/bin/python3 -c 'import pyatspi,gi; gi.require_version("Gtk","3.0"); from gi.repository import Gtk, Gdk'
base=/opt/nori-qq
test -x "$base/QQ/qq" && test -x "$base/codex" || { echo '请先安装 Linux QQ 和 Codex CLI'; exit 1; }
getent group nori-link >/dev/null || groupadd --system nori-link
for account in noriqq norimodel; do
    home="/var/lib/$account"
    id "$account" >/dev/null 2>&1 || useradd -r -U -m -d "$home" -s /usr/sbin/nologin "$account"
    test "$(getent passwd "$account" | cut -d: -f6)" = "$home"
    install -d -m700 -o "$account" -g "$account" "$home"
done
install -d -m750 -o root -g nori-link /etc/nori-qq
install -d -m700 -o norimodel -g norimodel /var/lib/norimodel/{.codex,cache}
test -e /var/lib/norimodel/lock || install -o norimodel -m600 /dev/null /var/lib/norimodel/lock
# 先在独立环境装分词库，再以模型账号预热词表，运行服务的文件系统保持只读。
umask 022
python3 -m venv "$base/venv"
"$base/venv/bin/python" -m pip install --only-binary=:all: -r requirements.txt
runuser -u norimodel -- env TIKTOKEN_CACHE_DIR=/var/lib/norimodel/cache "$base/venv/bin/python" -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'
install -m644 nori_access.py nori_chat.py nori_model.py nori_login.py nori_alert.py notify.py nori-probe.py screen.sh "$base/"
install -m644 nori-check.service nori-qq.service nori-access.service nori-model.service nori-login-probe.service nori-alert.service nori-alert.timer /etc/systemd/system/
systemctl daemon-reload
echo '已安装。请按 README 配置账号、登录及开启监听。'
