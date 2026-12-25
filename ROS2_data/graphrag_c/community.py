"""GraphRAG C 第二步：构图、Louvain 社区检测、LLM 社区摘要。

实验性试点，不参与在线检索链路。
"""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import networkx as nx

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[1]
sys.path.insert(0, str(ROS2_DIR))

from graphrag_c.llm import LLM  # noqa: E402

DEFAULT_EXTRACTIONS = ROS2_DIR / "graphrag_c_data" / "extractions.jsonl"
DEFAULT_OUT = ROS2_DIR / "graphrag_c_data" / "communities.json"

SUMMARY_PROMPT = """下面是一个 ROS 2 知识图谱社区，包含实体和关系。请用 2-4 句中文总结这个社区的主题、关键实体和主要关系，不要编造。
只输出 JSON：{{"title":"简短标题","summary":"总结","key_entities":["实体名"]}}
实体：
{entities}
关系：
{relations}
"""


def load_graph(path):
    entities = {}
    relations = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        for e in d.get("entities", []):
            entities[e["id"]] = e
        relations.extend(d.get("relations", []))
    G = nx.Graph()
    for eid, e in entities.items():
        G.add_node(eid, name=e.get("name", eid), type=e.get("type", "Other"))
    for r in relations:
        s, t = r.get("source"), r.get("target")
        if s in G and t in G and s != t:
            if G.has_edge(s, t):
                G[s][t]["weight"] += 1
            else:
                G.add_edge(s, t, weight=1)
    return G, entities, relations


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--extractions", default=str(DEFAULT_EXTRACTIONS))
    p.add_argument("--out", default=str(DEFAULT_OUT))
    p.add_argument("--max-communities", type=int, default=20)
    p.add_argument("--min-size", type=int, default=3)
    args = p.parse_args()

    G, entities, relations = load_graph(args.extractions)
    communities = nx.algorithms.community.louvain_communities(G, seed=42, weight="weight")
    communities = sorted(communities, key=len, reverse=True)

    # 按节点对索引关系，便于取社区内部边
    rel_by_pair = {}
    for r in relations:
        rel_by_pair.setdefault(frozenset((r["source"], r["target"])), []).append(r)

    selected = [c for c in communities if len(c) >= args.min_size][: args.max_communities]
    llm = LLM()
    summarized = []
    for idx, comm in enumerate(selected, 1):
        names = [G.nodes[n]["name"] for n in comm]
        ents_text = "\n".join(
            f"- {G.nodes[n]['name']} ({G.nodes[n]['type']})" for n in list(comm)[:30]
        )
        internal = []
        for u, v in G.subgraph(comm).edges():
            for r in rel_by_pair.get(frozenset((u, v)), []):
                internal.append(f"- {G.nodes[u]['name']} -[{r['type']}]-> {G.nodes[v]['name']} (证据 {r['evidence_chunk']})")
        internal = internal[:30]
        rel_text = "\n".join(internal) or "-"
        t0 = time.time()
        try:
            data = llm.chat_json(
                SUMMARY_PROMPT.format(entities=ents_text, relations=rel_text),
                system="你是严谨的 ROS 2 知识图谱社区摘要助手，只输出合法 JSON。",
                max_tokens=500, temperature=0,
            )
        except Exception as e:  # noqa: BLE001
            data = {"title": f"社区 {idx}", "summary": f"摘要失败：{e}", "key_entities": names[:5]}
        evidence = sorted({r["evidence_chunk"] for u, v in G.subgraph(comm).edges()
                           for r in rel_by_pair.get(frozenset((u, v)), [])})
        summarized.append({
            "id": f"C{idx:02d}",
            "size": len(comm),
            "title": data.get("title") or f"社区 {idx}",
            "summary": data.get("summary") or "",
            "key_entities": data.get("key_entities") or names[:5],
            "entities": [{"name": G.nodes[n]["name"], "type": G.nodes[n]["type"]} for n in list(comm)[:30]],
            "evidence_chunks": evidence,
        })
        print(f"community {idx}/{len(selected)} size={len(comm)} {time.time() - t0:.1f}s | {summarized[-1]['title']}")

    payload = {
        "stats": {
            "nodes": G.number_of_nodes(),
            "edges": G.number_of_edges(),
            "components": nx.number_connected_components(G),
            "communities_total": len(communities),
            "communities_summarized": len(summarized),
            "modularity": round(nx.algorithms.community.modularity(G, communities, weight="weight"), 3),
        },
        "llm": llm.stats(),
        "communities": summarized,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("stats:", json.dumps(payload["stats"], ensure_ascii=False))
    print("LLM:", json.dumps(payload["llm"], ensure_ascii=False))
    print("saved:", out)


if __name__ == "__main__":
    main()
