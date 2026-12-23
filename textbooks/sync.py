"""手动更新指定版本的人教版数学目录，支持用缓存网页离线重建。"""
import html
import json
import re
import sys
from pathlib import Path
from urllib.request import urlopen

IDS = 'xs1s_2024 xs1x_2025 xs2s_2025 xs2x_2026 xs3s_2025 xs3x_2026 xs4s_2026 xs4x_new xs5s_2026 xs5x_new xs6s_2026 xs6x_new'.split()
BASE = 'http://www.dzkbw.com/books/rjb/shuxue/'
NUM = '一二三四五六七八九十'


def parse(slug, raw):
    source = BASE + slug + '/'
    text = raw.decode('gb18030')
    grade = int(slug[2])
    term = '上册' if slug[3]=='s' else '下册'
    name = NUM[grade-1]+'年级数学'+term
    if '<h1>'+name not in text:
        raise ValueError(source)
    edition = re.search(r'<h1>.*?\((\d{4}[春秋]版)\)',text)
    entries = re.findall(slug+r'/(\d+)\.htm">(.*?)</a>',text)
    bold = any('<B>' in label for _,label in entries)
    bid = 'rjb/shuxue/'+slug
    sections = []
    n = 0
    for page, label in entries:
        title = html.unescape(re.sub('<[^>]+>', '',label)).strip()
        url = source+page+'.htm'
        if bold and '<B>' not in label:
            sections[-1]['lessons'].append(dict(title=title,url=url))
            continue
        match = re.fullmatch(r'([一二三四五六七八九十]|\d+)[、\s]+(.+)',title)
        if match:
            numeral,title = match.groups()
            number = int(numeral) if numeral.isdigit() else NUM.index(numeral)+1
            n += 1
            if number!=n:
                raise ValueError(f'{slug} 单元顺序异常')
            key = 'u'+str(n)
            title = re.sub(r'\s+','',title).replace('~','～')
        else:
            number = None
            key = 'topic'+page
            title = title.lstrip('☆★ ')
        sections.append(dict(id=bid+'/'+key,number=number,title=title,url=url,lessons=[]))
    if n<5 or '复习' not in next(s['title'] for s in reversed(sections) if s['number']):
        raise ValueError(f'{slug} 目录不完整')
    return dict(id=bid,publisher='人教版',subject='数学',grade=grade,term=term,
                edition=edition[1] if edition else None,name=name,url=source,
                cover=source+'cover.jpg',sections=sections)


if __name__=='__main__':
    books=[]
    for slug in IDS:
        if len(sys.argv)>1:
            raw=(Path(sys.argv[1])/(slug+'.html')).read_bytes()
        else:
            with urlopen(BASE+slug+'/',timeout=20) as response:
                raw=response.read()
        books.append(parse(slug,raw))
    dest=Path(__file__).with_name('catalog.json')
    tmp=dest.with_suffix('.tmp')
    tmp.write_text(json.dumps(books,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    tmp.replace(dest)
    lines=['# 人教版小学数学目录','','按教材目录顺序排列，点击册名或章节可查看来源。未标年份的版本沿用原站标注。']
    for book in books:
        edition=book['edition'] or '年份未标注'
        lines.extend(['',f"## [{book['name']} · {edition}]({book['url']})",''])
        for section in book['sections']:
            prefix=f"第{NUM[section['number']-1]}单元" if section['number'] else '专题'
            lines.append(f"- {prefix}　[{section['title']}]({section['url']})")
    dest.with_name('目录.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
