# 2026/12/23 17:11:00  Maintainers  公开配置示例，运行时身份与凭据由部署者提供。
"""小号绑定群的身份校验和授权。只处理新消息，重新启动时跳过旧消息。"""
# 限定控件遍历范围，复用界面位置，每次重新核验资料卡。
import os
import json
import re
import sqlite3
import subprocess
import sys
import time
import traceback
import unicodedata
from collections import deque
from pathlib import Path

RUNTIME = Path('/run/nori-qq')
LEVEL = {'授权': 1, '管理员': 2, '提权': 2, '撤销': 0, '授权测试': 1}


def require(ok):
    """检查 ok，身份或界面不确定时中止当前操作，不向日志写入用户数据。"""
    if not ok:
        raise ValueError('unverified')


def unique(values):
    """从 values 选取唯一候选，缺失或冲突时拒绝，无写入。"""
    rows = list(values)
    require(len(rows) == 1)
    return rows[0]


def normalized(name):
    """将 name 规范化用于发现近似重名，绝不以此结果代替号码。"""
    return ''.join(c for c in unicodedata.normalize('NFKC', name).casefold()
                   if not c.isspace() and not unicodedata.category(c).startswith('C'))


def member_index(names, target):
    """在完整可见 names 中查找唯一且精确的 target，拒绝改写、重名和全体提及。"""
    require(target and normalized(target) not in ('', '全体成员', '所有人', 'all'))
    i = unique(i for i, name in enumerate(names) if normalized(name) == normalized(target))
    require(names[i] == target)
    return i


def utterance(parts, bot_name):
    """拆分 parts 中真实的 bot_name 提及、Nori 前缀和其他目标，返回唤醒状态、机器人名、正文和目标列表。"""
    addressed, words, targets = '', [], []
    for kind, value in parts:
        require(kind in ('text','at') and '\x00' not in value)
        if kind == 'text':
            words.append(value)
        elif value.strip() == bot_name and bot_name:
            addressed = bot_name
        else:
            targets.append(value.strip())
            words.append('\x00')
    text = ''.join(words).strip()
    prefix = re.match(r'^nori(?![a-z0-9_])[\s，,。:：！!、]*', text, re.I)
    if prefix:
        text = text[prefix.end():]
    return bool(prefix or addressed), addressed, text, targets


def parse(parts, bot_name=None):
    """解析明确的权限请求 parts，按 bot_name 分离唤醒对象，返回动作、真实目标、天数及机器人提及。"""
    if bot_name is None:
        bot_name = parts[0][1].strip() if parts and parts[0][0] == 'at' else ''
    awake, addressed, text, targets = utterance(parts, bot_name)
    require(awake and len(targets) == 1 and targets[0])
    # 只对完整的肯定指令写库。问句、否定、条件句、手打昵称和多目标留给对话澄清。
    text = re.sub(r'\s+', '', text).strip('，,。！!')
    text = re.sub(r'^(?:麻烦你?|请你?)?(?:帮我|给我)?', '', text)
    text = re.sub(r'(?:一下|吧|谢谢你?)$', '', text).rstrip('，,')
    period = re.search(r'[,，]?([1-9][0-9]{0,2})天$', text)
    days = int(period[1]) if period else 0
    if period:
        text = text[:period.start()]
    require(days <= 365)
    verbs = (
        ('授权测试', r'授权测试\0'),
        ('撤销', r'(?:撤销|取消|收回|解除|移除)(?:授权|管理员|权限)?\0|(?:撤销|取消|收回|解除|移除)(?:给)?\0(?:的)?(?:授权|管理员权限|权限|管理员)'),
        ('管理员', r'(?:授权|授予|添加|设置|设为|指定|设成)?管理员(?:权限)?(?:给)?\0|(?:把|将|给|让)?\0(?:设为|设置为|设成|变成|当|成为|授权为?|授予|提升为|升为|开通|加个|加上)?管理员(?:权限)?'),
        ('提权', r'提权\0|给\0提权'),
        ('授权', r'(?:普通)?授权(?:给)?\0|(?:给|为)?\0(?:普通)?授权|给\0开通普通权限'),
    )
    action = unique(name for name, pattern in verbs if re.fullmatch(pattern, text))
    require(action != '撤销' or not days)
    return action, targets[0], days, addressed


def grant(db, binding, room, sender, target, action, days):
    """按 binding 的小号、群、主人校验 room 和 sender，写 target 的 action 和 days，返回状态。"""
    bot, group, owner = binding
    require(all(re.fullmatch(r'[1-9]\d{4,11}', i) for i in (bot, group, owner, sender, target)))
    require(owner == sender and group == room and target not in (sender, bot) and bot != owner)
    require(action in LEVEL and 0 <= days <= 365 and (action != '撤销' or not days))
    if action == '授权测试':
        return 'verified'
    # 使用实际 QQ 号和群号，完全独立于旧 AppID 的 OpenID。只写当前群的权限。
    with db:
        db.execute('DELETE FROM grants WHERE app=? AND room=? AND uid=?', (bot, room, target))
        if LEVEL[action]:
            expiry = int(time.time()*1000) + days*86400000 if days else 0
            db.execute('INSERT INTO grants VALUES(?,?,?,?,?)', (bot, room, target, LEVEL[action], expiry))
    return 'applied'


def role(db, binding, room, uid):
    """按 binding 在 db 中读取 room 的 uid 当前有效权限，0 普通、1 授权、2 管理、3 主人。"""
    bot, group, owner = binding
    if room != group or uid == bot:
        return 0
    if uid == owner:
        return 3
    row = db.execute('SELECT level FROM grants WHERE app=? AND room=? AND uid=? '
                     'AND (until_ms=0 OR until_ms>?)', (bot, room, uid, int(time.time()*1000))).fetchone()
    return row[0] if row else 0


def open_db(path):
    """打开 path 指定的私有 SQLite 库，初始化小号权限表并返回连接。"""
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE IF NOT EXISTS grants(app TEXT,room TEXT,uid TEXT,level INTEGER '
               'CHECK(level IN (1,2)),until_ms INTEGER,PRIMARY KEY(app,room,uid))')
    return db


def has(node, name):
    """检查 node 的无障碍控件类型是否含 name，正文不能设置此标志。"""
    return any(name in v[6:].split() for v in node.getAttributes() if v.startswith('class:'))


def rect(node):
    """返回 node 的屏幕矩形，不操作窗口。"""
    return tuple(node.queryComponent().getExtents(at.DESKTOP_COORDS))


def visible(root, limit=1800):
    """在 root 下访问最多 limit 个控件，仅返回显示项，树过大时拒绝。"""
    queue = deque([root])
    while queue:
        a = queue.popleft()
        limit -= 1
        require(limit >= 0 and a.childCount <= 180)
        if a.getState().contains(at.STATE_SHOWING):
            yield a
        queue.extend(list(a))


def mapped_windows():
    """返回小号专用屏幕上的已映射窗口矩形，包含登录页，不读窗口标题。"""
    # 弹窗刚关闭时 X11 可能返回失效窗口。只重试枚举，不重复点击或发送。
    for attempt in range(3):
        try:
            raw = subprocess.check_output(['xdotool', 'search', '--onlyvisible', '--name', '.*',
                                           'getwindowgeometry', '%@'], timeout=2).decode()
            break
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            time.sleep(.05)
    found = [tuple(map(int, r)) for r in re.findall(
        r'Position: (-?\d+),(-?\d+).*?Geometry: (\d+)x(\d+)', raw, re.S)]
    require(found and found[0] == (0, 0, 1024, 768))
    return found[1:]


def windows():
    """只允许主聊天窗口已就绪时进行交互，返回主窗口和弹窗矩形。"""
    found = mapped_windows()
    require(found and found[0][2:] == (1080, 640))
    return found


def frame(bounds):
    """只返回与可见窗口 bounds 严格匹配的框架，跳过 QQ 缓存的旧资料卡。"""
    return unique(f for app in at.Registry.getDesktop(0) for f in app
                  if f.getRoleName() == 'frame' and rect(f) == bounds)


def card_number(header, group):
    """重新读取当前资料卡的 header 号码，group 区分两种字段布局，不缓存用户身份。"""
    require(has(header, 'buddy-profile__header-uid') and header.getState().contains(at.STATE_SHOWING))
    require(header.childCount == 2 and all(n.getRoleName() == 'static' for n in header))
    require(has(header.parent, 'buddy-profile__header-sub-wrap') == group)
    if not group:
        require(re.fullmatch(r'QQ(?:号|号码)?\s*[:：]?', header[0].name.strip(), re.I))
    value = header[0 if group else 1].name.strip()
    require(re.fullmatch(r'[1-9]\d{4,11}', value))
    return value


def read_card(node, kind):
    """点开已校验 node 对应的 kind 资料卡，连续核验两次返回号码，最后收起弹窗。"""
    classes = {'sender': 'avatar-span', 'member': 'group-user',
               'bot': 'user-avatar', 'group': 'chat-header__contact-name'}
    require(has(node, classes[kind]) and node.getState().contains(at.STATE_SHOWING))
    x, y, w, h = rect(node)
    px, py = x + (17 if kind == 'member' else w//2), y + h//2
    require(w > 4 and h > 4 and 0 <= px < 1024 and 0 <= py < 768)
    if kind == 'sender':
        require((w,h) == (32,32) and 278 <= px < 350 and 158 <= py < 490)
    if kind == 'member':
        require(860 <= px < 950 and h == 32 and 177 < py < 704)
    require(len(windows()) == 1 and rect(node) == (x,y,w,h))
    subprocess.run(['xdotool','mousemove',str(px),str(py),'click','1'], timeout=2, check=True)
    last = card = header = None
    try:
        # 窗口映射可能晚于点击一两秒。给两次读数留出时间，始终只点一次。
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            time.sleep(.08)
            opened = windows()
            if len(opened) != 2 or opened[1][2] != 322:
                last = card = header = None
                continue
            try:
                # 同一次点击只定位一次卡片，读两遍可见号码。窗口移动或布局更新后重新定位。
                if card is None or rect(card) != opened[1]:
                    last = None
                    card = frame(opened[1])
                    header = card
                    suffix = (2,0) if kind == 'group' else (3,)
                    for index in (0,0,0,0,0,0,1,1,0,0,0) + suffix:
                        if index >= header.childCount:
                            break
                        header = header[index]
                    if not has(header, 'buddy-profile__header-uid'):
                        header = unique(n for n in visible(card,250) if has(n,'buddy-profile__header-uid'))
                current = (opened[1], card_number(header, kind == 'group'))
            except (ValueError, AttributeError, IndexError, NotImplementedError):
                last = card = header = None
                continue
            if current == last and opened == windows():
                return current[1]
            last = current
        raise ValueError('card unavailable')
    finally:
        # 仅对本次打开的 QQ 资料卡按 Esc，绝不操作其他窗口或消息按钮。
        opened = windows()
        if len(opened) == 2 and opened[1][2] == 322:
            subprocess.run(['xdotool','key','Escape'], timeout=2, check=True)
            for _ in range(40):
                time.sleep(.04)
                if len(windows()) == 1:
                    break
        require(len(windows()) == 1)


# 这里只存当前界面的控件引用，不缓存任何 QQ 号码、权限、消息或输入内容。
_layout = {}


def chat_view(compose=False):
    """定位并核对群控件。compose 为真时另返回输入框和发送按钮。失效引用不跨窗口沿用。"""
    bounds = unique(windows())
    if not _layout or rect(_layout['main']) != bounds:
        _layout.clear()
        main = frame(bounds)
        queue = deque([main])
        controls = {}
        # 同一个控件的类型只查一次，跳过聊天记录、会话侧栏及成员卡内部。
        needed = {'chat-header__contact-name','ml-list','user-avatar','group-member-list',
                  'ExEditor-qq-msg-editor','send-msg'}
        skip = {'ml-list','two-col-layout__aside','sidebar','group-user','user-avatar',
                'ExEditor-qq-msg-editor','chat-header__contact-name','q-toast'}
        for _ in range(600):
            if not queue:
                break
            n = queue.popleft()
            classes = {c for v in n.getAttributes() if v.startswith('class:') for c in v[6:].split()}
            for key in needed & classes:
                if n.getState().contains(at.STATE_SHOWING):
                    require(key not in controls)
                    controls[key] = n
            if not classes & skip and n.childCount <= 180:
                queue.extend(list(n))
        require(needed <= controls.keys())
        controls['main'] = main
        _layout.update(controls)
    header,listing,own = (_layout[k] for k in ('chat-header__contact-name','ml-list','user-avatar'))
    require(header.childCount == 2 and has(header,'chat-header__contact-name'))
    require(has(listing,'ml-list') and listing.getState().contains(at.STATE_SHOWING))
    require(has(own.parent,'user-profile-card__avatar'))
    if compose:
        editor,send = _layout['ExEditor-qq-msg-editor'],_layout['send-msg']
        require(has(editor,'ExEditor-qq-msg-editor') and has(editor,'ProseMirror'))
        require(has(send,'send-msg') and send.name.strip() == '发送')
        require(all(n.getState().contains(at.STATE_SHOWING) for n in (header,editor,send)))
        return header, listing, editor, send
    count = re.fullmatch(r'[(（](\d+)[)）]', header[1].name.strip())
    require(count)
    roster = _layout['group-member-list']
    rows = unique(n for n in roster if has(n,'native-viewport-list__rows'))
    members = [n for n in rows if has(n,'group-user') and n.getState().contains(at.STATE_SHOWING)]
    require(len(members) == int(count[1]) and all(a[0].getRoleName() == 'static' for a in members))
    return header, members, listing, own


def parts_of(message):
    """提取 message 本人新写的文字和真实提及。引用只标识回复状态，不读取被引用的内容。"""
    require(has(message, 'message-container') and message.childCount in (3,4) and has(message[0], 'avatar-span'))
    require(has(message[1], 'user-name') and has(message[2], 'message-content__wrapper'))
    require(message[2].childCount == 1 and has(message[2][0], 'container--others'))
    require(message[2][0].childCount == 1)
    inner = message[2][0][0]
    parts = []
    if has(inner, 'reply-message__inner'):
        require(has(message[2][0], 'reply-message__container') and has(inner[0],'reply-element'))
        parts.append(('reply',''))
    else:
        require(has(inner, 'mix-message__inner'))
    for a in list(inner)[len(parts):]:
        if a.getRoleName() == 'static':
            parts.append(('text', a.name))
        else:
            require(has(a, 'text-element--at') and a.childCount == 1 and a[0].getRoleName() == 'static')
            require(a[0].name.startswith('@'))
            parts.append(('at', a[0].name[1:]))
    return parts


def resolve(message, binding, expected, verified, decision=None):
    """核对 binding、verified 与 message 的 expected 原文。decision 只用于已核对目标的本轮澄清，返回授权参数。"""
    bot, group, owner = binding
    header, members, listing, own = chat_view()
    require(message.parent.parent.parent.path == listing.path and parts_of(message) == expected)
    names = [a[0].name.strip() for a in members]
    action, name, days, addressed = decision or parse(expected, unique(n for n, uid in verified.items() if uid == bot))
    target = member_index(names, name)
    room = read_card(header, 'group')
    require(room == group)
    # 先查原始发送者的头像，任何其他身份都不能触发权限更新。
    require(parts_of(message) == expected)
    sender = read_card(message[0], 'sender')
    require(sender == owner)
    if addressed:
        require(read_card(members[member_index(names, addressed)], 'member') == bot)
    uid = read_card(members[target], 'member')
    require(uid not in (sender, bot) and verified.get(name) == uid)
    # 界面异步更新时不得把上一张卡、换群或名单重排后的身份写入权限库。
    current, rows, live, _ = chat_view()
    require(live.path == listing.path and message.parent.parent.parent.path == live.path)
    require(names == [a[0].name.strip() for a in rows] and rows[target].path == members[target].path)
    require(parts_of(message) == expected and read_card(current, 'group') == room)
    return room, sender, uid, action, days


def appended(before, current, seen):
    """比较前后两次可见列表 before、current，更新 seen，仅返回连续追加且从未处理的控件路径。"""
    # 启动、滚动历史、断开重连、虚拟列表整页替换时均不执行旧授权。
    added = []
    if before and current and before[-1] in current and len(set(current)) == len(current):
        cut = current.index(before[-1]) + 1
        shared = min(cut, len(before))
        if current[cut-shared:cut] == before[-shared:]:
            added = [key for key in current[cut:] if key not in seen]
    seen.update(current)
    return added


def load_members(path):
    """读取 path 中的本地绑定，返回服务身份和预先确认的自有账号，拒绝占位值与重复号码。"""
    config = json.loads(Path(path).read_text(encoding='utf-8'))
    binding = config['bot'],config['group'],config['owner']
    verified = config['personal']
    require(isinstance(verified,dict) and 2 <= len(verified) <= 4)
    require(all(isinstance(k,str) and normalized(k) for k in verified))
    require(len({normalized(k) for k in verified}) == len(verified))
    require(all(isinstance(v,str) and re.fullmatch(r'[1-9][0-9]{4,11}',v)
                for v in (*binding,*verified.values())))
    require(len(set(binding)) == 3 and len(set(verified.values())) == len(verified))
    require({binding[0],binding[2]} <= set(verified.values()) and binding[1] not in verified.values())
    return binding,verified


def session():
    """读取本地身份文件，实际核对登录账号和群，返回绑定、名单及消息列表。无写入。"""
    binding, verified = load_members('/etc/nori-qq/members.json')
    header, _, listing, own = chat_view()
    require(read_card(header,'group') == binding[1] and read_card(own,'bot') == binding[0])
    return binding,verified,listing


def watch(db, binding, verified, listing):
    """轮询已认证 listing，仅处理新命令；按 binding 和 verified 核验身份，正式授权写 db，直到会话结束。"""
    import nori_chat

    row_types = {}

    def snapshot():
        """取可见列表的消息行，复用仍在列表中的行类型，排除加载提示和占位行，不缓存正文。"""
        require(has(listing, 'ml-list') and listing.getState().contains(at.STATE_SHOWING))
        nodes = {a.path: a for a in listing if a.path}
        for key in row_types.keys() - nodes.keys():
            del row_types[key]
        for key, node in nodes.items():
            if key not in row_types:
                row_types[key] = has(node,'ml-item')
        return {key: node for key, node in nodes.items() if row_types[key]}

    previous = list(snapshot())
    require(previous)
    seen = set(previous)
    sessions = {}
    print('access: ready, history skipped', flush=True)
    while True:
        time.sleep(.65)
        rows = snapshot()
        incoming = appended(previous, list(rows), seen)
        previous = list(rows)
        for path in incoming:
            # 不解析已有历史。仅接受真实群消息气泡内的单行结构化指令。
            try:
                require(has(rows[path],'ml-item'))
                message = unique(n for n in visible(rows[path], 80) if has(n, 'message-container'))
                require(has(message.parent, 'message') and message.parent.parent.path == path)
                parts = parts_of(message)
            except (ValueError, AttributeError, IndexError):
                continue
            try:
                nori_chat.reply(sys.modules[__name__], db, binding, verified, listing, message, parts, sessions)
            except Exception as error:
                # 身份失效时停止免唤醒接话，绝不重试可能已经发送或执行的命令。
                sessions.clear()
                _layout.clear()
                print('access: chat skipped', type(error).__name__,
                      [f.lineno for f in traceback.extract_tb(error.__traceback__)], flush=True)


def setup():
    """连接独立 X11 和 AT-SPI 会话，不修改系统无障碍设置。"""
    global at
    os.umask(0o077)
    os.environ.update(DISPLAY=':97', XDG_RUNTIME_DIR=str(RUNTIME),
                      XAUTHORITY=str(RUNTIME / 'Xauthority'),
                      DBUS_SESSION_BUS_ADDRESS=(RUNTIME / 'bus-address').read_text().strip())
    import pyatspi as at


if __name__ == '__main__':
    try:
        setup()
        require(sys.argv[1:] in (['check'],['watch']))
        binding, verified, listing = session()
        print('verified: group and bot matched',flush=True)
        if sys.argv[1:] == ['watch']:
            watch(open_db('/var/lib/nori-access/roles.db'), binding, verified, listing)
    except Exception as error:
        # 只记录错误类型及代码位置。不打印异常参数、文本、资料卡内容或标识。
        print('blocked:', type(error).__name__, [f.lineno for f in traceback.extract_tb(error.__traceback__)])
        sys.exit(1)
