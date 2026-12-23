#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""钉钉学习反馈归档与作业提取

用法:
    python3 collect.py              # 采集今天
    python3 collect.py 2026-09-23   # 补采指定日期
    python3 collect.py --force      # 已归档日期强制重采
    python3 collect.py --regen-html # 只重新生成查看页
"""

import argparse
import datetime
import html
import json
import os
import re
import shutil
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

IMG_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- 采集

def run_dws(args, cwd):
    """运行 dws 命令，返回 (returncode, stdout)。"""
    cmd = ["dws"] + args
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=150)
    return proc.returncode, proc.stdout


def message_query(group, teacher, date_str):
    tomorrow = datetime.date.fromisoformat(date_str) + datetime.timedelta(days=1)
    return [
        "chat", "+chat-messages", "--group", group, "--sender", teacher["sender_id"],
        "--start", date_str + "T00:00:00+08:00", "--end", tomorrow.isoformat() + "T00:00:00+08:00",
        "--order", "asc", "--page-all", "--format", "json",
    ]


def collect_teacher(group, teacher, date_str, day_dir, force, *, strict=False):
    """采集一位老师当日消息，返回处理结果 dict；当日无消息返回 None。"""
    subject = teacher["subject"]
    raw_name = f"raw_{subject}.json"
    res_name = f"res_{subject}"
    raw_path = os.path.join(day_dir, raw_name)
    res_dir = os.path.join(day_dir, res_name)

    # 清理上次残留
    for p in (raw_path, res_dir):
        if os.path.isfile(p):
            os.remove(p)
        elif os.path.isdir(p):
            shutil.rmtree(p)

    args = message_query(group, teacher, date_str) + [
        "--download-resources",
        "--output", f"./{raw_name}", "--overwrite",
        "--output-dir", f"./{res_name}",
    ]
    rc, stdout = run_dws(args, day_dir)

    # 优先读落盘 ledger；失败时回退解析 stdout（单项资源下载失败 dws 也会非零退出，
    # 但消息与已下载资源仍可部分使用）
    raw = None
    if os.path.isfile(raw_path):
        with open(raw_path, encoding="utf-8") as f:
            raw = json.load(f)
    else:
        try:
            raw = json.loads(stdout)
        except (json.JSONDecodeError, TypeError):
            raw = None

    if strict and (rc or not raw or not raw.get("complete") or raw.get("hasMore")
                   or raw.get("failures") or raw.get("partial") or "messages" not in raw):
        raise RuntimeError(f"dws 查询不完整 (code={rc})")
    if raw is None or "messages" not in (raw or {}):
        print(f"dws 命令失败({rc})，无法获取 {subject} 消息:\n{stdout[:2000]}", file=sys.stderr)
        sys.exit(1)
    if rc != 0:
        print(f"警告: {subject} dws 退出码 {rc}，按部分成功继续处理（详见 failures）", file=sys.stderr)

    if not raw.get("complete"):
        print(f"警告: {subject} 消息读取不完整 (stopReason={raw.get('stopReason')}, failures={raw.get('failures')})",
              file=sys.stderr)
    downloads = raw.get("resourceDownloads") or {}
    if strict and (downloads.get("failures") or downloads.get("ok") is False):
        raise RuntimeError("附件下载失败")
    if not downloads.get("ok"):
        print(f"警告: {subject} 资源下载存在失败: {downloads.get('failures')}", file=sys.stderr)

    messages = raw.get("messages") or []
    if not messages:
        for p in (raw_path, res_dir):
            if os.path.isfile(p):
                os.remove(p)
            elif os.path.isdir(p):
                shutil.rmtree(p)
        return None

    # resourceId -> 本地文件路径
    res_map = {}
    for d in downloads.get("downloads") or []:
        local = os.path.join(day_dir, d.get("localPath", ""))
        if os.path.isfile(local):
            res_map[d["resourceId"]] = local

    if strict and any(ref.get("resourceId") not in res_map
                      for msg in messages for ref in msg.get("resourceRefs") or []):
        raise RuntimeError("缺少附件")
    return {
        "subject": subject,
        "teacher": teacher["name"],
        "messages": messages,
        "res_map": res_map,
        "res_dir": res_dir,
        "raw_path": raw_path,
    }


# ---------------------------------------------------------------- 消息处理管道（按类型自动适配）

MEDIA_MARK = re.compile(r"\[(?:图片消息|文件|语音|视频)\]\([^)]*\)")
FILE_MARK = re.compile(r"^\[文件\]\s+(.*?)\s+fileId:.*$", re.S)


def clean_text(text):
    """去掉消息文本中的媒体占位标记，保留正文。"""
    if not text:
        return ""
    # 去掉 dingtalk 内部链接类消息的 chains 噪声行
    lines = []
    for line in text.splitlines():
        if line.startswith(("chains", "dingtalk://", "[{", "[\"", "{\"")):
            continue
        lines.append(line)
    cleaned = "\n".join(lines)
    cleaned = MEDIA_MARK.sub("", cleaned)
    cleaned = FILE_MARK.sub(r"（文件：\1）", cleaned)
    return cleaned.strip()


def classify_resource(ref, local_path):
    """按资源类型分类：image / pdf / other。"""
    name = (ref.get("name") or os.path.basename(local_path) or "").lower()
    ext = os.path.splitext(name)[1] or os.path.splitext(local_path)[1]
    ctype = (ref.get("contentType") or "").lower()
    if ext == ".pdf" or "pdf" in ctype:
        return "pdf"
    if ext in IMG_EXTS or ctype.startswith("image"):
        return "image"
    return "other"


def extract_pdf_text(pdf_path):
    """用 pypdf 提取 PDF 文字；扫描件返回空。"""
    try:
        from pypdf import PdfReader
        reader = PdfReader(pdf_path)
        pages = []
        for page in reader.pages:
            t = (page.extract_text() or "").strip()
            if t:
                pages.append(t)
        return "\n".join(pages).strip()
    except Exception as e:
        print(f"警告: PDF 文字提取失败 {pdf_path}: {e}", file=sys.stderr)
        return ""


def process_teacher(result, day_dir, file_counter):
    """统一处理管道：文本→提取、图片→落盘引用、PDF→提取文字、其他→落盘标注。"""
    subject = result["subject"]
    files_dir = os.path.join(day_dir, "files")
    os.makedirs(files_dir, exist_ok=True)

    texts = []          # 正文文字（含 PDF 提取文字）
    images = []         # 归档图片相对路径
    attachments = []    # 附件清单 [{path, name, kind, extracted}]
    msg_summaries = []  # meta 用消息摘要

    for msg in result["messages"]:
        mtime = msg.get("createTime", "")
        body = clean_text(msg.get("text", ""))
        if body:
            texts.append(body)

        for ref in msg.get("resourceRefs") or []:
            rid = ref.get("resourceId")
            local = result["res_map"].get(rid)
            if not local or not os.path.isfile(local):
                print(f"警告: {subject} 资源未下载成功，跳过 ({ref.get('name') or rid})", file=sys.stderr)
                continue
            result["res_map"].pop(rid, None)
            kind = classify_resource(ref, local)
            file_counter[0] += 1
            seq = f"{file_counter[0]:02d}"
            orig_name = ref.get("name") or os.path.basename(local)
            ext = os.path.splitext(orig_name)[1] or os.path.splitext(local)[1] or ""
            if not ref.get("name"):
                orig_name = ("图片" if kind == "image" else "附件") + ext
            new_name = f"{seq}_{re.sub(r'[\\/:*?\"<>|]', '_', orig_name)}"
            dest = os.path.join(files_dir, new_name)
            shutil.move(local, dest)
            rel = os.path.join("files", new_name)
            entry = {"path": rel, "name": orig_name, "kind": kind, "time": mtime}
            if kind == "image":
                images.append(rel)
            elif kind == "pdf":
                pdf_text = extract_pdf_text(dest)
                if pdf_text:
                    entry["extracted"] = True
                    texts.append(f"（{orig_name} 提取）\n{pdf_text}")
                else:
                    entry["extracted"] = False
                    texts.append(f"（{orig_name} 为扫描版PDF，未提取到文字，见附件 {rel}）")
            else:
                texts.append(f"（附件 {orig_name}，见 {rel}）")
            attachments.append(entry)

        msg_summaries.append({
            "messageId": msg.get("messageId"),
            "time": mtime,
            "sender": msg.get("sender"),
            "text": msg.get("text"),
            "resources": [a for a in attachments if a["time"] == mtime],
        })

    # 清理 dws 中间产物
    for p in (result["raw_path"], result["res_dir"]):
        if os.path.isfile(p):
            os.remove(p)
        elif os.path.isdir(p):
            shutil.rmtree(p)

    return {
        "subject": subject,
        "teacher": result["teacher"],
        "texts": texts,
        "images": images,
        "attachments": attachments,
        "messages": msg_summaries,
    }


# ---------------------------------------------------------------- 归档输出

def write_feedback_md(day_dir, date_str, sections):
    lines = [f"# 学习反馈 {date_str}", ""]
    for s in sections:
        found = bool(s["texts"] or s["images"] or s["attachments"])
        lines.append(f"## {s['subject']}（{s['teacher']}）")
        lines.append("")
        if not found:
            lines.append("今日未收到消息")
        else:
            for t in s["texts"]:
                lines.append(t)
                lines.append("")
            for img in s["images"]:
                lines.append(f"![{s['subject']}反馈]({img})")
                lines.append("")
            for a in s["attachments"]:
                lines.append(f"- 附件：[{a['name']}]({a['path']})")
        lines.append("")
    with open(os.path.join(day_dir, "feedback.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def write_homework_txt(day_dir, date_str, sections, *, clipboard=True):
    lines = [f"📚 今日作业 {date_str}", ""]
    for s in sections:
        lines.append(f"【{s['subject']}】")
        if s["texts"]:
            lines.append("\n".join(s["texts"]))
        else:
            lines.append("今日未收到")
        lines.append("")
    lines.append("—— 来自钉钉群整理")
    content = "\n".join(lines)
    path = os.path.join(day_dir, "homework.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    if not clipboard:
        return content
    # 复制到剪贴板（仅 macOS）
    try:
        subprocess.run(["pbcopy"], input=content, text=True, check=True)
        print("微信消息已复制到剪贴板，可直接粘贴发送")
    except Exception:
        print(f"剪贴板复制失败，请手动查看 {path}")
    return content


def write_meta_json(day_dir, date_str, sections):
    meta = {
        "date": date_str,
        "collectedAt": datetime.datetime.now().isoformat(timespec="seconds"),
        "teachers": [
            {
                "subject": s["subject"],
                "teacher": s["teacher"],
                "texts": s["texts"],
                "images": s["images"],
                "attachments": s["attachments"],
                "messages": s["messages"],
            }
            for s in sections
        ],
    }
    with open(os.path.join(day_dir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- index.html

def build_html_index(archive_dir):
    """遍历 archive/ 下所有含 meta.json 的日期目录，全量生成 index.html。"""
    days = []
    for name in sorted(os.listdir(archive_dir)):
        meta_path = os.path.join(archive_dir, name, "meta.json")
        if not os.path.isfile(meta_path):
            continue
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        day_data = {"date": name, "teachers": []}
        for t in meta.get("teachers", []):
            texts = t.get("texts", [])
            # 兼容旧 meta：从消息原文清洗
            if not texts:
                for m in t.get("messages", []):
                    ct = clean_text(m.get("text", ""))
                    if ct:
                        texts.append(ct)
            day_data["teachers"].append({
                "subject": t["subject"],
                "teacher": t["teacher"],
                "texts": texts,
                "images": t.get("images", []),
                "attachments": t.get("attachments", []),
            })
        days.append(day_data)

    days_json = json.dumps(days, ensure_ascii=False)
    tpl = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<title>学习反馈归档</title>
<style>
 body { font-family: -apple-system, "PingFang SC", sans-serif; margin: 0; background: #f5f6f8; }
 header { position: sticky; top: 0; background: #fff; padding: 12px 20px; box-shadow: 0 1px 4px rgba(0,0,0,.08);
          display: flex; gap: 12px; align-items: center; flex-wrap: wrap; z-index: 10; }
 header h1 { font-size: 18px; margin: 0 16px 0 0; }
 select, input[type=search] { padding: 6px 10px; border: 1px solid #ccc; border-radius: 6px; font-size: 14px; }
 input[type=search] { width: 240px; }
 #count { color: #888; font-size: 13px; }
 main { max-width: 860px; margin: 20px auto; padding: 0 16px; }
 .card { background: #fff; border-radius: 10px; padding: 16px 20px; margin-bottom: 18px;
         box-shadow: 0 1px 3px rgba(0,0,0,.06); }
 .card h2 { font-size: 17px; margin: 0 0 4px; color: #1a73e8; }
 .card .meta { color: #999; font-size: 12px; margin-bottom: 10px; }
 .subject { border-top: 1px dashed #eee; padding-top: 10px; margin-top: 10px; }
 .subject h3 { font-size: 15px; margin: 0 0 8px; }
 .subject pre { white-space: pre-wrap; font-family: inherit; font-size: 14px; line-height: 1.6; margin: 0 0 8px; }
 .imgs img { max-width: 160px; max-height: 160px; margin: 4px; border-radius: 6px; cursor: zoom-in; border: 1px solid #eee; }
 .atts a { color: #1a73e8; font-size: 13px; text-decoration: none; margin-right: 12px; }
 mark { background: #ffe58f; }
 .empty { text-align: center; color: #aaa; padding: 60px 0; }
</style>
</head>
<body>
<header>
 <h1>📖 学习反馈归档</h1>
 <select id="dateSel"><option value="">全部日期</option></select>
 <input type="search" id="search" placeholder="输入关键词检索…">
 <span id="count"></span>
</header>
<main id="list"></main>
<script>
const DAYS = __DAYS__;
const list = document.getElementById('list');
const dateSel = document.getElementById('dateSel');
const search = document.getElementById('search');

[...new Set(DAYS.map(d => d.date))].sort().reverse().forEach(dt => {
  const o = document.createElement('option'); o.value = dt; o.textContent = dt; dateSel.appendChild(o);
});

function esc(s){ return s.replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
function highlight(s, kw){
  s = esc(s);
  if (!kw) return s;
  const re = new RegExp(kw.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&'), 'gi');
  return s.replace(re, m => '<mark>' + m + '</mark>');
}

function render(){
  const dt = dateSel.value, kw = search.value.trim();
  const out = [];
  for (const day of DAYS){
    if (dt && day.date !== dt) continue;
    let cardHtml = '';
    let hit = false;
    for (const t of day.teachers){
      let body = '';
      for (const txt of t.texts){
        const show = highlight(txt, kw);
        if (!kw || txt.includes(kw)) hit = true;
        body += '<pre>' + show + '</pre>';
      }
      if (!kw) hit = true;
      const imgs = t.images.map(p => '<img src="' + day.date + '/' + p + '" loading="lazy">').join('');
      const atts = t.attachments.map(a => '<a href="' + day.date + '/' + a.path + '">' + esc(a.name) + '</a>').join('');
      if (body || imgs || atts || true)
        cardHtml += '<div class="subject"><h3>' + esc(t.subject + '（' + t.teacher + '）') + '</h3>'
                  + (body || '<pre>今日未收到消息</pre>')
                  + (imgs ? '<div class="imgs">' + imgs + '</div>' : '')
                  + (atts ? '<div class="atts">附件：' + atts + '</div>' : '')
                  + '</div>';
    }
    if (kw && !hit) continue;
    out.push('<div class="card"><h2>' + day.date + '</h2>'
            + '<div class="meta">共 ' + day.teachers.length + ' 位老师</div>' + cardHtml + '</div>');
  }
  document.getElementById('count').textContent = out.length + ' 天';
  list.innerHTML = out.join('') || '<div class="empty">无匹配结果</div>';
  list.querySelectorAll('.imgs img').forEach(img =>
    img.addEventListener('click', () => window.open(img.src)));
}
dateSel.addEventListener('change', render);
search.addEventListener('input', render);
render();
</script>
</body>
</html>
"""
    html_content = tpl.replace("__DAYS__", days_json)
    out_path = os.path.join(archive_dir, "index.html")
    with open(out_path + ".tmp", "w", encoding="utf-8") as f:
        f.write(html_content)
    os.replace(out_path + ".tmp", out_path)
    print(f"查看页已生成: {out_path}")
    return out_path


# ---------------------------------------------------------------- 主流程

def collect_day(cfg, date_str, force):
    archive_dir = os.path.join(BASE_DIR, cfg["archive_dir"])
    day_dir = os.path.join(archive_dir, date_str)

    if os.path.isdir(day_dir) and os.path.isfile(os.path.join(day_dir, "meta.json")) and not force:
        print(f"{date_str} 已归档，跳过（使用 --force 重采）")
        return
    if os.path.isdir(day_dir):
        shutil.rmtree(day_dir)
    os.makedirs(day_dir, exist_ok=True)

    file_counter = [0]
    sections = []
    for teacher in cfg["teachers"]:
        result = collect_teacher(cfg["group"], teacher, date_str, day_dir, force)
        if result is None:
            print(f"{teacher['subject']}（{teacher['name']}）当日无消息")
            sections.append({
                "subject": teacher["subject"],
                "teacher": teacher["name"],
                "texts": [], "images": [], "attachments": [], "messages": [],
            })
            continue
        section = process_teacher(result, day_dir, file_counter)
        sections.append(section)
        print(f"{teacher['subject']}（{teacher['name']}）: "
              f"{len(result['messages'])} 条消息, {len(section['images'])} 张图片, "
              f"{len(section['attachments'])} 个附件")

    write_feedback_md(day_dir, date_str, sections)
    write_meta_json(day_dir, date_str, sections)
    write_homework_txt(day_dir, date_str, sections)
    print(f"归档完成: {day_dir}")


def main():
    parser = argparse.ArgumentParser(description="钉钉学习反馈归档与作业提取")
    parser.add_argument("date", nargs="?", help="日期 YYYY-MM-DD，默认今天")
    parser.add_argument("--force", action="store_true", help="已归档日期强制重采")
    parser.add_argument("--regen-html", action="store_true", help="只重新生成查看页")
    args = parser.parse_args()

    cfg = load_config()
    archive_dir = os.path.join(BASE_DIR, cfg["archive_dir"])
    os.makedirs(archive_dir, exist_ok=True)

    if args.regen_html:
        build_html_index(archive_dir)
        return

    date_str = args.date or datetime.date.today().isoformat()
    collect_day(cfg, date_str, args.force)
    build_html_index(archive_dir)


if __name__ == "__main__":
    main()
