# 2026/12/23 17:11:00  Maintainers  公开配置示例，运行时身份与凭据由部署者提供。
"""独立的只读 QQ 登录检查。仅向 systemd 返回状态码，不能联网或接触邮箱。"""
from collections import deque
import os
from pathlib import Path
import re
import nori_access as ui

ONLINE, LOGIN, VERIFY, UNKNOWN = 0, 10, 11, 12
SECURITY = re.compile(r'安全验证|安全校验|身份验证|验证身份|验证你的身份|设备验证|人脸识别|短信验证|'
                      r'验证手机号|滑动.*拼图|完成验证|安全检查|验证码登录|security verification', re.I)
SIGN_IN = re.compile(r'重新登[录陆]|扫码登[录陆]|扫描二维码|手机QQ.*(?:扫码|确认登录)|登录失效|'
                     r'登录已过期|账号已下线|已在其他设备登录|登录状态.*失效|sign in again', re.I)
SKIP = {'message-panel','ml-list','message-container','aio','two-col-layout__aside',
        'sidebar','user-profile-card','ProseMirror','recent-contact','group-member-list','q-toast'}


def inspect_frame(frame, secondary):
    """检查已显示的 frame。secondary 标识独立弹窗，主窗口只检查弹窗控件，返回状态码。"""
    queue = deque([(frame, secondary)])
    result = UNKNOWN
    # 排除聊天区、联系人、资料卡和输入框。只匹配系统提示，不保存控件原文。
    for _ in range(240):
        if not queue:
            break
        node, dialog = queue.popleft()
        if not node.getState().contains(ui.at.STATE_SHOWING):
            continue
        classes = {c for attr in node.getAttributes() if attr.startswith('class:') for c in attr[6:].split()}
        role = node.getRoleName()
        if 'container-sidebar' in classes and result == UNKNOWN:
            result = ONLINE
        if classes & SKIP or any(c.startswith('buddy-profile') for c in classes):
            continue
        dialog = dialog or role in ('dialog','alert') or any(
            re.search(r'(^|[-_])(dialog|modal|verify|verification|login|security)([-_]|$)', c) for c in classes)
        if dialog and role in ('static','push button','alert','dialog','frame','heading','document web'):
            label = (node.name or '')[:120]
            if SECURITY.search(label):
                return VERIFY
            if SIGN_IN.search(label):
                result = LOGIN
        if 0 < node.childCount <= 60:
            queue.extend((child, dialog) for child in node)
    return result


def probe():
    """无参数，只读小号窗口。优先识别验证弹窗，无法判断时返回未知，避免将短暂故障当作掉线。"""
    mapped = set(ui.mapped_windows())
    # 此版本已实测的登录窗口为 320×460，主界面为 1080×640。只认实际映射的窗口。
    main = any(r[2:] == (1080,640) for r in mapped)
    login = any(r[2:] == (320,460) for r in mapped)
    if login and not main:
        return LOGIN
    results = []
    for app in ui.at.Registry.getDesktop(0):
        for frame in app:
            if frame.getRoleName() not in ('frame','dialog','alert'):
                continue
            bounds = ui.rect(frame)
            if bounds not in mapped or min(bounds[2:]) < 100:
                continue
            # 成员资料卡的宽度固定为 322，频繁打开时不应读卡片文字。
            if bounds[2] == 322:
                continue
            results.append(inspect_frame(frame, bounds[2:] != (1080,640)))
    if VERIFY in results:
        return VERIFY
    if LOGIN in results or login:
        return LOGIN
    return ONLINE if main and ONLINE in results else UNKNOWN


if __name__ == '__main__':
    try:
        ui.setup()
        status = probe()
    except Exception:
        status = UNKNOWN
    # 只传递一个数字状态，原子替换避免读取半份结果。时间由内核文件修改时间提供。
    path = Path('/run/nori-login/status')
    temp = path.with_name('next-' + str(os.getpid()))
    with temp.open('x') as fp:
        fp.write(str(status))
    temp.chmod(0o640)
    temp.replace(path)
    if status != ONLINE:
        print('login probe:', {LOGIN:'login', VERIFY:'verification', UNKNOWN:'unknown'}[status])
