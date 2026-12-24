"""M0 规则抽取：从 corpus_small.jsonl 抽 changelog / issue / comment 的版本链路。

不调用 LLM。输出 kg_data/m0_graph.json，供 import_neo4j.py 导入。
"""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[2]
DEFAULT_SRC = ROS2_DIR / "corpus_small.jsonl"
DEFAULT_OUT = ROS2_DIR / "kg_data" / "m0_graph.json"

TEXT_RE = re.compile(r"^(\S+)\s+([0-9][0-9A-Za-z.\-+]*)\s+\((\d{4}-\d{2}-\d{2})\):\s*(.*)$")
TRAILING_PR_RE = re.compile(r"\s*\(#(\d+)\)\s*$")


def extract_package(row):
    return Path(row.get("source", "")).stem


def parse_changelog_text(row):
    text = row.get("text", "").strip()
    m = TEXT_RE.match(text)
    if not m:
        return None, None, text
    pkg, version, date, desc = m.groups()
    desc = TRAILING_PR_RE.sub("", desc).strip()
    return version, date, desc


def parse_issue_number(source):
    if "#" in source:
        return source.split("#", 1)[1].strip()
    return source.strip()


def build_graph(rows, build_id):
    nodes = {}
    edges = {}

    def add_node(label, node_id, props):
        if node_id not in nodes:
            nodes[node_id] = {"label": label, "id": node_id, "props": {}}
        for k, v in props.items():
            if v is not None:
                nodes[node_id]["props"][k] = v

    def add_edge(rel_type, start, end, evidence=None, extra=None):
        key = (rel_type, start, end)
        if key not in edges:
            edges[key] = {
                "type": rel_type,
                "start": start,
                "end": end,
                "props": {
                    "confidence": 0.95,
                    "extractor": "rule",
                    "build_id": build_id,
                },
            }
        props = edges[key]["props"]
        if evidence:
            ev = set(props.get("evidence", []))
            ev.add(evidence)
            props["evidence"] = sorted(ev)
        for k, v in (extra or {}).items():
            if v is not None:
                props[k] = v

    for row in rows:
        doc_type = row.get("doc_type")
        chunk_id = row.get("id")
        if not chunk_id or doc_type not in ("changelog", "issue", "comment"):
            continue

        add_node("Chunk", chunk_id, {
            "source": row.get("source"),
            "section": row.get("section"),
            "doc_type": doc_type,
            "chunk_index": row.get("chunk_index", 0),
            "text_hash": hashlib.sha1(row.get("text", "").encode("utf-8")).hexdigest()[:16],
        })

        if doc_type == "changelog":
            pkg = extract_package(row)
            version = row.get("version")
            parsed_version, date, desc = parse_changelog_text(row)
            version = version or parsed_version
            if not pkg or not version:
                continue

            pkg_id = f"ent:pkg:ros2:{pkg}"
            rel_id = f"ent:rel:ros2:{pkg}@{version}"
            add_node("Package", pkg_id, {"name": pkg})
            add_node("ReleaseVersion", rel_id, {
                "package": pkg,
                "version": version,
                "released_at": date,
            })
            add_edge("HAS_RELEASE", pkg_id, rel_id, evidence=chunk_id)
            add_edge("HAS_EVIDENCE", rel_id, chunk_id)

            pr_number = row.get("pr_number")
            if pr_number is None:
                m = re.search(r"#(\d+)", row.get("text", ""))
                pr_number = int(m.group(1)) if m else None
            if pr_number is not None:
                pr_id = f"ent:pr:{pkg}:{pr_number}"
                add_node("PullRequest", pr_id, {
                    "number": int(pr_number),
                    "package": pkg,
                    "title": desc,
                    "url": row.get("url"),
                })
                add_edge("INCLUDES_PR", rel_id, pr_id, evidence=chunk_id)

        elif doc_type == "issue":
            num = parse_issue_number(row.get("source", ""))
            issue_id = f"ent:issue:nav2:{num}"
            add_node("Issue", issue_id, {
                "number": int(num) if num.isdigit() else num,
                "state": row.get("issue_state"),
                "title": row.get("section"),
                "url": row.get("url"),
                "labels": row.get("labels") or [],
            })
            add_edge("HAS_EVIDENCE", issue_id, chunk_id)

        elif doc_type == "comment":
            num = parse_issue_number(row.get("source", ""))
            issue_id = f"ent:issue:nav2:{num}"
            comment_id = f"ent:comment:nav2:{chunk_id.split(':')[-1]}"
            add_node("Issue", issue_id, {"number": int(num) if num.isdigit() else num})
            add_node("Comment", comment_id, {
                "issue_number": int(num) if num.isdigit() else num,
                "url": row.get("url"),
            })
            add_edge("ON", comment_id, issue_id, evidence=chunk_id)
            add_edge("HAS_EVIDENCE", comment_id, chunk_id)

    node_list = list(nodes.values())
    edge_list = list(edges.values())
    return {
        "build_id": build_id,
        "schema_version": "0.1.0-m0",
        "scope": "version_change",
        "source": str(DEFAULT_SRC.name),
        "nodes": node_list,
        "edges": edge_list,
        "stats": {
            "nodes": len(node_list),
            "edges": len(edge_list),
            "labels": dict(Counter(n["label"] for n in node_list)),
            "relationships": dict(Counter(e["type"] for e in edge_list)),
        },
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--src", default=str(DEFAULT_SRC))
    p.add_argument("--out", default=str(DEFAULT_OUT))
    p.add_argument("--build-id", default="m0-20261224")
    args = p.parse_args()

    with open(args.src, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]

    graph = build_graph(rows, args.build_id)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(graph, f, ensure_ascii=False, indent=2)

    print(f"源语料 {len(rows)} 条 -> 节点 {graph['stats']['nodes']}，边 {graph['stats']['edges']}")
    print("节点：", graph["stats"]["labels"])
    print("关系：", graph["stats"]["relationships"])
    print(f"输出 {out}")


if __name__ == "__main__":
    main()
