"""图谱 + Milvus 向量混合检索验证（需要本地 Milvus + Neo4j + BGE-M3）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ROS2_data"))

from kg.retrieve.graph_facade import GraphRetriever  # noqa: E402
from retrieve_ros2 import ROS2Retriever, extract_symbols  # noqa: E402
from understanding import ROS2Pipeline  # noqa: E402

CASES = [
    ("Lifecycle Manager change_state timeout", "error_diagnosis", True),
    ("controller_interface 2.15.0 remove autodeclare parameters", "version_change", True),
    ("How to set use_sim_time?", "config_howto", True),
    ("How are parameters associated with nodes?", "concept_explain", False),
]


def main():
    retriever = ROS2Retriever(collection="ros2_small_v1")
    graph = GraphRetriever()
    pipeline = ROS2Pipeline(retriever, symbol_extractor=extract_symbols, graph_retriever=graph)
    failed = 0
    try:
        print("\n| 查询 | 意图 | 图谱事实/证据 | top1 渠道 | top1 rrf | 耗时ms | 结果 |")
        print("| --- | --- | --- | --- | ---: | ---: | --- |")
        for query, exp_intent, expect_graph in CASES:
            res = pipeline.retrieve(query, top_k=3)
            g = res["graph"] or {}
            facts = len(g.get("facts", []))
            evidence = len(g.get("evidence", []))
            top = res["results"][0] if res["results"] else {}
            channels = top.get("channels", [])
            intent = res["understanding"]["intent"]["intent"]
            ok = intent == exp_intent and res["results"]
            if expect_graph:
                ok = ok and facts > 0 and evidence > 0 and any("graph" in r.get("channels", []) for r in res["results"])
            else:
                ok = ok and facts == 0 and evidence == 0
            if not ok:
                failed += 1
            print(f"| {query[:44]} | {intent} | {facts}/{evidence} | {'+'.join(channels) or '-'} | "
                  f"{top.get('rrf_score', 0):.4f} | {res['elapsed_ms']} | {'PASS' if ok else 'FAIL'} |")
    finally:
        graph.close()

    print(f"\n混合检索用例：{len(CASES) - failed}/{len(CASES)} 通过")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
