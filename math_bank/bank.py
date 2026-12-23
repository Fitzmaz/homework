"""扫描归档，按文件内容匹配已核对的题型，生成复习手册。"""
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote
from practice import SUPPORTED, variant

BANK = Path(__file__).resolve().parent
sys.path.insert(0, str(BANK.parent))
import textbooks

GROUPS = dict(N='数的认识', C='计算', A='解决问题', Q='排队与间隔', G='空间与图形', T='推理与规律')


def scan(root):
    files = {}
    for p in sorted(root.glob('archive/????-??-??/files/*')):
        if p.suffix.lower() == '.pdf' and '数学反馈' in p.name:
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            files.setdefault(digest, p)
    return files


def catalog(bank):
    files = scan(bank.parent)
    cards = {}
    for line in (bank/'types.txt').read_text(encoding='utf8').splitlines():
        if not line or line.startswith('#'):
            continue
        code, title, method, risk, task, answer = line.split('|')
        if code in cards or code[0] not in GROUPS or not all([title, method, risk, task, answer]):
            raise ValueError(line)
        cards[code] = [title, method, risk, task, answer]
    records = json.loads((bank/'sources.json').read_text(encoding='utf8'))
    candidates = {}
    missing = []
    for digest, path in files.items():
        if digest not in records:
            missing.append((digest, path))
            continue
        record = records[digest]
        if not record.get('pages') and not record.get('skip'):
            raise ValueError(path)
        for page, codes in record.get('pages', {}).items():
            if int(page) < 1 or not codes.split():
                raise ValueError(path)
            for code in codes.split():
                card = candidates.setdefault(code, dict(fields=cards[code], refs=[]))
                card['refs'].append([digest, page])
    review = bank/'reviews.json'
    state = json.loads(review.read_text()) if review.exists() else {}
    rows = []
    def add(code, card, status):
        refs = [[files[h].parts[-3], h, page] for h,page in card['refs'] if h in files]
        section = state.get(code, {}).get("section")
        version = hashlib.sha256(json.dumps([card, section], sort_keys=True).encode()).hexdigest()
        rows.append(dict(code=code, group=GROUPS[code[0]], status=status, refs=refs,
                         fields=card['fields'], section=section, version=version))
    for code in sorted(set(candidates) | set(state)):
        saved = state.get(code, {})
        if 'approved' in saved:
            add(code, saved['approved'], 'approved')
        if code in candidates:
            card = candidates[code]
            if card != saved.get('approved'):
                add(code, card, 'rejected' if card == saved.get('rejected') else 'pending')
    return files, missing, rows, state, candidates


def export_site(bank, state):
    data = []
    for code, record in sorted(state.items()):
        if 'approved' not in record:
            continue
        section = record.get('section')
        book = textbooks.SECTIONS[section][0]['id'] if section else None
        data.append(dict(book=book,section=section,location=textbooks.label(section),code=code, group=GROUPS[code[0]], fields=record['approved']['fields'],
                         practice=[variant(code,i) for i in range(6)] if code in SUPPORTED else []))
    template = Path(__file__).with_name('index.html').read_text(encoding='utf8')
    payload = json.dumps(data, ensure_ascii=False, separators=(',',':')).replace('<', r'\u003c')
    page = template.replace('/*BANK_DATA*/null', payload)
    dest = bank.parent/'docs'/'index.html'
    dest.parent.mkdir(exist_ok=True)
    if not dest.exists() or dest.read_text(encoding='utf8') != page:
        tmp = dest.with_suffix(f'.{os.getpid()}.tmp')
        tmp.write_text(page, encoding='utf8')
        tmp.replace(dest)


def build(bank):
    files, missing, rows, state, candidates = catalog(bank)
    export_site(bank, state)
    for digest, path in missing:
        print('待核对', digest, path)
    cards = {r['code']: r['fields'] for r in rows if r['status']=='approved'}
    pending = sum(r['status']=='pending' for r in rows)
    refs = {k:{} for k in cards}
    days = {}
    for row in rows:
        if row['status'] != 'approved':
            continue
        code = row['code']
        for date, digest, page in row['refs']:
            url = '../' + quote(files[digest].relative_to(bank.parent).as_posix())
            ref = f'[{date} p.{page}]({url}#page={page})'
            refs[code].setdefault(date, []).append(ref)
            days.setdefault(date, set()).add(f'[{cards[code][0]}](#card-{code.lower()})')
    daily = [f"- {date}　" + '、'.join(sorted(days[date])) for date in sorted(days)]
    active = list(cards)
    out = ['# 正式数学题型库', '', f'{len(active)} 类已通过 · {pending} 类待审核 · {len(missing)} 份 PDF 待识别', '',
           '[打开正式题库，查看或出题](../docs/index.html)　[更新说明](README.md)', '',
           '仅展示人工审核通过的版本。天数按归档日期去重，练习为自编。', '']
    out += ['## 最近收录', ''] + daily[-3:][::-1] + ['','## 题型索引','','题型 | 天数 | 最近收录','---|---:|---']
    for k in sorted(active, key=lambda k: -len(refs[k])):
        out.append(f'[{cards[k][0]}](#card-{k.lower()}) | {len(refs[k])} | {max(refs[k], default="—")}')
    for group, label in GROUPS.items():
        out += ['', '## '+label]
        for k in active:
            if k[0] != group:
                continue
            title, method, risk, task, answer = cards[k]
            sources = ' · '.join(link for day in sorted(refs[k], reverse=True) for link in refs[k][day])
            location = textbooks.label(state[k].get('section'))
            out += ['', f'<a id="card-{k.lower()}"></a>', '', '### '+title, '', location, '',
                    method+'。**提醒**　'+risk+'。', '', '**试一试**　'+task, '',
                    '<details><summary>看答案</summary>', '', answer, '', '</details>', '', sources]
    out += ['', '<a id="days"></a>', '', '## 每日记录', ''] + daily[::-1]
    dest = bank/'题型库.md'
    content = '\n'.join(out)+'\n'
    if not dest.exists() or dest.read_text(encoding='utf8') != content:
        tmp = dest.with_suffix(f'.{os.getpid()}.tmp')
        tmp.write_text(content, encoding='utf8')
        tmp.replace(dest)
    print(out[2])
    return len(missing)


if __name__ == '__main__':
    sys.exit(2 if build(BANK) else 0)
