# 教材目录

[浏览人教版小学数学 12 册](目录.md)

目录独立于作业归档和题库。任意语言可以直接读取 UTF-8 的 catalog.json。每册有唯一 id、出版社版本、学科、年级、册次、版本标签、目录和封面链接。sections 保留目录顺序，number 为整数表示编号单元，为 null 表示专题。lessons 仅收录原站列出的下级标题。链接指向电子课本网，文件编号不代表印刷页码。

在项目根目录中可以直接调用 Python 接口。

```python
import textbooks

book, = textbooks.books(subject='数学', grade=1, term='上册', publisher='人教版')
section = textbooks.unit(book['id'], 4)
print(section['id'], textbooks.label(section['id']))
```

业务记录只保存章节 id，例如 `rjb/shuxue/xs1s_2024/u4`。版本不同的册次应保留独立 id，不要直接替换已有编号含义。

运行 `python3 textbooks/sync.py` 按指定的 12 个电子课本网目录地址更新快照和目录页。也可传入缓存目录，文件名如 xs1s_2024.html。原站使用 HTTP，更新后应检查数据差异。日常查询不需要联网。
