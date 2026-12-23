"""
构建小规模验证库：按主题切一个约 400 条的切片。
================================================================
为什么先做小库：
  BGE-M3 在 CPU 上 1.6 条/秒，全量 16,700 条约 3 小时。
  小库 400 条只要 4 分钟——改分块策略、调权重、改 prompt 都能快速重跑。
  验证通过后再放大，避免在错误的策略上烧掉半天。

主题选择依据（实测四类数据的关键词覆盖）：
  parameter  文档 110 / Nav2 146 / changelog 312 / issue 112  ← 四源最强
  lifecycle   文档  28 / Nav2  41 / changelog  83 / issue  56  ← 四源齐全
  tf2         文档  38 / Nav2  15 / changelog 159 / issue  12  ← 报错典型

  没选 action / launch：action 太泛（匹配 "in action" 之类），launch 在 changelog 有 559 条会压垮其他主题。

用法：
    python ROS2_data/build_small.py
    python ROS2_data/build_small.py --themes parameter tf2
    python ROS2_data/build_small.py --docs-per-theme 80 --cl-per-theme 50
"""
import argparse
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
# 读跨版本去重后的 slim 语料：docs 带合并后的 distros 数组，
# 这样小库入库后 ARRAY_CONTAINS(distros, "jazzy") 过滤才有效。
CORPUS = os.path.join(HERE, "corpus_slim.jsonl")
CHANGELOG_DIR = os.path.join(HERE, "changelogs")
ISSUES = os.path.join(HERE, "issues", "navigation2_issues.jsonl")
COMMENTS = os.path.join(HERE, "issues", "navigation2_comments.jsonl")
OUT = os.path.join(HERE, "corpus_small.jsonl")

THEMES = {
    "parameter": ["parameter"],
    "lifecycle": ["lifecycle"],
    "tf2": ["tf2", "transform"],
}

VERSION_RE = re.compile(r"^(\d+\.\d+\.\d+)\s+\((\d{4}-\d{2}-\d{2})\)")
ENTRY_RE = re.compile(r"^\*\s+(.+)$")
PR_IN_ENTRY = re.compile(r"`#(\d+)\s*<([^>]+)>`_")
# 把 RST 链接标记还原成 (#1234)，否则正文里会留一长串 URL
RST_LINK = re.compile(r"\(`#(\d+)\s*<[^>]+>`_\)")


def is_nav_list(text):
    """识别 RST 目录/导航列表片段——它们只有标题没有内容，检索价值低。"""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(lines) < 3:
        return False
    linky = sum(1 for l in lines if re.search(r"</[^>]+>|<[^>]+>`_|^\.\./", l))
    return linky / len(lines) > 0.6


def match_theme(text, kws):
    t = text.lower()
    return any(k in t for k in kws)


def pick_docs(theme, kws, limit):
    """从已切好的 corpus 里按主题挑片段，保持来源多样性。"""
    picked, per_source = [], {}
    with open(CORPUS, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r["doc_type"] != "docs":
                continue
            if not match_theme(r["text"] + " " + (r.get("section") or ""), kws):
                continue
            if is_nav_list(r["text"]):
                continue
            src = r["source"]
            # 每个文件最多取 6 条，避免单个长文档占满配额
            if per_source.get(src, 0) >= 6:
                continue
            per_source[src] = per_source.get(src, 0) + 1
            item = dict(r)
            item["theme"] = theme
            picked.append(item)
            if len(picked) >= limit:
                break
    return picked


def pick_changelog(theme, kws, limit):
    """按版本块解析 changelog，每条变更单独成片段。"""
    out = []
    if not os.path.isdir(CHANGELOG_DIR):
        return out

    for fn in sorted(os.listdir(CHANGELOG_DIR)):
        if not fn.endswith(".rst"):
            continue
        pkg = fn[:-4]
        version, date = None, None
        for line in open(os.path.join(CHANGELOG_DIR, fn), encoding="utf-8", errors="ignore"):
            m = VERSION_RE.match(line.strip())
            if m:
                version, date = m.group(1), m.group(2)
                continue
            m = ENTRY_RE.match(line.strip())
            if not m or not version:
                continue
            body = m.group(1).strip()
            if not match_theme(body, kws):
                continue
            pm = PR_IN_ENTRY.search(body)
            text = RST_LINK.sub(r"(#\1)", body)
            out.append({
                "id": f"changelog:{pkg}:{version}:{len(out)}",
                "text": f"{pkg} {version} ({date}): {text}",
                "source": f"changelogs/{pkg}.rst",
                "doc_type": "changelog",
                "distro": None,
                "distros": [],
                "section": f"{pkg} > {version}",
                "issue_state": None,
                "labels": [],
                "url": pm.group(2) if pm else None,
                "chunk_index": 0,
                "is_changelog": True,
                "theme": theme,
                "version": version,
                "date": date,
                "pr_number": int(pm.group(1)) if pm else None,
            })
            if len(out) >= limit:
                return out
    return out


def pick_issues(theme, kws, limit):
    """issue 标题命中优先，其次正文。"""
    hits, comments_by_issue = [], {}

    if os.path.exists(COMMENTS):
        for line in open(COMMENTS, encoding="utf-8"):
            c = json.loads(line)
            comments_by_issue.setdefault(c["issue_number"], []).append(c)

    for line in open(ISSUES, encoding="utf-8"):
        r = json.loads(line)
        if not match_theme(r["title"], kws):
            continue
        body = r["body"] or ""
        hits.append({
            "id": f"issue:nav2:{r['number']}",
            "text": f"{r['title']}\n\n{body}".strip(),
            "source": f"navigation2#{r['number']}",
            "doc_type": "issue",
            "distro": None,
            "distros": [],
            "section": r["title"][:200],
            "issue_state": r["state"],
            "labels": r.get("labels", []),
            "url": r["html_url"],
            "chunk_index": 0,
            "is_changelog": False,
            "theme": theme,
        })
        if len(hits) >= limit:
            break

    # 附上这些 issue 的评论（最多 2 条/issue）
    # 注意：必须遍历 base 的副本，边遍历边往 hits 里 append 会变成死循环
    base = list(hits)
    for it in base:
        num = int(it["source"].split("#")[1])
        for c in comments_by_issue.get(num, [])[:2]:
            hits.append({
                "id": f"comment:nav2:{c['comment_id']}",
                "text": f"[{c['issue_title']}]\n\n{c['body']}",
                "source": f"navigation2#{num}",
                "doc_type": "comment",
                "distro": None,
                "distros": [],
                "section": c["issue_title"][:200],
                "issue_state": "closed",
                "labels": [],
                "url": c.get("html_url"),
                "chunk_index": 0,
                "is_changelog": False,
                "theme": theme,
            })
    return hits


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--themes", nargs="+", default=list(THEMES))
    p.add_argument("--docs-per-theme", type=int, default=80)
    p.add_argument("--cl-per-theme", type=int, default=50)
    p.add_argument("--issue-per-theme", type=int, default=15)
    args = p.parse_args()

    rows = []
    for theme in args.themes:
        kws = THEMES.get(theme)
        if not kws:
            print(f"未知主题 {theme}，跳过")
            continue
        d = pick_docs(theme, kws, args.docs_per_theme)
        c = pick_changelog(theme, kws, args.cl_per_theme)
        i = pick_issues(theme, kws, args.issue_per_theme)
        rows.extend(d + c + i)
        print(f"{theme:12s} 文档 {len(d):>3}  changelog {len(c):>3}  issue+评论 {len(i):>3}")

    # 按 id 去重
    seen, uniq = set(), []
    for r in rows:
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        uniq.append(r)

    with open(OUT, "w", encoding="utf-8") as f:
        for r in uniq:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    from collections import Counter
    by_type = Counter(r["doc_type"] for r in uniq)
    chars = sum(len(r["text"]) for r in uniq)

    print()
    print(f"合计 {len(uniq):,} 条　{chars:,} 字符　{os.path.getsize(OUT)/1e6:.1f} MB")
    print(f"  按类型：{dict(by_type)}")
    print(f"  预计编码：{len(uniq)/1.6/60:.1f} 分钟（1.6 条/秒）")
    print(f"输出 {OUT}")


if __name__ == "__main__":
    main()
