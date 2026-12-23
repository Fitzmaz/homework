"""向独立的 GitHub main 历史提交两个站点文件，不读取工作区的 Git 索引。"""
import os
import re
import subprocess
import tempfile
from pathlib import Path


def remote(root):
    proc=subprocess.run(['git','remote','get-url','--push','origin'],cwd=root,capture_output=True,text=True)
    url=proc.stdout.strip()
    return url if re.fullmatch(r'(?:https://github\.com/|git@github\.com:)[\w.-]+/[\w.-]+',url) else ''


def push(root,url):
    with tempfile.TemporaryDirectory() as tmp:
        def git(*args):
            return subprocess.run(['git',*args],cwd=tmp,check=True,timeout=120,text=True,
                stdout=subprocess.PIPE,env={**os.environ,'GIT_TERMINAL_PROMPT':'0'}).stdout.strip()
        git('init','-q','-b','main')
        if git('ls-remote',url,'refs/heads/main'):
            git('fetch','-q','--depth=1',url,'refs/heads/main')
            git('reset','--mixed','FETCH_HEAD')
            existing=set(git('ls-files','docs').splitlines())
            if existing-{'docs/.nojekyll','docs/index.html'}:
                raise ValueError('远端 docs 含其他文件，已停止推送')
        docs=Path(tmp)/'docs'
        docs.mkdir()
        (docs/'index.html').write_bytes((root/'docs/index.html').read_bytes())
        (docs/'.nojekyll').touch()
        git('add','-f','--','docs/index.html','docs/.nojekyll')
        if not git('diff','--cached','--name-only'):
            return '远端已是当前版本'
        git('commit','-qm','Publish approved math exercises')
        git('push',url,'HEAD:refs/heads/main')
        if git('rev-parse','HEAD')!=git('ls-remote',url,'refs/heads/main').split()[0]:
            raise ValueError('远端校验失败')
        return '已推送至 GitHub main/docs'
