"""LaunchAgent 入口。只读钉钉，不调用 AI，不修改剪贴板。"""
import datetime as dt
import fcntl
import json
from pathlib import Path
import re
import filecmp
import subprocess
import sys
import tempfile

import collect

ROOT = Path(collect.BASE_DIR)
STATE = Path.home() / 'Library' / 'Logs' / 'Homework'


def signature(messages):
    return [(m['messageId'], m.get('text') or '') for m in messages]


def refresh(cfg, teacher, date, work, previous, target, counter):
    rc, output = collect.run_dws(collect.message_query(cfg['group'], teacher, date), work)
    if rc:
        raise RuntimeError(f'dws 查询失败，退出码 {rc}')
    data = json.loads(output)
    if not data.get('complete') or data.get('hasMore') or data.get('partial') or data.get('failures'):
        raise RuntimeError('消息不完整')
    messages = data['messages']
    before = signature(previous['messages'])
    current = signature(messages)
    if before == current and all((target / a['path']).is_file() for a in previous['attachments']):
        return None
    if not messages:
        # 空结果不抹掉已归档的内容。
        return None
    result = collect.collect_teacher(cfg['group'], teacher, date, str(work), False, strict=True)
    if not result or signature(result['messages']) != current:
        raise RuntimeError('下载期间消息发生变化')
    return collect.process_teacher(result, str(work), counter)


def reuse_files(row, previous, target, work):
    """按消息时间、名称和内容保留旧路径，包括同名图片。"""
    available = previous['attachments'].copy()
    paths = {}
    for item in row['attachments']:
        src = work/item['path']
        for old in available:
            dest = target/old['path']
            if (old['time'] == item['time'] and old['name'] == item['name']
                    and dest.is_file() and filecmp.cmp(src, dest, shallow=False)):
                paths[item['path']] = old['path']
                item['path'] = old['path']
                available.remove(old)
                break
    row['images'] = [paths.get(path, path) for path in row['images']]
    for src, dest in paths.items():
        row['texts'] = [t.replace(src, dest) for t in row['texts']]
    return set(paths.values())


def sync(cfg, date):
    archive = ROOT / cfg['archive_dir']
    archive.mkdir(parents=True, exist_ok=True)
    target = archive / date
    meta = target / 'meta.json'
    old = json.loads(meta.read_text())['teachers'] if meta.exists() else []
    sections = {s['subject']: s for s in old}
    changed, errors = [], []
    with tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
        stage = Path(tmp) / 'day'
        stage.mkdir()
        numbers = [int(p.name.split('_')[0]) for p in (target/'files').glob('*_*')
                   if p.name.split('_')[0].isdigit()]
        counter = [max(numbers, default=0)]
        for teacher in cfg['teachers']:
            key = teacher['subject']
            prev = sections.setdefault(key, dict(subject=key, teacher=teacher['name'],
                                                 texts=[], images=[], attachments=[], messages=[]))
            try:
                with tempfile.TemporaryDirectory(dir=tmp) as folder:
                    work = Path(folder)
                    new = refresh(cfg, teacher, date, work, prev, target, counter)
                    if new is None:
                        continue
                    reused = reuse_files(new, prev, target, work)
                    for item in new['attachments']:
                        if item['path'] in reused:
                            continue
                        src = work / item['path']
                        if not src.stat().st_size:
                            raise RuntimeError('空附件')
                        dest = stage / item['path']
                        dest.parent.mkdir(exist_ok=True)
                        src.rename(dest)
                    sections[key] = new
                    changed.append(new)
            except Exception as exc:
                print(date, key, type(exc).__name__, str(exc)[:120], flush=True)
                errors.append(key)
        if changed:
            rows = list(sections.values())
            collect.write_feedback_md(stage, date, rows)
            collect.write_homework_txt(stage, date, rows, clipboard=False)
            collect.write_meta_json(stage, date, rows)
            target.mkdir(exist_ok=True)
            (target/'files').mkdir(exist_ok=True)
            for row in changed:
                for item in row['attachments']:
                    path = item['path']
                    if (stage/path).exists():
                        (stage/path).rename(target/path)
            for name in ('feedback.md', 'homework.txt', 'meta.json'):
                (stage/name).replace(target/name)
            # 仅清理旧元数据中已被替换的附件，保留用户额外放入的文件。
            keep = {a['path'] for s in rows for a in s['attachments']}
            for s in old:
                for item in s['attachments']:
                    path = target/item['path']
                    if item['path'] not in keep and path.parent == target/'files':
                        path.unlink(missing_ok=True)
        index = archive/'index.html'
        if changed or not index.exists() or (meta.exists() and meta.stat().st_mtime > index.stat().st_mtime):
            collect.build_html_index(str(archive))
    return changed, errors


def notify(title, body):
    script = '''on run args
        display notification (item 2 of args) with title (item 1 of args)
    end run'''
    subprocess.run(['/usr/bin/osascript', '-e', script, title, body], check=True, timeout=10)


def summary(row):
    text = ' '.join(row['texts'])
    text = re.split(r'回家任务|回家作业', text)[-1].strip('：: ')
    text = ' '.join(text.replace('*', '').split())
    return row['subject'] + '　' + (text[:44] + ('…' if len(text)>44 else '') or f"{len(row['attachments'])} 个附件")


def main(mode):
    if mode not in ('today', 'yesterday'):
        raise ValueError(mode)
    now = dt.datetime.now()
    if mode == 'today' and not (930 <= now.hour * 60 + now.minute <= 1050):
        return 0
    date = (now.date() - dt.timedelta(days=int(mode == 'yesterday'))).isoformat()
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE/'sync.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            changed, errors = sync(collect.load_config(), date)
        except Exception as exc:
            print(type(exc).__name__, str(exc)[:120])
            changed, errors = [], ['归档']
        print(now.isoformat(), date, '更新', [s['subject'] for s in changed], '失败', errors, flush=True)
        marker = STATE / (mode + '.error')
        fault = date + ' ' + '、'.join(errors)
        if changed:
            notify(date + (' 作业补查有更新' if mode == 'yesterday' else ' 作业更新'),
                   '\n'.join(map(summary, changed)))
        if not errors:
            marker.unlink(missing_ok=True)
        elif not marker.exists() or marker.read_text() != fault:
            notify('作业归档未完成', fault + '，请检查网络或钉钉登录状态。')
            marker.write_text(fault)
        return int(bool(errors))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
