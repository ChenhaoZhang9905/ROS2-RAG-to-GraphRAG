"""意图识别与问题改写的纯单元测试（不加载模型、不连接 Milvus）。"""
import pytest

from understanding import IntentClassifier, QueryRewriter
from retrieve_ros2 import extract_symbols

CASES = [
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


@pytest.fixture(scope="module")
def classifier():
    return IntentClassifier()


@pytest.fixture(scope="module")
def rewriter():
    return QueryRewriter(enable_llm=False)


@pytest.mark.parametrize("query,expected_intent,expected_strategy", CASES)
def test_intent_and_strategy(classifier, rewriter, query, expected_intent, expected_strategy):
    intent = classifier.classify(query, symbols=extract_symbols(query))
    rewrite = rewriter.rewrite(query, intent)
    assert intent.intent == expected_intent
    assert rewrite.strategy == expected_strategy


def test_subquery_split(classifier, rewriter):
    query = "对比 humble 和 jazzy 的区别"
    intent = classifier.classify(query)
    rewrite = rewriter.rewrite(query, intent)
    assert rewrite.strategy == "subquery"
    assert rewrite.queries == ["humble", "jazzy"]


def test_backtracking_simplify(classifier, rewriter):
    query = "请问能不能解释一下什么是 DDS 的 QoS 机制？"
    intent = classifier.classify(query)
    rewrite = rewriter.rewrite(query, intent)
    assert rewrite.strategy == "backtracking"
    assert rewrite.queries == ["什么是 DDS 的 QoS 机制"]


def test_error_and_version_are_not_rewritten(classifier, rewriter):
    for query in [
        "TF_OLD_DATA error in controller_server",
        "controller_interface 2.15.0 remove autodeclare parameters",
    ]:
        intent = classifier.classify(query, symbols=extract_symbols(query))
        rewrite = rewriter.rewrite(query, intent)
        assert rewrite.strategy == "direct"
        assert rewrite.queries == [query]


def test_auto_distro_fields(classifier):
    intent = classifier.classify("controller_server 的 use_sim_time 参数在 jazzy 被移除了吗？")
    assert intent.intent == "version_change"
    assert intent.distros == ["jazzy"]
