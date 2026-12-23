"""教材目录。直接读本地快照，不依赖题库、网络或归档。"""
import json
from pathlib import Path

BOOKS=json.loads(Path(__file__).with_name('catalog.json').read_text(encoding='utf8'))
BY_ID={b['id']:b for b in BOOKS}
SECTIONS={s['id']:(b,s) for b in BOOKS for s in b['sections']}


def books(subject=None, grade=None, term=None, publisher=None):
    filters=dict(subject=subject,grade=grade,term=term,publisher=publisher)
    return [b for b in BOOKS if all(v is None or b[k]==v for k,v in filters.items())]


def unit(book_id, number):
    return SECTIONS[f'{book_id}/u{number}'][1]


def label(section_id):
    if not section_id:
        return '未归类'
    book,section=SECTIONS[section_id]
    return book['name']+' · '+section_name(section)


def section_name(section):
    n=section['number']
    return ('第'+'一二三四五六七八九十'[n-1]+'单元 ' if n else '专题 ')+section['title']


def options(subject):
    return [dict(id=b['id'],name=b['name']+('（'+b['edition']+'）' if b['edition'] else ''),
                 sections=[dict(id=s['id'],name=section_name(s)) for s in b['sections']])
            for b in books(subject=subject)]
