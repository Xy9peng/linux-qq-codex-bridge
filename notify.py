# 2026/12/23 17:11:00  Maintainers  公开配置示例，运行时身份与凭据由部署者提供。
"""登录提醒仅使用服务环境中提供的凭据。"""
from email.message import EmailMessage
import os
import smtplib
import ssl


def send_mail(subject, body):
    """用独立服务的 Gmail 凭据将 subject 和 body 发送到已配置的本人邮箱。失败抛出异常。"""
    address = os.environ['GMAIL']
    msg = EmailMessage()
    msg['From'] = msg['To'] = address
    msg['Subject'] = subject
    msg.set_content(body)
    with smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=20, context=ssl.create_default_context()) as client:
        client.login(address, os.environ['APP_PASSWORD'])
        client.send_message(msg)
