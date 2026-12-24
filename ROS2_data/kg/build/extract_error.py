"""M1 规则抽取：在 M0 图谱上增加 error_diagnosis 相关节点与边。

不调用 LLM。输入 m0_graph.json + corpus_small.jsonl，输出 m1_graph.json。
"""
import argparse
import copy
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[2]
sys.path.insert(0, str(ROS2_DIR))

from kg.error_rules import (  # noqa: E402
    match_error_symbols,
    match_packages,
    match_symptoms,
    symbol_kind,
)

DEFAULT_M0 = ROS2_DIR / "kg_data" / "m0_graph.json"
DEFAULT_SRC = ROS2_DIR / "corpus_small.jsonl"
DEFAULT_OUT = ROS2_DIR / "kg_data" / "m1_graph.json"


def _merge_props(target, props):
    for k, v in props.items():
        if v is not None:
            target[k] = v


def build_m1_graph(m0_graph, rows, build_id="m1-20261224"):
    nodes = {n["id"]: copy.deepcopy(n) for n in m0_graph["nodes"]}
    edges = {(e["type"], e["start"], e["end"]): copy.deepcopy(e) for e in m0_graph["edges"]}

    def add_node(label, node_id, props):
        if node_id not in nodes:
            nodes[node_id] = {"label": label, "id": node_id, "props": {}}
        _merge_props(nodes[node_id]["props"], props)

    def add_edge(rel_type, start, end, evidence=None, confidence=0.8):
        key = (rel_type, start, end)
        if key not in edges:
            edges[key] = {
                "type": rel_type,
                "start": start,
                "end": end,
                "props": {
                    "confidence": confidence,
                    "extractor": "rule",
                    "build_id": build_id,
                },
            }
        props = edges[key]["props"]
        if evidence:
            ev = set(props.get("evidence", []))
            ev.add(evidence)
            props["evidence"] = sorted(ev)

    pr_by_number = {
        n["props"]["number"]: n["id"]
        for n in m0_graph["nodes"]
        if n["label"] == "PullRequest" and n["props"].get("number") is not None
    }

    for row in rows:
        if row.get("doc_type") != "issue":
            continue
        issue_id = f"ent:issue:nav2:{row['source'].split('#')[1]}"
        chunk_id = row["id"]
        text = row.get("section", "") + "\n" + row.get("text", "")[:1200]

        for symptom in match_symptoms(text):
            sym_id = f"ent:symptom:ros2:{symptom}"
            add_node("Symptom", sym_id, {"name": symptom})
            add_edge("HAS_SYMPTOM", issue_id, sym_id, evidence=chunk_id, confidence=0.8)

        for pkg in match_packages(text):
            pkg_id = f"ent:pkg:ros2:{pkg}"
            add_node("Package", pkg_id, {"name": pkg, "ecosystem": "nav2"})
            add_edge("AFFECTS", issue_id, pkg_id, evidence=chunk_id, confidence=0.8)

        for symbol in match_error_symbols(row.get("text", "")):
            sym_id = f"ent:err:ros2:{symbol}"
            add_node("ErrorSymbol", sym_id, {"symbol": symbol, "kind": symbol_kind(symbol)})
            add_edge("REPORTED_IN", sym_id, issue_id, evidence=chunk_id, confidence=0.85)

        # 如果 issue 文本明确引用了 M0 中已有的 PR，则补 FIXES；当前小库通常为空
        for num in set(int(x) for x in re.findall(r"#(\d+)", row.get("text", ""))):
            pr_id = pr_by_number.get(num)
            if pr_id:
                add_edge("FIXES", pr_id, issue_id, evidence=chunk_id, confidence=0.7)

    node_list = list(nodes.values())
    edge_list = list(edges.values())
    return {
        "build_id": build_id,
        "schema_version": "0.2.0-m1",
        "scope": "version_change,error_diagnosis",
        "source": "m0_graph.json + corpus_small.jsonl",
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
    p.add_argument("--m0", default=str(DEFAULT_M0))
    p.add_argument("--src", default=str(DEFAULT_SRC))
    p.add_argument("--out", default=str(DEFAULT_OUT))
    p.add_argument("--build-id", default="m1-20261224")
    args = p.parse_args()

    with open(args.m0, encoding="utf-8") as f:
        m0 = json.load(f)
    with open(args.src, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]

    graph = build_m1_graph(m0, rows, args.build_id)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(graph, f, ensure_ascii=False, indent=2)

    print(f"M1 图谱：节点 {graph['stats']['nodes']}，边 {graph['stats']['edges']}")
    print("节点：", graph["stats"]["labels"])
    print("关系：", graph["stats"]["relationships"])
    print(f"输出 {out}")


if __name__ == "__main__":
    main()
