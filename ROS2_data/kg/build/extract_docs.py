"""M2 规则抽取：在 M1 图谱上增加 config_howto 的 docs 节点与边。

不调用 LLM。输入 m1_graph.json + corpus_small.jsonl，输出 m2_graph.json。
"""
import argparse
import copy
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[2]
sys.path.insert(0, str(ROS2_DIR))

from kg.doc_rules import match_nodes, match_parameters, match_plugins  # noqa: E402

DEFAULT_M1 = ROS2_DIR / "kg_data" / "m1_graph.json"
DEFAULT_SRC = ROS2_DIR / "corpus_small.jsonl"
DEFAULT_OUT = ROS2_DIR / "kg_data" / "m2_graph.json"


def _section_id(source, section):
    raw = f"{source}|{section}".encode("utf-8")
    return "docsec:" + hashlib.sha1(raw).hexdigest()[:12]


def _merge_props(target, props):
    for k, v in props.items():
        if v is not None:
            target[k] = v


def build_m2_graph(m1_graph, rows, build_id="m2-20261224"):
    nodes = {n["id"]: copy.deepcopy(n) for n in m1_graph["nodes"]}
    edges = {(e["type"], e["start"], e["end"]): copy.deepcopy(e) for e in m1_graph["edges"]}

    def add_node(label, node_id, props):
        if node_id not in nodes:
            nodes[node_id] = {"label": label, "id": node_id, "props": {}}
        _merge_props(nodes[node_id]["props"], props)

    def add_edge(rel_type, start, end, evidence=None, confidence=0.85):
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

    for row in rows:
        if row.get("doc_type") != "docs":
            continue
        chunk_id = row["id"]
        source = row.get("source")
        section = row.get("section") or ""
        section_id = _section_id(source, section)
        distros = row.get("distros") or []

        add_node("DocSection", section_id, {
            "source": source,
            "section": section,
            "doc_type": "docs",
            "distros": distros,
        })
        add_node("Chunk", chunk_id, {
            "source": source,
            "section": section,
            "doc_type": "docs",
            "chunk_index": row.get("chunk_index", 0),
            "text_hash": hashlib.sha1(row.get("text", "").encode("utf-8")).hexdigest()[:16],
            "distros": distros,
        })
        add_edge("PART_OF", chunk_id, section_id, confidence=0.95)

        text = row.get("text", "")
        params = match_parameters(text)
        ents = match_nodes(text)
        plugins = match_plugins(text)

        for name in params:
            pid = f"ent:param:ros2:{name}"
            add_node("Parameter", pid, {"name": name, "kind": "ros_parameter"})
            add_edge("MENTIONS", section_id, pid, evidence=chunk_id, confidence=0.85)

        for name in ents:
            nid = f"ent:node:ros2:{name}"
            add_node("Node", nid, {"name": name})
            add_edge("MENTIONS", section_id, nid, evidence=chunk_id, confidence=0.85)

        for name in plugins:
            plid = f"ent:plugin:ros2:{name}"
            add_node("Plugin", plid, {"name": name})
            add_edge("MENTIONS", section_id, plid, evidence=chunk_id, confidence=0.85)

        for node_name in ents:
            for param_name in params:
                add_edge(
                    "HAS_PARAMETER",
                    f"ent:node:ros2:{node_name}",
                    f"ent:param:ros2:{param_name}",
                    evidence=chunk_id,
                    confidence=0.75,
                )

    node_list = list(nodes.values())
    edge_list = list(edges.values())
    return {
        "build_id": build_id,
        "schema_version": "0.3.0-m2",
        "scope": "version_change,error_diagnosis,config_howto",
        "source": "m1_graph.json + corpus_small.jsonl",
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
    p.add_argument("--m1", default=str(DEFAULT_M1))
    p.add_argument("--src", default=str(DEFAULT_SRC))
    p.add_argument("--out", default=str(DEFAULT_OUT))
    p.add_argument("--build-id", default="m2-20261224")
    args = p.parse_args()

    with open(args.m1, encoding="utf-8") as f:
        m1 = json.load(f)
    with open(args.src, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]

    graph = build_m2_graph(m1, rows, args.build_id)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(graph, f, ensure_ascii=False, indent=2)

    print(f"M2 图谱：节点 {graph['stats']['nodes']}，边 {graph['stats']['edges']}")
    print("节点：", graph["stats"]["labels"])
    print("关系：", graph["stats"]["relationships"])
    print(f"输出 {out}")


if __name__ == "__main__":
    main()
