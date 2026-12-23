"""
把 docs（RST）与 issues（JSONL）统一转成一份可入库的语料。
================================================================
输出 ROS2_data/corpus.jsonl，每行一条片段，字段对齐 Milvus 的动态字段：

    id            稳定 ID：<type>:<distro>:<path>#<chunk_index>
    text          片段正文
    source        来源路径或 issue 编号
    doc_type      docs | issue | comment
    distro        rolling / jazzy / humble（issue 为 null）
    section       RST 章节路径，如 "Getting started > Installation"
    issue_state   open / closed（docs 为 null）
    labels        issue 标签列表
    url           仅 issue 有，指向 GitHub
    chunk_index   同一文档内的块序号

用法：
    python ROS2_data/build_corpus.py
    python ROS2_data/build_corpus.py --max-chars 900 --overlap 120
"""
import argparse
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS_DIR = os.path.join(HERE, "docs")
ISSUES_DIR = os.path.join(HERE, "issues")
OUT = os.path.join(HERE, "corpus.jsonl")

# RST 指令：支持 `.. code::` 与带名字的 `.. rolling image::`，且允许缩进（嵌套在 tab 里）
DIRECTIVE_RE = re.compile(r"^\s*\.\.\s+(?:[\w-]+\s+)?(?P<dir>[\w-]+)::")
OPTION_RE = re.compile(r"^\s+:[a-zA-Z][\w-]*:")
DROPPED_DIRECTIVES = {"toctree", "raw", "include", "image", "figure",
                      "contents", "meta", "only", "highlight"}


def clean_rst(text):
    """去掉 RST 标记，保留可读正文。顺序很重要：先处理双反引号，再处理单反引号。"""
    text = re.sub(r"``([^`]+?)``", r"\1", text)                      # ``行内字面量``
    text = re.sub(r"`([^`<]+?)\s*<[^>]+>`__?", r"\1", text)         # `文字 <url>`__
    text = re.sub(r"`([^`]+?)`__?", r"\1", text)                    # `引用`_
    text = re.sub(r":[\w:+-]+:`([^`]*)`", r"\1", text)              # :doc:`xxx`
    text = re.sub(r"^[=\-~^\"'`#*+:.·]{3,}\s*$", "", text, flags=re.M)   # 标题下划线/分隔线
    text = re.sub(r"^\s*\.\.\s+_[^:\n]*:.*$", "", text, flags=re.M)       # 超链接目标 .. _Name: url
    text = re.sub(r"^\s*\.\.\s+.*$", "", text, flags=re.M)                # 兜底：残留指令与注释
    text = re.sub(r"^\s*\.\.\s*$", "", text, flags=re.M)                  # 孤立 ..
    text = re.sub(r"\(#(\d+)\s*_\)", r"(#\1)", text)                # (#936 _) → (#936)
    text = re.sub(r"(?<=[\w\)\]]) _(?=\s|$)", "", text)             # 行尾孤立下划线
    text = re.sub(r"\|([^|\n]+)\|", r"\1", text)                    # |替换定义|
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse_rst(path):
    """按标题层级切成 (section_path, body) 列表。"""
    try:
        lines = open(path, encoding="utf-8", errors="ignore").read().splitlines()
    except OSError:
        return []

    # 找出标题行：标题与下划线都顶格、下划线为 3+ 个同一字符
    titles = {}
    for i in range(len(lines) - 1):
        cur, nxt = lines[i], lines[i + 1]
        if not cur.strip() or not nxt.strip():
            continue
        if cur != cur.lstrip() or nxt != nxt.lstrip():   # 缩进的不算标题
            continue
        if len(nxt) >= 3 and len(set(nxt)) == 1 and nxt[0] in "=-~^\"'":
            titles[i] = (cur.strip(), nxt[0])

    # 按出现顺序给下划线字符定层级
    order = []
    for _, ch in titles.values():
        if ch not in order:
            order.append(ch)
    level_of = {ch: i for i, ch in enumerate(order)}

    sections, stack, buf = [], [], []
    skip_indent = False

    def flush():
        body = clean_rst("\n".join(buf))
        if body:
            path = " > ".join(clean_rst(t) for _, t in stack) or "(root)"
            sections.append((path, body))
        buf.clear()

    i = 0
    while i < len(lines):
        line = lines[i]

        if i in titles:
            title, ch = titles[i]
            flush()
            lvl = level_of[ch]
            stack = [(l, t) for l, t in stack if l < lvl]
            stack.append((lvl, title))
            i += 2
            continue

        m = DIRECTIVE_RE.match(line)
        if m:
            name = m.group("dir")
            base_indent = len(line) - len(line.lstrip())
            if name in DROPPED_DIRECTIVES:
                # 跳过整个指令块（比指令行缩进更深的都属于它）
                i += 1
                while i < len(lines):
                    ln = lines[i]
                    if ln.strip() and (len(ln) - len(ln.lstrip())) <= base_indent:
                        break
                    i += 1
                continue
            i += 1          # note/warning/code-block/tab：保留内容，丢掉指令行
            continue

        if OPTION_RE.match(line):
            i += 1
            continue

        buf.append(line)
        i += 1

    flush()
    return sections


def chunk_text(text, max_chars, overlap):
    """按段落聚合到 max_chars，超长段落硬切。"""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        if len(cur) + len(p) + 1 <= max_chars:
            cur = f"{cur}\n\n{p}".strip()
        else:
            if cur:
                chunks.append(cur)
            if len(p) <= max_chars:
                cur = p
            else:
                step = max(max_chars - overlap, 1)
                for s in range(0, len(p), step):
                    chunks.append(p[s:s + max_chars])
                cur = ""
    if cur:
        chunks.append(cur)
    return [c for c in chunks if len(c.strip()) >= 20]


def make_id(*parts):
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def build_docs(max_chars, overlap):
    rows = []
    if not os.path.isdir(DOCS_DIR):
        return rows

    for distro in sorted(os.listdir(DOCS_DIR)):
        root = os.path.join(DOCS_DIR, distro)
        if not os.path.isdir(root):
            continue
        for dp, _, fns in os.walk(root):
            for fn in sorted(fns):
                if not fn.lower().endswith((".rst", ".md")):
                    continue
                path = os.path.join(dp, fn)
                rel = os.path.relpath(path, DOCS_DIR).replace("\\", "/")

                sections = parse_rst(path) if fn.lower().endswith(".rst") else [
                    ("(root)", open(path, encoding="utf-8", errors="ignore").read())]

                idx = 0
                for section, body in sections:
                    for piece in chunk_text(body, max_chars, overlap):
                        rows.append({
                            "id": f"docs:{distro}:{make_id(rel, section, idx)}",
                            "text": piece,
                            "source": rel,
                            "doc_type": "docs",
                            "distro": distro,
                            "section": section[:200],
                            "issue_state": None,
                            "labels": [],
                            "url": None,
                            "chunk_index": idx,
                        })
                        idx += 1
    return rows


def build_issues(max_chars, overlap):
    rows = []
    issues_file = os.path.join(ISSUES_DIR, "navigation2_issues.jsonl")
    comments_file = os.path.join(ISSUES_DIR, "navigation2_comments.jsonl")

    if os.path.exists(issues_file):
        for line in open(issues_file, encoding="utf-8"):
            it = json.loads(line)
            body = f"{it['title']}\n\n{it.get('body') or ''}".strip()
            for k, piece in enumerate(chunk_text(body, max_chars, overlap)):
                rows.append({
                    "id": f"issue:nav2:{it['number']}#{k}",
                    "text": piece,
                    "source": f"navigation2#{it['number']}",
                    "doc_type": "issue",
                    "distro": None,
                    "section": it["title"][:200],
                    "issue_state": it["state"],
                    "labels": it.get("labels", []),
                    "url": it["html_url"],
                    "chunk_index": k,
                })

    if os.path.exists(comments_file):
        for line in open(comments_file, encoding="utf-8"):
            c = json.loads(line)
            body = f"[{c['issue_title']}]\n\n{c['body']}".strip()
            for k, piece in enumerate(chunk_text(body, max_chars, overlap)):
                rows.append({
                    "id": f"comment:nav2:{c['comment_id']}#{k}",
                    "text": piece,
                    "source": f"navigation2#{c['issue_number']}",
                    "doc_type": "comment",
                    "distro": None,
                    "section": c["issue_title"][:200],
                    "issue_state": "closed",
                    "labels": [],
                    "url": c.get("html_url"),
                    "chunk_index": k,
                })
    return rows


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--max-chars", type=int, default=800)
    p.add_argument("--overlap", type=int, default=100)
    args = p.parse_args()

    print("构建 docs 片段 ...")
    docs = build_docs(args.max_chars, args.overlap)
    print(f"  {len(docs)} 条")

    print("构建 issues 片段 ...")
    issues = build_issues(args.max_chars, args.overlap)
    print(f"  {len(issues)} 条")

    rows = docs + issues
    if not rows:
        sys.exit("没有数据，先跑 fetch_docs.py / fetch_issues.py")

    with open(OUT, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    chars = sum(len(r["text"]) for r in rows)
    by_type = {}
    for r in rows:
        by_type[r["doc_type"]] = by_type.get(r["doc_type"], 0) + 1

    print(f"\n写出 {OUT}")
    print(f"  总片段 {len(rows):,}　总字符 {chars:,}　平均 {chars // max(len(rows), 1)} 字符/片段")
    for k, v in sorted(by_type.items(), key=lambda x: -x[1]):
        print(f"  {k:10s} {v:>6,}")
    print(f"  文件大小 {os.path.getsize(OUT) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
