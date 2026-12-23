"""手动运行，关闭终端后退出。"""
import hashlib
import threading
import json
import subprocess
import webbrowser
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from bank import BANK, catalog, build, textbooks
from recognize import recognize
from publish import remote, push


def dashboard(bank):
    _, missing, rows, state, _=catalog(bank)
    return dict(books=textbooks.options("数学"),rows=rows,missing=[h for h,_ in missing],remote=remote(bank.parent),
                revision=hashlib.sha256(json.dumps(state,sort_keys=True).encode()).hexdigest())


def decide(bank, req):
    _,_,rows,state,candidates=catalog(bank)
    code,status,action=req['code'],req['status'],req['action']
    if not any(r['code']==code and r['status']==status and r['version']==req['version'] for r in rows):
        raise ValueError('版本已改变，请刷新后审核')
    entry=state.setdefault(code,{})
    if (status,action) in [('approved','classify'), ('pending','approved')]:
        section=req.get('section',entry.get('section'))
        if section is not None and (section not in textbooks.SECTIONS or
                                    textbooks.SECTIONS[section][0]['subject']!='数学'):
            raise ValueError('无效教材单元')
        entry['section']=section
    if status=='approved' and action=='classify':
        pass
    elif status=='pending' and action in ('approved','rejected'):
        entry.pop('rejected',None)
        entry[action]=candidates[code]
    elif status in ('approved','rejected') and action=='undo':
        del entry[status]
    else:
        raise ValueError('审核操作无效')
    entry['time']=datetime.now(timezone.utc).isoformat()
    tmp=bank/'reviews.tmp'
    tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n')
    tmp.replace(bank/'reviews.json')


class Handler(BaseHTTPRequestHandler):
    mutex=threading.Lock()
    def reply(self,data,mime='application/json',status=200):
        body=data if isinstance(data,bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.end_headers()
        self.wfile.write(body)

    def dispatch(self):
        host='127.0.0.1:'+str(self.server.server_port)
        if self.headers.get('Host')!=host:
            return self.send_error(403)
        if self.command=='GET':
            if self.path=='/cards':
                return self.reply(dashboard(BANK))
            if self.path in ('/','/preview'):
                path=BANK/'review.html' if self.path=='/' else BANK.parent/'docs/index.html'
                return self.reply(path.read_bytes(),'text/html; charset=utf-8')
            if self.path.startswith('/pdf/'):
                pdf=catalog(BANK)[0].get(self.path[5:])
                if pdf:
                    return self.reply(pdf.read_bytes(),'application/pdf')
            return self.send_error(404)
        if self.headers.get('Origin')!='http://'+host or self.headers.get('Content-Type')!='application/json':
            return self.send_error(403)
        size=int(self.headers.get('Content-Length','0'))
        if not 0<size<=4096:
            return self.send_error(400)
        req=json.loads(self.rfile.read(size))
        if self.path=='/review':
            decide(BANK,req)
        elif self.path=='/recognize':
            recognize(BANK,req['id'])
        elif self.path=='/publish':
            info=dashboard(BANK)
            if not info['remote'] or info['remote']!=req['remote'] or info['revision']!=req['revision']:
                raise ValueError('远端或审核状态已变化，请刷新')
            build(BANK)
            return self.reply(push(BANK.parent,info['remote']))
        else:
            return self.send_error(404)
        build(BANK)
        self.reply(True)

    def do_GET(self):
        try:
            with self.mutex:
                self.dispatch()
        except (ValueError,KeyError,TypeError) as exc:
            self.reply(str(exc),status=409)
        except (OSError,subprocess.SubprocessError) as exc:
            print(type(exc).__name__,str(exc)[:140])
            self.reply('执行失败，请查看本机终端，确认工具安装和登录状态。',status=500)
    do_POST=do_GET


if __name__=='__main__':
    build(BANK)
    with ThreadingHTTPServer(('127.0.0.1',18763),Handler) as server:
        url='http://127.0.0.1:18763/'
        print(url,'关闭终端或按 Ctrl+C 结束审核')
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
