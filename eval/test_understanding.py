"""意图识别 + 问题改写测试（不写 Milvus）。

覆盖：
1. 规则意图分类：六类意图 + unknown
2. 改写策略：direct / subquery / backtracking
3. 与 ros2_small_v1 的真实检索集成
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROS2_DIR = os.path.join(ROOT, "ROS2_data")
sys.path.insert(0, ROS2_DIR)

from understanding import IntentClassifier, QueryRewriter, ROS2Pipeline  # noqa: E402
from retrieve_ros2 import ROS2Retriever, extract_symbols  # noqa: E402

UNIT_CASES = [
    ("TF_OLD_DATA error in controller_server", "error_diagnosis", "direct"),
    ("controller_interface 2.15.0 remove autodeclare parameters", "version_change", "direct"),
    ("controller_server 的 use_sim_time 参数在 jazzy 被移除了吗？", "version_change", "direct"),
    ("How are parameters associated with nodes?", "concept_explain", "direct"),
    ("How to configure planner plugin", "config_howto", "direct"),
    ("Nav2 依赖哪些包？", "dependency_impact", "direct"),
    ("对比 humble 和 jazzy 的区别", "concept_explain", "subquery"),
    ("请问能不能解释一下什么是 DDS 的 QoS 机制？", "concept_explain", "backtracking"),
    ("What is a lifecycle node?", "concept_explain", "direct"),
    ("lifecycle node", "concept_explain", "direct"),
    ("MPPI controller ignores publish_optimal_trajectory parameter", "error_diagnosis", "direct"),
    ("Smac Planner reverse_penalty parameter", "config_howto", "direct"),
    ("今天天气怎么样", "unknown", "direct"),
]

INTEGRATION_CASES = [
    ("How are parameters associated with nodes?", "concept_explain", "direct"),
    ("controller_interface 2.15.0 remove autodeclare parameters", "version_change", "direct"),
    ("MPPI controller ignores publish_optimal_trajectory parameter", "error_diagnosis", "direct"),
    ("controller_server 的 use_sim_time 参数在 jazzy 被移除了吗？", "version_change", "direct"),
    ("对比 humble 和 jazzy 的区别", "concept_explain", "subquery"),
    ("请问能不能解释一下什么是 DDS 的 QoS 机制？", "concept_explain", "backtracking"),
    ("今天天气怎么样", "unknown", "direct"),
]


def main():
    clf = IntentClassifier()
    rw = QueryRewriter(enable_llm=False)

    print("== 单元测试：意图分类 + 改写策略 ==")
    failed = 0
    for query, exp_intent, exp_strategy in UNIT_CASES:
        it = clf.classify(query, symbols=extract_symbols(query))
        r = rw.rewrite(query, it)
        ok = it.intent == exp_intent and r.strategy == exp_strategy
        if not ok:
            failed += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {query}")
        print(f"       intent={it.intent} ({it.confidence}) strategy={r.strategy} queries={r.queries}")

    print(f"\n单元测试：{len(UNIT_CASES) - failed}/{len(UNIT_CASES)} 通过")

    print("\n加载 ros2_small_v1（BGE-M3）...")
    retriever = ROS2Retriever(collection="ros2_small_v1")
    pipeline = ROS2Pipeline(retriever, symbol_extractor=extract_symbols, enable_llm_rewrite=False)

    print("\n== 集成测试：意图识别 -> 问题改写 -> 向量检索 ==")
    print("| 查询 | 意图 | 策略 | 改写 | 自动发行版 | 结果 | top1 来源 | 耗时ms |")
    print("| --- | --- | --- | --- | --- | ---: | --- | ---: |")
    for query, exp_intent, exp_strategy in INTEGRATION_CASES:
        res = pipeline.retrieve(query, top_k=3)
        u = res["understanding"]
        top = res["results"][0]["source"] if res["results"] else "-"
        print(f"| {query[:42]} | {u['intent']['intent']} | {u['rewrite']['strategy']} | "
              f"{u['rewrite']['queries']} | {u['effective_distro'] or '-'} | {len(res['results'])} | "
              f"{top[:38]} | {res['elapsed_ms']} |")
        if u["intent"]["intent"] != exp_intent or u["rewrite"]["strategy"] != exp_strategy:
            print(f"  [FAIL] 期望 {exp_intent}/{exp_strategy}")

    print(f"\n集成测试完成；单元失败数：{failed}")


if __name__ == "__main__":
    main()
