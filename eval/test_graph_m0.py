"""M0 图谱验证：version_change 垂直切片（需要本地 Neo4j 已导入 m0_graph.json）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ROS2_data"))

from kg.retrieve.graph_retriever import VersionChangeRetriever  # noqa: E402
from kg.store.neo4j_client import Neo4jClient  # noqa: E402

CASES = [
    ("controller_interface 2.15.0 remove autodeclare parameters", "controller_interface", "2.15.0", {757}),
    ("controller_interface 6.0.0 async thread properties parameters", "controller_interface", "6.0.0", {2613}),
    ("controller_manager 6.11.0 PR", "controller_manager", "6.11.0", {3619}),
    ("tf2 0.46.4 memory leak", "tf2", "0.46.4", {982}),
    ("controller_manager 6.5.0", "controller_manager", "6.5.0", {3136, 3107}),
    ("diff_drive_controller 6.9.0", "diff_drive_controller", "6.9.0", {2546}),
]


def main():
    client = Neo4jClient()
    failed = 0
    try:
        client.verify_connectivity()
        stats = client.stats()
        print("图谱统计：", stats)
        retriever = VersionChangeRetriever(client)

        print("\n| 查询 | 包 | 版本 | 命中 PR | 证据数 | 耗时ms | 结果 |")
        print("| --- | --- | --- | --- | ---: | ---: | --- |")
        for query, exp_pkg, exp_ver, exp_prs in CASES:
            res = retriever.retrieve(query)
            fact = next(
                (f for f in res["facts"] if f["package"] == exp_pkg and f["version"] == exp_ver),
                None,
            )
            prs = {p["number"] for p in (fact or {}).get("prs", [])}
            ok = fact is not None and exp_prs <= prs and bool(fact.get("evidence"))
            if not ok:
                failed += 1
            print(f"| {query[:46]} | {exp_pkg} | {exp_ver} | {sorted(prs)} | "
                  f"{len((fact or {}).get('evidence', []))} | {res['elapsed_ms']} | "
                  f"{'PASS' if ok else 'FAIL'} |")
    finally:
        client.close()

    print(f"\nM0 用例：{len(CASES) - failed}/{len(CASES)} 通过")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
