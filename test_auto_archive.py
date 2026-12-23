import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import auto_archive as app
import install_archive as install


class ArchiveTest(unittest.TestCase):
    def test_times(self):
        self.assertEqual(list(install.SCHEDULE['today']), list(range(15*60+30,17*60+31,10)))
        self.assertEqual(install.SCHEDULE['yesterday'], [540])

    def test_partial(self):
        def fake(cfg, teacher, date, work, prev, target, counter):
            if teacher['subject'] == '语文' and prev['messages']:
                raise RuntimeError('模拟网络故障')
            return dict(prev, messages=[{'messageId': 'id'}], texts=[version])

        with tempfile.TemporaryDirectory() as folder, patch.object(app, 'refresh', fake), \
                patch.object(app.subprocess, 'run') as run:
            date = '2026-12-21'
            cfg = app.collect.load_config()
            cfg['archive_dir'] = folder + '/archive'
            version = '旧内容'
            self.assertFalse(app.sync(cfg, date)[1])
            version = '新内容'
            changed, errors = app.sync(cfg, date)
            self.assertEqual(errors, ['语文'])
            self.assertEqual([s['subject'] for s in changed], ['数学'])
            txt = (Path(cfg['archive_dir'])/date/'homework.txt').read_text()
            self.assertIn('【语文】\n旧内容', txt)
            self.assertIn('【数学】\n新内容', txt)
            run.assert_not_called()

    def test_notifications(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(app, 'STATE', Path(folder)), \
                patch.object(app, 'sync', return_value=([], ['数学'])) as sync, \
                patch.object(app, 'notify') as notify:
            app.main('yesterday')
            app.main('yesterday')
            self.assertEqual(notify.call_count, 1)
            self.assertEqual(sync.call_args.args[1], str(datetime.date.today()-datetime.timedelta(days=1)))
            sync.return_value = ([], [])
            app.main('yesterday')
            self.assertEqual(notify.call_count, 1)


if __name__ == '__main__':
    unittest.main()
