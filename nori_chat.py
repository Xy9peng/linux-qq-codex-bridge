# 2026/12/23 17:11:00  Maintainers  公开配置示例，运行时身份与凭据由部署者提供。
"""绑定群的聊天入口。处理文字唤醒与基础指令，不访问 Codex 的文件或任务。"""
# 复用已定位的输入控件，按实际输入状态等待，记录各阶段耗时。
# 用真实提及和当前群名片核对小号，避免改名后仍按初始名称过滤。
import datetime
import json
import re
import select
import socket
import subprocess
import sys
import time


def permission(ui, db, binding, verified, message, parts, addressed, text, targets, pending):
    """仅为核验后的主人处理权限文本与上轮 pending，返回反馈和下一轮待确认目标。只通过 ui 核验后写 db。"""
    # 短暂记住上一轮真实 @ 的唯一对象。换话题、取消、超时或另一条提及均不得沿用。
    choice = re.sub(r'[\s，,。！!]', '', text)
    if pending and not targets and time.monotonic() < pending[1]:
        if choice in ('取消','算了','不用了','不改','别改了','不要'):
            return '好，已取消，没有变更权限。', None
        if choice in ('好的','好','确认','是','是的','对'):
            return '还需要选一个级别。你想给刚才那位成员普通授权，还是设为管理员？', pending
        roles = {'普通授权':'授权','普通':'授权','授权':'授权','授权用户':'授权','管理员':'管理员',
                 '设为管理员':'管理员','管理员权限':'管理员','授权管理员':'管理员','撤销':'撤销','撤销权限':'撤销'}
        if choice in roles:
            decision = roles[choice], pending[0], 0, addressed
        else:
            decision = None
    else:
        decision = None
    if not decision:
        try:
            # 只传本轮经资料卡证明的小号提及。授权提交前 resolve 还会核验主人和目标。
            decision = ui.parse(parts, addressed)
        except ValueError:
            if not re.search(r'授权|提权|管理[员原]|撤销|权限|给.*开通|升为|当管理|设为',text):
                return None, None
            if re.search(r'不要|不用|别给|不想|暂不|不许|不能|先别|如果|假如|能否|怎么|如何|为什么|什么是',text):
                return '没有改动权限。你是想了解授权规则，还是要我帮你调整某位成员的权限？', None
            if len(targets) != 1:
                return '你想调整哪一位成员的权限？请用 QQ 真实 @ 一个人，并告诉我要普通授权、设为管理员还是撤销。', None
            if re.search(r'\d|天|小时|周|月|期限',text):
                return '你希望授权多少天？请把角色、真实 @ 的成员和 1 到 365 天的期限一起告诉我。没有改动权限。', None
            # 先核对目标资料卡再发问。模糊说法和模型输出都没有权限写入能力。
            ui.resolve(message,binding,parts,verified,('授权测试',targets[0],0,addressed))
            return '你想给刚才 @ 的成员普通授权、设为管理员，还是撤销权限？两分钟内直接回复其中一种就行。', (targets[0],time.monotonic()+120)
    operation = ui.resolve(message,binding,parts,verified,decision)
    ui.require(ui.parts_of(message) == parts)
    result = ui.grant(db,binding,*operation)
    print('access:',result,flush=True)
    if result == 'verified':
        return '已识别目标，这是测试，未变更权限。', None
    return '已处理本群的权限变更。对方可以用「Nori 我的权限」核对。', None


def basic(text, level, personal):
    """按 text、level、personal 生成无外部调用的基础回复。仅本人配置的自有账号的自由提问返回 None。"""
    if text in ('帮助','指令'):
        return '可用指令有「时间」「计算 2+3」「我的权限」。以 Nori 开头或 @ 我即可。'
    if text == '我的权限':
        return ['普通用户','授权用户','管理员','主人'][level]
    if not text or text.lower() in ('ping','在吗','在吗？','状态'):
        return 'Nori 在线。'
    if re.fullmatch(r'(时间|现在几点了?|几点了?)[?？。]?',text):
        zone = datetime.timezone(datetime.timedelta(hours=8))
        return '北京时间 '+datetime.datetime.now(zone).strftime('%Y-%m-%d %H:%M')
    m = re.fullmatch(r'计算\s*(-?\d{1,7})\s*([+*×/÷-])\s*(-?\d{1,7})',text)
    if m:
        a, b = int(m[1]), int(m[3])
        if m[2] in '/÷' and not b:
            return '除数不能为零。'
        return '结果为 '+str({'+':a+b,'-':a-b,'*':a*b,'×':a*b}.get(m[2], a/(b or 1)))
    if not personal:
        return '你好，我是 Nori。发送「Nori 帮助」可查看基础指令。'


def ask(slot, full, text):
    """将本人账号对应的 slot、full 和 text 交给专用 Unix 服务，返回文本，服务不可用时不重试。"""
    try:
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(95)
            conn.connect('/run/nori-model/chat.sock')
            data = {'slot':slot,'full':full,'question':text}
            conn.sendall(json.dumps(data, ensure_ascii=False).encode()+b'\n')
            return json.loads(conn.makefile('rb').readline(65536))
    except (OSError,ValueError):
        return '模型连接暂时不可用，请稍后再试。'


def draft_text(ui, editor):
    """仅在验证自己的回填内容时提取 editor 的可见纯文本。拒绝提及、附件和多段格式。"""
    # 粘贴会替换段落。强制向 QQ 获取当前子节点，避开 AT-SPI 旧的空输入框快照。
    editor.clear_cache()
    ui.require(editor.childCount == 1 and editor[0].getRoleName() == 'paragraph')
    ui.require(all(a.getRoleName() == 'static' for a in editor[0]))
    return ''.join(a.name for a in editor[0])


def clipboard():
    """独立接收标准输入中的一行回复并服务小号剪贴板，管道关闭或超时即清空，无返回值。"""
    import gi
    gi.require_version('Gtk','3.0')
    from gi.repository import Gtk, Gdk
    text = sys.stdin.buffer.readline(4096).decode().rstrip('\n')
    clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clip.set_text(text, -1)
    Gdk.flush()
    try:
        # 标准输出只报告就绪。即使界面线程阻塞，也持续响应 QQ 的剪贴板请求。
        print('ready',flush=True)
        deadline = time.monotonic()+15
        while time.monotonic() < deadline and not select.select([sys.stdin],[],[],.01)[0]:
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
    finally:
        clip.set_text('', -1)
        Gdk.flush()


# 客户端发出消息后异步清空输入框，允许延迟确认，不重复发送。
def wait_empty(ui, editor):
    """通过 ui 等待本次 editor 清空，成功直接返回，超时抛错且不重试点击。"""
    deadline = time.monotonic()+8
    while time.monotonic() < deadline:
        time.sleep(.1)
        editor.clear_cache()
        if ui.has(editor,'is-empty'):
            return
    raise ValueError('editor reset timeout')


def deliver(ui, binding, listing, answer, dry=False):
    """通过 ui 核对 binding 和 listing，再向当前群发送 answer。dry 仅做无发送的输入测试并清除该草稿。"""
    # 控制在 QQ 的单条可见消息范围内。不截断本地会话记忆。
    text = ' '.join(answer.split())
    ui.require(text)
    if len(text) > 440:
        text = text[:419]+'…（可继续追问）'
    header, current, editor, send = ui.chat_view(compose=True)
    ui.require(current.path == listing.path and ui.read_card(header,'group') == binding[1])
    ui.require(ui.has(editor,'is-empty') and listing.path == current.path)
    x,y,w,h = ui.rect(editor)
    ui.require(278 <= x < 700 and y >= 400 and y+h < 704 and w >= 200)
    subprocess.run(['xdotool','mousemove',str(x+w//2),str(y+12),'click','1'],check=True,timeout=2)
    for _ in range(10):
        time.sleep(.03)
        if editor.getState().contains(ui.at.STATE_FOCUSED):
            break
    ui.require(editor.getState().contains(ui.at.STATE_FOCUSED) and ui.has(editor,'is-empty'))
    ui.require(len(ui.windows())==1)
    # 此处剪贴板属于小号专用虚拟显示器。只写本次答复，粘贴完成立即清空。
    with subprocess.Popen([sys.executable,'-B',__file__,'--clipboard'],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE) as helper:
        helper.stdin.write(text.encode()+b'\n')
        helper.stdin.flush()
        ui.require(select.select([helper.stdout],[],[],4)[0] and helper.stdout.readline() == b'ready\n')
        ui.require(editor.getState().contains(ui.at.STATE_FOCUSED) and len(ui.windows())==1)
        subprocess.run(['xdotool','key','ctrl+v'],check=True,timeout=2)
        deadline = time.monotonic()+6
        while time.monotonic() < deadline:
            time.sleep(.1)
            if not ui.has(editor,'is-empty'):
                # QQ 可能先清掉空白标志，再异步更新段落。只等内容就绪，不再次粘贴。
                try:
                    if draft_text(ui,editor)==text:
                        break
                except (ValueError,IndexError,AttributeError):
                    continue
    ui.require(draft_text(ui,editor) == text)
    ui.require(editor.getState().contains(ui.at.STATE_FOCUSED) and len(ui.windows())==1)
    # 草稿测试同样验证按钮状态和位置，只跳过最后一次点击。
    ui.require(ui.chat_view(compose=True)[1].path == listing.path and draft_text(ui,editor) == text)
    ui.require(send.getState().contains(ui.at.STATE_ENABLED) and len(ui.windows())==1)
    sx,sy,sw,sh = ui.rect(send)
    ui.require(x < sx < x+w and y+h <= sy < 700 and sw > 5 and sh > 5)
    if dry:
        subprocess.run(['xdotool','key','ctrl+a','BackSpace'],check=True,timeout=2)
    else:
        subprocess.run(['xdotool','mousemove',str(sx+sw//2),str(sy+sh//2),'click','1'],check=True,timeout=2)
    wait_empty(ui,editor)


def bot_mention(ui, members, bot, mentions):
    """向 ui 查询 members 中真实 mentions 的名片，返回与绑定 bot 号码相符的当前名称。只读，不改绑定。"""
    names = [row[0].name.strip() for row in members]
    # 一条消息内同一目标只查一次，避免 QQ 连续打开同一名片时第二次不弹窗。
    for name in dict.fromkeys(mentions):
        # 只有当前名单内唯一的精确名称可用于定位，手写 @、旧名和近似重名都不能证明身份。
        if name not in names:
            continue
        index = ui.member_index(names,name)
        number = ui.read_card(members[index],'member')
        ui.require(names == [row[0].name.strip() for row in members])
        if number == bot:
            return name
    return ''


def reply(ui, db, binding, verified, listing, message, parts, sessions):
    """在指定 listing 核实 message、parts、binding 和 verified，按发送者维护 sessions，回复或执行 db 授权。"""
    bot, room, owner = binding
    quoted = parts[:1] == [('reply','')]
    spoken = parts[1:] if quoted else parts
    wake, mention, text, targets = ui.utterance(spoken,'')
    if not wake and not targets and not sessions:
        return
    start = time.monotonic()
    header, members, active, _ = ui.chat_view()
    ui.require(active.path == listing.path and ui.read_card(header,'group') == room)
    if targets:
        # QQ 的群名片可能随时修改。只查本条消息的真实 @，不按初次绑定时的昵称提前丢弃。
        ui.require(ui.parts_of(message)==parts and message.parent.parent.parent.path==listing.path)
        bot_name = bot_mention(ui,members,bot,targets)
        print('access: mention', 'verified' if bot_name else 'other or unknown',flush=True)
        wake, mention, text, targets = ui.utterance(spoken,bot_name)
        if not wake and not sessions:
            return
    ui.require(ui.parts_of(message)==parts and message.parent.parent.parent.path==listing.path)
    sender = ui.read_card(message[0], 'sender')
    ui.require(sender != bot and ui.parts_of(message)==parts)
    # 没有明确唤醒时只接当前发言人自己的下文。引用、提及其他人时中止，不能触发对话或授权。
    if not wake and sender not in sessions:
        return
    pending = sessions.pop(sender,None)
    if not wake and (quoted or targets or text.lstrip().startswith('@')):
        print('access: conversation paused',flush=True)
        return
    text = text.replace('\x00','这位成员').strip()
    if not targets and text in ('结束对话','停止接话','先不聊了','退出对话'):
        deliver(ui,binding,listing,'好，下次喊 Nori 或 @ 我再聊。')
        return
    own = sorted(set(verified.values())-{bot})
    ui.require(1 <= len(own) <= 3)
    level = ui.role(db,binding,room,sender)
    answer, follow = None,None
    if not targets and re.fullmatch(r'(?:请问|看看|查一下|帮我看下)?我(?:现在|目前)?(?:的权限(?:是什么|是啥)?|是什么权限|有什么权限|是管理员吗|的身份)[?？。！!]*',text):
        answer = basic('我的权限',level,sender in own)
    if answer is None and sender == owner and not quoted:
        try:
            answer, follow = permission(ui,db,binding,verified,message,parts,mention,text,targets,pending)
        except (ValueError,AttributeError,IndexError):
            answer = '我没能核对唯一的目标账号，没有改动权限。能再用成员选择器 @ 一位成员吗？'
            print('access: rejected',flush=True)
    if answer is None and re.search(r'授权|提权|管理员|撤销权限',text):
        answer = '只有主人能在本群直接发起授权。请用新消息真实 @ 目标成员，不要引用旧指令。'
    if answer is None:
        answer = basic(text,level,sender in own)
    ready = time.monotonic()
    if answer is None:
        answer = ask(own.index(sender),level>0,text)
    answered = time.monotonic()
    deliver(ui,binding,listing,answer)
    # 仅本人账号可在本次会话内免唤醒续聊，其他群员仅响应显式唤醒的基础指令。
    if sender in own:
        sessions[sender] = follow
    print('access: reply submitted verify={:.2f}s model={:.2f}s send={:.2f}s'.format(
        ready-start,answered-ready,time.monotonic()-answered),flush=True)


if __name__ == '__main__' and sys.argv[1:] == ['--clipboard']:
    clipboard()
