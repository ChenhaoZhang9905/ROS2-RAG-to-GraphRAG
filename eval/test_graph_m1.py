"""M1 图谱验证：error_diagnosis 垂直切片（需要本地 Neo4j 已导入 m1_graph.json）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ROS2_data"))

from kg.retrieve.error_retriever import ErrorDiagnosisRetriever  # noqa: E402
from kg.store.neo4j_client import Neo4jClient  # noqa: E402

CASES = [
    ("Lifecycle Manager change_state timeout", 6556, "timeout", "nav2_lifecycle_manager", True),
    ("Dynamic Parameter deadlock", 5850, "deadlock", "nav2_amcl", False),
    ("MPPI controller ignores publish_optimal_trajectory parameter", 5801,
     "parameter_ignored", "nav2_mppi_controller", False),
    ("costmap parameter lock-order inversion", 6461, "lock_order_inversion", "nav2_costmap_2d", False),
    ("High CPU usage bond heartbeat", 5784, "high_cpu_usage", "nav2_util", False),
    ("segfault on shutdown lifecycle manager", 6690, "crash", "nav2_lifecycle_manager", False),
]


def main():
    client = Neo4jClient()
    failed = 0
    try:
        client.verify_connectivity()
        print("图谱统计：", client.stats())
        retriever = ErrorDiagnosisRetriever(client)

        print("\n| 查询 | top1 issue | 症状 | 包 | 评论 | 耗时ms | 结果 |")
        print("| --- | ---: | --- | --- | ---: | ---: | --- |")
        for query, exp_issue, exp_symptom, exp_pkg, expect_comments in CASES:
            res = retriever.retrieve(query)
            top = res["facts"][0] if res["facts"] else None
            ok = bool(
                top
                and top["number"] == exp_issue
                and exp_symptom in top["symptoms"]
                and exp_pkg in top["packages"]
                and (len(top["comments"]) > 0 or not expect_comments)
            )
            if not ok:
                failed += 1
            print(f"| {query[:46]} | {top['number'] if top else '-'} | "
                  f"{','.join(top['symptoms']) if top else '-'} | "
                  f"{','.join(top['packages']) if top else '-'} | "
                  f"{len(top['comments']) if top else 0} | {res['elapsed_ms']} | "
                  f"{'PASS' if ok else 'FAIL'} |")

        gap = retriever.retrieve("TF_OLD_DATA error")
        gap_ok = len(gap["facts"]) == 0
        print(f"\n已知缺口 TF_OLD_DATA：返回 {len(gap['facts'])} 条（期望 0）-> {'PASS' if gap_ok else 'FAIL'}")
        if not gap_ok:
            failed += 1
    finally:
        client.close()

    print(f"\nM1 用例：{len(CASES) + 1 - failed}/{len(CASES) + 1} 通过")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
