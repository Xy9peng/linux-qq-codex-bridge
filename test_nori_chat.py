# 2026/12/23 17:11:00  Maintainers  公开配置示例，运行时身份与凭据由部署者提供。
"""使用模拟的自有号与外部号测试聊天分流，不连 QQ、不调用真实模型。"""
# 检查聊天的搜索模式、只读限制和多阶段回复。
# 检查小号群名片变更后的真实提及、连续聊天与授权隔离。
import json
from unittest import TestCase, main
from unittest.mock import MagicMock, Mock, PropertyMock, patch

import nori_access as acl
import nori_chat as chat
import nori_model as model


class ChatTest(TestCase):
    def test_wake(self):
        """验证自然唤醒和提及目标分离，手打提及或普通文字不能冒充唤醒。"""
        self.assertEqual(acl.utterance([('text','nOrI，几点了')],'小号'),(True,'','几点了',[]))
        self.assertEqual(acl.utterance([('text','时间'),('at','小号')],'小号'),(True,'小号','时间',[]))
        self.assertEqual(acl.utterance([('at','小号'),('text','授权管理员'),('at','目标')],'小号'),
                         (True,'小号','授权管理员\x00',['目标']))
        for text in ('你好','@小号 你好','x Nori 你好','Nori123'):
            self.assertFalse(acl.utterance([('text',text)],'小号')[0])

    def test_natural(self):
        """验证截图指令、口语、否定和多目标，无真实写入。"""
        for parts in [[('at','小号'),('text',' 授权管理员'),('at','成员'),('text',' ')],
                      [('text','Nori 麻烦把'),('at','成员'),('text','设为管理员吧')],
                      [('at','小号'),('text',' 请帮我给'),('at','成员'),('text','管理员权限')]]:
            self.assertEqual(acl.parse(parts,'小号')[:3],('管理员','成员',0))
        for text in ('不要授权管理员','如果要授权管理员','怎么授权管理员','授权管理员吗','授权管理员7天后再给'):
            with self.assertRaises(ValueError):
                acl.parse([('at','小号'),('text',text),('at','成员')],'小号')
        with self.assertRaises(ValueError):
            acl.parse([('at','其他人'),('text','授权管理员'),('at','成员')],'小号')

    def test_basic(self):
        """检查所有人均能使用的指令，外部成员即便有群内权限也不触发模型。"""
        self.assertIn('北京时间', chat.basic('现在几点了？',0,False))
        self.assertEqual(chat.basic('我的权限',1,True),'授权用户')
        self.assertEqual(chat.basic('计算 2+3',0,False),'结果为 5')
        self.assertIn('零',chat.basic('计算 1/0',0,False))
        self.assertIsNotNone(chat.basic('随便聊聊',2,False))
        self.assertIsNone(chat.basic('随便聊聊',0,True))

    def setUp(self):
        """准备本地模拟 UI、四张自有名片、空会话和内存授权库，测试结束关闭连接。"""
        self.ui, self.msg, self.listing = Mock(wraps=acl), MagicMock(), Mock()
        self.msg.parent.parent.parent.path = self.listing.path
        self.ui.chat_view.return_value = (Mock(),[],self.listing,None)
        self.binding = ('70001','70002','70003')
        self.own = dict(zip('ABCD',('70001','70003','70004','70005')))
        self.db = acl.open_db(':memory:')
        self.addCleanup(self.db.close)
        self.sessions = {}

    def simulate(self, uid, parts):
        """用给定 uid 和 parts 模拟一个气泡，只更新测试内存状态，发送和模型由调用者替换。"""
        self.ui.parts_of.return_value = parts
        self.ui.read_card.side_effect = ['70002',uid]
        chat.reply(self.ui,self.db,self.binding,self.own,self.listing,self.msg,parts,self.sessions)

    def test_renamed_mention(self):
        """模拟小号从 A 改名为 Nori，核验新名唤醒、免唤醒接话、转向他人和旧名冒用。"""
        rows = [MagicMock(),MagicMock()]
        rows[0][0].name,rows[1][0].name = 'Nori','A'
        self.ui.chat_view.return_value = (Mock(),rows,self.listing,None)
        with patch.object(chat,'ask',return_value='ok') as ask, patch.object(chat,'deliver') as send:
            self.ui.parts_of.return_value = [('at','Nori'),('text',' 时间')]
            self.ui.read_card.side_effect = ['70002','70001','70003']
            chat.reply(self.ui,self.db,self.binding,self.own,self.listing,self.msg,
                       self.ui.parts_of.return_value,self.sessions)
            self.assertIn('北京时间',send.call_args[0][-1])
            self.simulate('70003',[('text','刚才聊到哪了')])
            ask.assert_called_once_with(0,True,'刚才聊到哪了')
            self.ui.parts_of.return_value = [('at','A'),('text',' 时间')]
            self.ui.read_card.side_effect = ['70002','70004','70003','70002','70004']
            for _ in range(2):
                chat.reply(self.ui,self.db,self.binding,self.own,self.listing,self.msg,
                           self.ui.parts_of.return_value,self.sessions)
            self.assertFalse(self.sessions)
            self.simulate('70003',[('text','@Nori 时间')])
            self.assertEqual(send.call_count,2)
            self.assertEqual(self.own['A'],'70001')

    def test_mention_identity(self):
        """验证同名或名单变化拒绝识别，真实双提及只将另一成员交给授权核验。"""
        rows = [MagicMock(),MagicMock()]
        rows[0][0].name,rows[1][0].name = 'Nori','Ｎori'
        with self.assertRaises(ValueError):
            chat.bot_mention(self.ui,rows,'70001',['Nori'])
        self.ui.read_card.assert_not_called()
        rows[1][0].name = 'C'
        self.ui.read_card.side_effect = ['70004','70001']
        self.assertEqual(chat.bot_mention(self.ui,rows,'70001',['C','C','Nori']),'Nori')
        self.ui.read_card.side_effect = None
        self.ui.read_card.return_value = '70001'
        type(rows[0][0]).name = PropertyMock(side_effect=['Nori','Changed'])
        with self.assertRaises(ValueError):
            chat.bot_mention(self.ui,rows,'70001',['Nori'])
        parts = [('at','Nori'),('text','授权管理员'),('at','C')]
        self.ui.resolve.return_value = ('70002','70003','70004','管理员',0)
        self.ui.parts_of.return_value = parts
        chat.permission(self.ui,self.db,self.binding,self.own,self.msg,parts,'Nori','授权管理员\x00',['C'],None)
        self.assertEqual(self.ui.resolve.call_args[0][-1],('管理员','C',0,'Nori'))

    def test_route(self):
        """模拟账号白名单和权限分离，外部管理员不能接入模型。"""
        for uid in ('70005','70006'):
            acl.grant(self.db,self.binding,'70002','70003',uid,'管理员',0)
        with patch.object(chat,'ask',return_value='ok') as ask, patch.object(chat,'deliver') as send:
            for uid in ('70003','70004','70005','70006'):
                self.simulate(uid,[('text','Nori 问题')])
            self.assertEqual([c[0] for c in ask.call_args_list],[(0,True,'问题'),(1,False,'问题'),(2,True,'问题')])
            self.assertEqual(send.call_count,4)
            self.assertNotIn('70006',self.sessions)

    def test_follow(self):
        """只接原说话人的下一句，引用其他人或明确提及其他人后停止接话。"""
        with patch.object(chat,'ask',return_value='ok') as ask, patch.object(chat,'deliver') as send:
            for switch in [[('reply',''),('at','C'),('text','切换')],[('at','C'),('text','你好')]]:
                self.simulate('70003',[('text','Nori 你好')])
                self.simulate('70004',[('text','旁人说话')])
                self.simulate('70003',[('text','那然后呢')])
                self.simulate('70003',switch)
                self.simulate('70003',[('text','不会跟进')])
            self.assertEqual(send.call_count,4)
            self.assertEqual(ask.call_count,4)
            self.assertFalse(self.sessions)

    def test_clarify(self):
        """为真实提及模拟澄清、旁人插话、主号确认和超时，用内存库校验授权结果。"""
        self.ui.resolve.return_value = ('70002','70003','70004','管理员',0)
        with patch.object(chat,'ask',return_value='ok'), patch.object(chat,'deliver') as send:
            self.simulate('70003',[('text','Nori 给'),('at','C'),('text','开个权限')])
            self.assertIn('两分钟',send.call_args[0][-1])
            self.simulate('70004',[('text','管理员')])
            self.assertEqual(acl.role(self.db,self.binding,'70002','70004'),0)
            self.simulate('70003',[('text','管理员')])
            self.assertEqual(acl.role(self.db,self.binding,'70002','70004'),2)
            self.assertEqual(self.ui.resolve.call_args[0][-1],('管理员','C',0,''))
            self.sessions['70003'] = ('C',0)
            self.simulate('70003',[('text','撤销')])
            self.assertEqual(acl.role(self.db,self.binding,'70002','70004'),2)

    def test_short_memory(self):
        """用单 token 的英文片段填满 5K 问答预算，验证本轮提问和其他账号独立。"""
        state = {}
        request = dict(slot=1, full=False, question='甲'*3500)
        with patch.object(model,'generate',return_value=(' red'*2200,'thread')) as generate:
            model.respond(state,request)
            request['question'] = '新'*1500
            model.respond(state,request)
            body, thread, full = generate.call_args[0]
            self.assertEqual(json.loads(body), {'历史':[['问','甲'*2920],['答',' red'*2200]],'当前提问':'新'*1500})
            self.assertIsNone(thread)
            self.assertFalse(full)
            model.respond(state,dict(request,slot=0))
            self.assertEqual(json.loads(generate.call_args[0][0])['历史'],[])

    def test_boundary(self):
        """使用中英文、表情与特殊标记验证分词边界，不能多带历史或截出损坏字符。"""
        import tiktoken
        encoding = tiktoken.get_encoding('o200k_base')
        for text in ('😀🌏测试ABC'*2500,'<|endoftext|> 好的'*2000,' red'*5120):
            kept = model.recent([('问','最早一条'),('答',text)])
            self.assertEqual(len(kept),1)
            result = kept[0][1]
            self.assertTrue(text.endswith(result))
            self.assertNotIn('\ufffd',result)
            count = len(encoding.encode_ordinary(result))
            self.assertLessEqual(count,5120)
            self.assertGreaterEqual(count,5115)
        self.assertEqual(model.recent([('答',' red'*5120)]),[('答',' red'*5120)])

    # 验证慢清空不会误停接话，超时不重发。
    def test_editor_reset(self):
        """模拟延迟清空和超时，检查只读状态，不会触发任何键鼠命令。"""
        editor = Mock()
        self.ui.has.side_effect = [False,False,True,False]
        with patch.object(chat.time,'sleep'), patch.object(chat.subprocess,'run') as command, \
                patch.object(chat.time,'monotonic',side_effect=[0,1,3,6,10,11,19]):
            chat.wait_empty(self.ui,editor)
            self.assertEqual(editor.clear_cache.call_count,3)
            with self.assertRaises(ValueError):
                chat.wait_empty(self.ui,editor)
            command.assert_not_called()

    def test_web(self):
        """模拟检索前后多条 CLI 事件，验证只返回最终答复，检索不改变沙箱或身份限制。"""
        thread = 'a'*36
        events = [{'type':'thread.started','thread_id':thread}]
        for kind, text in [('agent_message','正在查'),('web_search',''),('agent_message','最终回答')]:
            events.append({'type':'item.completed','item':{'type':kind,'text':text}})
        data = '\n'.join(json.dumps(e) for e in events).encode()
        with patch.dict('sys.modules',fcntl=MagicMock()), patch('builtins.open',MagicMock()), \
                patch.object(model.subprocess,'run',return_value=Mock(stdout=data)) as cli:
            for full, session in ((True,None),(True,thread),(False,None)):
                self.assertEqual(model.generate('测试',session,full),('最终回答',thread))
                args, kw = cli.call_args
                self.assertIn('web_search="live"',args[0])
                self.assertIn('sandbox_mode="read-only"',args[0])
                self.assertEqual('--ephemeral' in args[0],not full)
                self.assertEqual('resume' in args[0],bool(session))
                for name in ('shell_tool','unified_exec','apps','plugins','hooks','memories','multi_agent'):
                    self.assertEqual(args[0][args[0].index(name)-1],'--disable')
                self.assertIn('本轮北京时间',kw['input'].decode())

    def test_resume(self):
        """模拟长会话、降权、清空与无效槽位，用内存状态验证不会跨账号续接。"""
        state = {}
        req = dict(slot=2,full=True,question='测试')
        with patch.object(model,'generate',return_value=('回答','thread')) as generate:
            model.respond(state,req)
            model.respond(state,req)
            self.assertEqual(generate.call_args[0][1:],('thread',True))
            model.respond(state,dict(req,full=False))
            self.assertIsNone(generate.call_args[0][1])
            self.assertEqual(json.loads(generate.call_args[0][0])['历史'],[])
            model.respond(state,dict(req,question='清空对话'))
            self.assertFalse(state)
            with self.assertRaises(ValueError):
                model.respond(state,dict(req,slot=3))


if __name__ == '__main__':
    main()
