# 2026/12/23 17:11:00  Maintainers  公开配置示例，运行时身份与凭据由部署者提供。
"""仅在隔离账号内运行。默认只统计可见控件类型，显示模式只向用户的 SSH 会话传输图像。"""
import collections
import os
from pathlib import Path
import sys

runtime = Path('/run/nori-qq')
os.environ.update(DISPLAY=':97', XDG_RUNTIME_DIR=str(runtime),
                  XAUTHORITY=str(runtime / 'Xauthority'),
                  DBUS_SESSION_BUS_ADDRESS=(runtime / 'bus-address').read_text().strip())

if sys.argv[1:] == ['screen']:
    # 仅供本人的本机窗口使用，不保存屏幕文件或写入日志。
    import gi
    gi.require_version('Gdk', '3.0')
    from gi.repository import Gdk
    root = Gdk.get_default_root_window()
    frame = Gdk.pixbuf_get_from_window(root, 0, 0, root.get_width(), root.get_height())
    sys.stdout.buffer.write(frame.save_to_bufferv('png', [], [])[1])
elif not sys.argv[1:]:
    # 不读取控件名称或文本内容，不返回账号、二维码、聊天正文或昵称。
    import pyatspi as at
    queue = collections.deque([at.Registry.getDesktop(0)])
    roles = collections.Counter()
    visible = collections.Counter()
    skipped = 0
    while queue and sum(roles.values()) < 1500:
        item = queue.popleft()
        try:
            role = item.getRoleName()
            roles[role] += 1
            if item.getState().contains(at.STATE_SHOWING):
                visible[role] += 1
            for i in range(min(item.childCount, 150)):
                queue.append(item.getChildAtIndex(i))
        except Exception:
            skipped += 1
    print('Accessible roles:', dict(roles))
    print('Showing:', dict(visible), 'unavailable:', skipped)
else:
    sys.exit(2)
