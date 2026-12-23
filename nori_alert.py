# 2026/12/23 17:11:00  Maintainers  公开配置示例，运行时身份与凭据由部署者提供。
"""QQ 登录告警。只处理探测状态码，使用已有的 Gmail 收件人和发信配置。"""
import datetime
import json
import os
from pathlib import Path
import stat
import time
from notify import send_mail

STATE = Path('/var/lib/nori-alert/incident.json')
REASONS = {10: '需要重新登录或扫码', 11: '需要完成安全验证'}


def sample(path, now):
    """从 path 读取最新状态码与采样时间。按 now 排除陈旧结果、非普通文件和软链接。"""
    try:
        with os.fdopen(os.open(str(path), os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW),'rb') as fp:
            info = os.fstat(fp.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 <= now - info.st_mtime < 45:
                return None
            code = int(fp.read(4))
            if code in (0,10,11,12):
                return code, int(info.st_mtime)
    except (OSError,ValueError):
        return None


def check(state, code, stamp):
    """按 code 与 stamp 推进 state 中的事件，连续两次异常后通知，连续两次正常后复位。"""
    previous = state.get('last',0)
    if 0 <= stamp - previous < 30 and previous:
        return
    # 两次间隔过远或状态未知时重新累计，已发邮件的事件仍保持静默。
    if not 0 < stamp - previous < 150 or code == 12:
        state['hits'] = state['healthy'] = 0
    state['last'] = stamp
    if code == 12:
        return
    if code == 0:
        state['hits'] = 0
        state['healthy'] = state.get('healthy',0) + 1
        if state['healthy'] >= 2:
            state.clear()
            state.update(last=stamp,healthy=2)
        return
    state['healthy'] = 0
    state['hits'] = min(2,state.get('hits',0)+1)
    if state['hits'] < 2 or state.get('sent') or stamp < state.get('retry',0):
        return
    # 邮件仅由固定文案和北京时间组成。登录、验证页面间切换视为同一次事件。
    reason = REASONS[code]
    when = datetime.datetime.fromtimestamp(stamp, datetime.timezone(datetime.timedelta(hours=8)))
    body = ('北京时间 {:%Y-%m-%d %H:%M}，云服务器上的 Nori QQ 小号{}。\n'
            '群聊回复可能已暂停。请在本人电脑上打开 Nori 的 QQ 查看窗口（nori-view.ps1），'
            '核对设备，在手机 QQ 中完成登录或安全验证。\n'
            '请勿通过邮件发送密码、二维码或验证码。').format(when,reason)
    try:
        send_mail('[Nori] 腾讯 QQ '+reason,body)
    except OSError as error:
        # 网络或代理故障只重试当前仍在持续的事件，最长间隔一小时。
        tries = min(6,state.get('tries',0)+1)
        state.update(tries=tries,retry=stamp+60*min(60,2**tries))
        print('alert: retry',type(error).__name__)
    else:
        state['sent'] = True
        print('alert: accepted by Gmail')


if __name__ == '__main__':
    reading = sample('/run/nori-login/status',time.time())
    if reading is None:
        print('alert: no fresh sample')
    else:
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        check(state,*reading)
        temp = STATE.with_suffix('.tmp')
        temp.write_text(json.dumps(state))
        temp.replace(STATE)
