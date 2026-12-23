# 2026/12/23 17:11:00  Maintainers  公开配置示例，运行时身份与凭据由部署者提供。
"""离线模拟 QQ 提示、去重、恢复、传输错误和原邮件队列，不实际发信。"""
import os
from pathlib import Path
import tempfile
from unittest import TestCase, main
from unittest.mock import Mock, patch
import nori_login as probe
import nori_alert as alerts


class Node(list):
    def __init__(self, css, name='', children=()):
        """按 css、name 和 children 建立界面替身，不连接真实 QQ。"""
        super().__init__(children)
        self.childCount = len(self)
        self.getRoleName = Mock(return_value='section' if children else 'static')
        self.name = name
        self.getAttributes = Mock(return_value=['class:'+css])
        self.getState = Mock()


class LoginTest(TestCase):
    def test_dialog(self):
        """确认只有系统提示会触发，普通聊天文字及资料卡无影响。"""
        root = Node('RootView',children=[Node('sidebar container-sidebar'),
                    Node('message-panel',children=[Node('','安全验证，扫码登录')]),
                    Node('buddy-profile',children=[Node('','安全验证')])])
        with patch.object(probe.ui,'at',Mock(),create=True):
            self.assertEqual(probe.inspect_frame(root,False),probe.ONLINE)
            for message,code in [('请重新登录',10),('需要安全验证',11),('欢迎',12)]:
                popup = Node('q-dialog',children=[Node('',message)])
                self.assertEqual(probe.inspect_frame(popup,False),code)
        with patch.object(probe.ui,'mapped_windows',return_value=[(10,10,320,460)]):
            self.assertEqual(probe.probe(),probe.LOGIN)

    def test_alert(self):
        """模拟瞬时掉线、两种异常连续出现、重复采样、恢复和第二次掉线，仅校验邮件参数。"""
        state = {}
        with patch.object(alerts,'send_mail') as mail, patch('builtins.print'):
            for t,code in enumerate([10,0,11,12,0,10],1):
                alerts.check(state,code,t*60)
            mail.assert_not_called()
            alerts.check(state,10,360)
            mail.assert_not_called()
            for t,code in enumerate([11,10,0,10,11,12,10,10],7):
                alerts.check(state,code,t*60)
            self.assertEqual(mail.call_count,1)
            self.assertIn('安全验证',mail.call_args[0][0])
            for t,code in enumerate([0,0,10,10],15):
                alerts.check(state,code,t*60)
            self.assertEqual(mail.call_count,2)
            self.assertIn('扫码',mail.call_args[0][0])

    def test_retry(self):
        """模拟 SMTP 临时失败和延迟重试，检查恢复前不会重复投递。"""
        state = {}
        with patch.object(alerts,'send_mail',side_effect=[OSError(),None]) as mail, patch('builtins.print'):
            for t in (60,120,180):
                alerts.check(state,10,t)
            self.assertEqual(mail.call_count,1)
            for t in (240,300,360):
                alerts.check(state,10,t)
            self.assertEqual(mail.call_count,2)
            self.assertTrue(state['sent'])

    def test_sample(self):
        """用临时文件检查登录状态只接受新鲜、有效的状态码。"""
        if not hasattr(os,'O_NOFOLLOW'):
            self.skipTest('Linux file flags')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'status'
            path.write_text('10')
            stamp = path.stat().st_mtime
            self.assertEqual(alerts.sample(path,stamp+1),(10,int(stamp)))
            self.assertIsNone(alerts.sample(path,stamp+46))
            path.write_text('99')
            self.assertIsNone(alerts.sample(path,path.stat().st_mtime+1))


if __name__ == '__main__':
    main()
