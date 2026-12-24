"""M2 图谱验证：config_howto 垂直切片（需要本地 Neo4j 已导入 m2_graph.json）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ROS2_data"))

from kg.retrieve.config_retriever import ConfigHowToRetriever  # noqa: E402
from kg.store.neo4j_client import Neo4jClient  # noqa: E402


def main():
    client = Neo4jClient()
    failed = 0
    try:
        client.verify_connectivity()
        print("图谱统计：", client.stats())
        retriever = ConfigHowToRetriever(client)

        cases = [
            ("How to set use_sim_time?", "Using-ros2-param.rst", "use_sim_time", None),
            ("How to configure qos_overrides?", "Node-arguments.rst", "qos_overrides", None),
            ("How to configure robot_state_publisher?", "Release-Humble-Hawksbill.rst", None, "robot_state_publisher"),
            ("How to use ros2 param?", "Using-ros2-param.rst", None, None),
        ]
        print("\n| 查询 | 结果数 | 命中来源 | 耗时ms | 结果 |")
        print("| --- | ---: | --- | ---: | --- |")
        for query, exp_source, exp_param, exp_node in cases:
            res = retriever.retrieve(query)
            facts = res["facts"]
            source_ok = any(exp_source in (f["source"] or "") for f in facts)
            param_ok = exp_param is None or any(exp_param in f["parameters"] for f in facts)
            node_ok = exp_node is None or any(exp_node in f["nodes"] for f in facts)
            ok = bool(facts) and source_ok and param_ok and node_ok
            if not ok:
                failed += 1
            top_src = (facts[0]["source"] if facts else "-").split("/")[-1]
            print(f"| {query[:42]} | {len(facts)} | {top_src} | {res['elapsed_ms']} | "
                  f"{'PASS' if ok else 'FAIL'} |")

        gap = retriever.retrieve("How to configure planner plugin?")
        nav2_hit = any("nav2" in (f["source"] or "").lower() for f in gap["facts"])
        print(f"\n已知缺口（Nav2 planner 插件文档）：返回 {len(gap['facts'])} 条，"
              f"是否含 nav2 文档：{nav2_hit}（期望 False，当前小库无 Nav2 docs）")
    finally:
        client.close()

    print(f"\nM2 用例：{len(cases) - failed}/{len(cases)} 通过")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
