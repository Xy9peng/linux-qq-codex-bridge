#!/bin/bash
# 2026/12/23 17:11:00  Maintainers  公开配置示例，运行时身份与凭据由部署者提供。
# 在独立会话中启动虚拟屏幕和官方客户端，仅在运行目录保留显示授权与本地总线地址。
set -eu
umask 077
cd "$XDG_RUNTIME_DIR"
printf '%s\n' "$DBUS_SESSION_BUS_ADDRESS" >bus-address
# X 只开放本机套接字，随机口令不进入命令行。
touch "$XAUTHORITY"
printf 'add %s . %s\n' "$DISPLAY" "$(openssl rand -hex 16)" | xauth -q
Xvfb "$DISPLAY" -auth "$XAUTHORITY" -nolisten tcp -screen 0 1024x768x24 -noreset &
for delay in {1..60}; do
    if xdotool getdisplaygeometry >/dev/null 2>&1; then break; fi
    sleep 0.1
done
xdotool getdisplaygeometry >/dev/null
# 只对专用小号的独立会话开启屏幕阅读器。设置只留在私有 D-Bus 和内存中。
for prop in IsEnabled ScreenReaderEnabled; do
    gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus \
        --method org.freedesktop.DBus.Properties.Set org.a11y.Status "$prop" '<true>' >/dev/null
done
# 只向同一会话的无障碍服务公开控件树。保持浏览器沙箱和系统用户隔离。
cd /opt/nori-qq/QQ
exec ./qq --force-renderer-accessibility --disable-gpu --lang=zh-CN
