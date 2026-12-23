# 用 Linux QQ 客户端连接 Codex

许可证为 [MIT + NO CLAUDE（MITNC-1.0）](LICENSE)。符合条款的独立用户可以修改、分发和商用。再分发时须保留版权及许可声明，并遵守第 2 条对 Anthropic 等主体的限制。

这是一个个人实验项目。使用腾讯 Linux QQ 客户端，在独立的虚拟显示器上通过 AT-SPI 读取可见控件，用键鼠操作完成核验和回复。示例只监听一个已绑定群，适合在自己的测试群里研究自然语言交互。

**这是非官方界面自动化。** 客户端升级、窗口布局、风控验证和登录状态都可能影响可用性。使用专门的小号，先取得群成员同意，遵守平台要求。需要稳定的公开群服务时，优先参考 [官方 QQBot 接入版](https://github.com/Xy9peng/qqbot-codex-bridge)。

## 工作方式

```text
独立 Xvfb 显示器 → Linux QQ → 监听新消息
                                 ├─ 核对群号、发送人、真实 @ 的资料卡
                                 ├─ 本地处理时间、计算、授权
                                 └─ 已配置的自有账号 → 本机套接字 → Codex
登录检查定时器 → 连续两次发现扫码或安全验证 → 可选 Gmail 提醒
```

- 示例唤醒名为 `Nori`，大小写不限。真实 @ 按当前群名片定位并核对账号，手打 @ 不算真实提及。已接话的自有账号可以继续对话，引用别人、@ 其他人或发送「结束对话」后停止跟进。
- 主人和获授权的自有账号按各自的模型会话续接。普通自有账号只保留最近 5120 个 token 的历史问答，按 o200k_base 计算。其他人只能使用基础指令。授权不会自动扩大个人模型的使用名单。
- 群回复对所有人可见。模型可以按需搜索公开网页，搜索词会发送到外部服务。没有接入通用命令执行、定时任务或个人邮箱读取功能。

## 1. 环境与模拟测试

建议使用专用 Linux 主机、systemd、Python 3.11 或 3.12、中文字体和独立的 QQ 账号。以下按 Debian 系发行版举例，在仓库目录下运行。若软件包名称不同，请按发行版调整。

```bash
git clone https://github.com/Xy9peng/linux-qq-codex-bridge.git
cd linux-qq-codex-bridge
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
PYTHON=.venv/bin/python bash check.sh
```

首次测试可能下载分词表。模拟测试不登录 QQ，不会发送群消息、调用模型或发信。客户端适配情况还要在自己的测试群中验证。

## 2. 准备独立运行环境

先阅读 [安装脚本](install.sh)、[虚拟屏幕启动脚本](screen.sh) 和 [安全说明](SECURITY.md)。以下部署命令由 root 执行。

```bash
apt-get install -y python3-venv python3-gi python3-pyatspi gir1.2-gtk-3.0 \
    at-spi2-core dbus-x11 libglib2.0-bin xvfb xauth xdotool openssl fonts-noto-cjk
install -d -m755 /opt/nori-qq
# 先核实这两个示例路径，再建立软链接
ln -s /opt/QQ /opt/nori-qq/QQ
ln -s "$(command -v codex)" /opt/nori-qq/codex
bash install.sh
runuser -u norimodel -- /opt/nori-qq/codex login
runuser -u norimodel -- /opt/nori-qq/codex login status
```

从 [腾讯 QQ](https://im.qq.com/linuxqq/index.shtml) 安装客户端，从 [Codex CLI](https://developers.openai.com/codex/cli/) 安装完整程序及配套组件。安装前检查 `/opt/nori-qq/QQ/qq` 和 `/opt/nori-qq/codex` 可执行，路径不在个人主目录。无浏览器的服务器请运行 `codex login --help` 选择支持的登录方式。安装脚本创建 `noriqq`、`norimodel` 和 `nori-link`，默认不启动群监听。

## 3. 登录并打开群

1. 启动客户端 `systemctl start nori-qq`。Windows 用户可在可信电脑上运行 `pwsh -STA -File ./nori-view.ps1 -SshHost qq-server`，将示例名换成已校验指纹的 SSH 别名。查看器需要有权以 noriqq 身份运行屏幕探测脚本的远端登录。窗口只显示画面，不转发本机键盘和剪贴板。请本人扫码，不要分享二维码。
2. 在独立显示器上选中测试群，保持右侧群成员列表完整、输入框为空、消息列表已有一条无敏感信息的普通文字。不要在公共桌面使用这个账号。
3. 如需在无桌面的服务器上选择群，可先通过查看器确认画面。下方命令只在独立虚拟屏幕里单击你指定的位置。按原始 1024×768 画面的像素坐标输入，切勿照搬其他人的坐标。每次单击前确认界面仍然匹配，不要点击聊天发送、授权或支付按钮。

```bash
read -rp '群列表目标的 X Y 坐标：' x y
if [[ $x =~ ^[0-9]{1,4}$ && $y =~ ^[0-9]{1,3}$ ]] && ((10#$x < 1024 && 10#$y < 768)); then
    runuser -u noriqq -- env DISPLAY=:97 XAUTHORITY=/run/nori-qq/Xauthority \
        xdotool mousemove "$x" "$y" click 1
fi
```

## 4. 手动绑定，先检查再启用

```bash
# 仅首次创建，已有配置时请直接审阅原文件
test -e /etc/nori-qq/members.json || install -o root -g nori-link -m640 members.example.json /etc/nori-qq/members.json
sudoedit /etc/nori-qq/members.json
systemctl start nori-check
journalctl -u nori-check -n 12 --no-pager
```

按 [members.example.json](members.example.json) 填写。所有号码均使用**字符串**，只在服务器上的实际配置文件里填写，仓库内保留占位符。

| 字段 | 如何填写 |
| --- | --- |
| bot | 登录 Linux QQ 的小号 |
| owner | 你本人用于发指令的主号 |
| group | 唯一允许处理的测试群群号 |
| personal | 自有账号的「群名片 → QQ 号」映射。必须包括 bot 和 owner，最多再添加两个自己的账号 |

检查会打开并收起资料卡，核对小号和群号，不粘贴、不发送、不写入授权。看到 `verified: group and bot matched` 后再启用监听。它不会替你验证所有个人账号的归属，请逐个核准。不要在监听运行时同时执行检查。

```bash
systemctl enable nori-qq
systemctl enable --now nori-access
systemctl status nori-qq nori-access nori-model
journalctl -u nori-access -u nori-model -n 30 --no-pager
```

出现 `ready, history skipped` 表示进入监听，旧消息不会重放。先发「Nori 时间」，再用群成员选择器 @ 小号并发「时间」，最后不带唤醒词发「计算 2+3」。若小号未自动恢复登录，先停监听，完成登录并重新核对群窗口后再启动。监听的开机启动会拉起客户端和模型服务。

## 5. 权限与提醒

- 只有主人可以授权。先使用「Nori 授权测试 @自有账号」进行无写入核验。真实修改使用「Nori 授权 @自有账号 7天」「Nori 管理员 @自有账号」或「Nori 撤销 @自有账号」。目标须有唯一真实提及并与本机配置匹配。目标改名后请更新映射并重启监听。
- 需要登录邮件提醒时，在 `/etc/nori-qq/mail.env` 中按 [mail.env.example](mail.env.example) 填写 Gmail 地址和应用专用密码，文件设为 root 所有、权限 0600。仅在确认发信环境和接收地址后执行 `systemctl enable --now nori-alert.timer`。连续两次检测到重新登录或验证才发信，不发送二维码。无法读屏或网络异常本身不会触发提醒。

## 排查与停止

| 现象 | 先检查 |
| --- | --- |
| 检查失败、`blocked` | 账号和群是否匹配、群是否在前台、成员是否完整、桌面尺寸和 QQ 版本是否适配 |
| 能喊名字但 @ 不响应 | 使用真实提及，查看 `mention verified`，检查重名与成员资料卡能否开启 |
| 基础指令正常，问答失败 | 核对自有账号、模型登录、CLI 组件、分词缓存和 `nori-model` 日志 |
| 回复中断 | 排除输入框残留草稿、弹窗遮挡、引用旧消息和多个进程同时操作窗口 |

界面代码按 1024×768 虚拟屏幕、1080×640 QQ 主窗口及特定控件结构编写，串行处理，密集消息可能漏掉。遇到差异请先调整 [界面适配](nori_access.py)，保持身份核验，勿直接删除判断。只支持可核验的文字和真实提及。模型服务重启后会清空内存会话索引。

停止自动回复用 `systemctl stop nori-access`。完整停用可执行 `systemctl disable --now nori-access nori-alert.timer nori-qq` 并检查 `nori-model` 状态。停用不会清理本机 QQ 数据。
