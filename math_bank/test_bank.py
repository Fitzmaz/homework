import unittest
from pathlib import Path
import tempfile
from bank import BANK, catalog, build
import json
from practice import exercises, SUPPORTED, variant


class Tests(unittest.TestCase):
    def test_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            bank=Path(tmp)/'math_bank'
            bank.mkdir()
            (bank.parent/'archive').symlink_to(BANK.parent/'archive')
            for name in ('types.txt','sources.json'):
                (bank/name).write_bytes((BANK/name).read_bytes())
            rows=lambda: [r for r in catalog(bank)[2] if r['code']=='T9']
            initial=rows()[0]
            self.assertEqual(initial['status'],'pending')
            build(bank)
            page=bank.parent/'docs'/'index.html'
            html=page.read_text()
            self.assertNotIn('抄错被减数',html)
            for value in ('127.0.0.1','fetch(', '/*BANK_DATA*/null',str(BANK),'archive/', '审核', 'localStorage', 'candidates'):
                self.assertNotIn(value,html)
            def approve_snapshot():
                card=catalog(bank)[4]['T9']
                (bank/'reviews.json').write_text(json.dumps({'T9':{'approved':card}}))
                build(bank)
            approve_snapshot()
            self.assertIn('抄错被减数',page.read_text())
            self.assertNotIn('抄错减数',page.read_text())
            path=bank/'types.txt'
            path.write_text(path.read_text().replace('抄错被减数','新版本抄错被减数'))
            build(bank)
            self.assertNotIn('新版本',page.read_text())
            self.assertNotIn('新版本',(bank/'题型库.md').read_text())
            self.assertEqual([r['status'] for r in rows()],['approved','pending'])
            approve_snapshot()
            self.assertIn('新版本',(bank/'题型库.md').read_text())
            self.assertEqual([r['status'] for r in rows()],['approved'])

    def test_questions(self):
        for code in SUPPORTED:
            self.assertEqual(len({variant(code,i)[0] for i in range(6)}),6,code)
            self.assertEqual(len(exercises(code,5)),5)

    def test_publish(self):
        import subprocess
        from publish import push
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'docs').mkdir()
            (root/'docs/private.pdf').write_text('private')
            repo=root/'test.git'
            subprocess.run(['git','init','--bare','-q',str(repo)],check=True)
            for version in ('first','second','second'):
                (root/'docs/index.html').write_text(version)
                push(root,str(repo))
                def read(*args):
                    return subprocess.check_output(['git','--git-dir',str(repo),*args],text=True)
                self.assertEqual(read('ls-tree','--name-only','-r','main').splitlines(),['docs/.nojekyll','docs/index.html'])
                self.assertEqual(read('show','main:docs/index.html'),version)

    def test_manual(self):
        from recognize import recognize
        from review import decide
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            bank=Path(tmp)/'math_bank'
            bank.mkdir()
            (bank/'types.txt').write_text('')
            (bank/'sources.json').write_text('{}')
            folder=bank.parent/'archive/2026-12-22/files'
            folder.mkdir(parents=True)
            (folder/'数学反馈.pdf').write_bytes(b'test')
            item=dict(code='Q1',title='测试题',method='方法',risk='提醒',example='问题',answer='答案',page=1)
            with patch('recognize.analyze',return_value=({'status':'ready','items':[item]},1)):
                recognize(bank,catalog(bank)[1][0][0])
            def change(action):
                decide(bank,dict(catalog(bank)[2][0],action=action))
                build(bank)
                return (bank.parent/'docs/index.html').read_text()
            self.assertNotIn('测试题',change('rejected'))
            self.assertNotIn('测试题',change('undo'))
            self.assertIn('测试题',change('approved'))
            self.assertNotIn('测试题',change('undo'))

    def test_textbook_assignment(self):
        import textbooks as t
        from review import decide
        books=t.books(subject='数学',publisher='人教版')
        self.assertEqual({(b['grade'],b['term']) for b in books},
                         {(g,v) for g in range(1,7) for v in ('上册','下册')})
        for b in books:
            units=[s['number'] for s in b['sections'] if s['number']]
            self.assertEqual(units,list(range(1,len(units)+1)))
        section=t.unit('rjb/shuxue/xs1s_2024',4)
        self.assertEqual(section['title'],'11～20的认识')
        with tempfile.TemporaryDirectory() as tmp:
            bank=Path(tmp)/'math_bank'
            bank.mkdir()
            (bank.parent/'archive').symlink_to(BANK.parent/'archive')
            for name in ('types.txt','sources.json'):
                (bank/name).write_bytes((BANK/name).read_bytes())
            def row():
                return next(r for r in catalog(bank)[2] if r['code']=='Q1')
            with self.assertRaises(ValueError):
                decide(bank,dict(row(),action='approved',section='bad'))
            decide(bank,dict(row(),action='approved',section=section['id']))
            self.assertEqual(row()['section'],section['id'])
            self.assertEqual(row()['status'],'approved')
            build(bank)
            self.assertIn(t.label(section['id']),(bank.parent/'docs/index.html').read_text())
            decide(bank,dict(row(),action='classify',section=None))
            self.assertIsNone(row()['section'])
