# 2026/12/23 17:11:00  Maintainers  公开配置示例，运行时身份与凭据由部署者提供。
"""本机合成数据，只使用内存数据库，不连接 QQ 或模型。"""
from unittest import TestCase, main
from unittest.mock import patch
import nori_access as acl
import json
from pathlib import Path
from tempfile import TemporaryDirectory

BINDING = ('70001', '70002', '70003')
MEMBER = '70004'


class AccessTest(TestCase):
    # 2026/12/23 17:11:00  Maintainers  验证手工绑定与占位值拒绝逻辑。
    def test_config(self):
        """在临时目录测试仅主人和小号的最小名单，配置错误时不能启用。"""
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'members.json'
            config = dict(bot='70001',group='70002',owner='70003',personal={'B':'70001','A':'70003'})
            path.write_text(json.dumps(config))
            self.assertEqual(acl.load_members(path)[0],BINDING)
            for change in [dict(owner='OWNER_QQ'),dict(owner='70005'),dict(group='70001'),
                           dict(personal={'B':'70001','b':'70003'})]:
                path.write_text(json.dumps(dict(config,**change)))
                with self.assertRaises(ValueError):
                    acl.load_members(path)

    def test_parse(self):
        """检验合法指令与可选天数，无外部输入及写入。"""
        self.assertEqual(acl.parse([('text','nOrI，管理员'),('at','A'),('text',' 7天')]),('管理员','A',7,''))
        self.assertEqual(acl.parse([('at','小号'),('text','提权'),('at','B')]),('提权','B',0,'小号'))
        for raw in [[('text','Nori 提权 @A')],[('text','Nori 提权'),('at','A'),('at','B')],
                    [('text','Nori 授权'),('at','A'),('text','366天')],[('text','Nori 授权'),('text','@A')],
                    [('text','转发 Nori 授权'),('at','A')],[('text','Nori 授权'),('at','A'),('text','@B')]]:
            with self.assertRaises(ValueError):
                acl.parse(raw)

    def test_collision(self):
        """核对同名、近似名、全体成员和未知目标均被拒绝。"""
        self.assertEqual(acl.member_index(['A','B'],'B'),1)
        for names, target in [(['A','A'],'A'),(['A','Ａ'],'A'),(['A','a'],'A'),
                              (['A','A\u200b'],'A'),(['全体成员'],'全体成员'),(['A'],'B')]:
            with self.assertRaises(ValueError):
                acl.member_index(names,target)

    def test_scope(self):
        """模拟群隔离、测试、到期、提权与撤销，只在内存库写入模拟账号。"""
        db = acl.open_db(':memory:')
        bot, room, owner = BINDING
        self.assertEqual(acl.role(db,BINDING,room,owner),3)
        self.assertEqual(acl.grant(db,BINDING,room,owner,MEMBER,'授权测试',0),'verified')
        self.assertEqual(acl.role(db,BINDING,room,MEMBER),0)
        acl.grant(db,BINDING,room,owner,MEMBER,'授权',1)
        self.assertEqual(acl.role(db,BINDING,room,MEMBER),1)
        self.assertEqual(acl.role(db,BINDING,'70099',MEMBER),0)
        with patch('nori_access.time.time',return_value=9999999999):
            self.assertEqual(acl.role(db,BINDING,room,MEMBER),0)
        acl.grant(db,BINDING,room,owner,MEMBER,'提权',0)
        self.assertEqual(acl.role(db,BINDING,room,MEMBER),2)
        for target, actor, group in [('70005',MEMBER,room),(owner,owner,room),(bot,owner,room),(MEMBER,owner,'70099')]:
            with self.assertRaises(ValueError):
                acl.grant(db,BINDING,group,actor,target,'管理员',0)
        acl.grant(db,BINDING,room,owner,MEMBER,'撤销',0)
        self.assertEqual(acl.role(db,BINDING,room,MEMBER),0)
        db.close()

    def test_startup_and_replay(self):
        """用模拟路径验证首次历史、滚动和重放不会重复触发授权。"""
        seen = set()
        self.assertEqual(acl.appended([],['a','b'],seen),[])
        self.assertEqual(acl.appended(['a','b'],['b','c','d'],seen),['c','d'])
        self.assertEqual(acl.appended(['c','d'],['a','b'],seen),[])
        self.assertEqual(acl.appended(['a','b'],['b','c','d'],seen),[])
        self.assertEqual(acl.appended(['a','b'],['x','y'],seen),[])


if __name__ == '__main__':
    main()
