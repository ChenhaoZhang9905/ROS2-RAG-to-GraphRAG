"""ROS2Pipeline 的编排单元测试（使用假 retriever，不加载模型、不连接 Milvus）。"""
from understanding import ROS2Pipeline
from retrieve_ros2 import extract_symbols


class FakeRetriever:
    def __init__(self):
        self.calls = []

    def search(self, query, top_k=5, distro=None, doc_types=None, issue_state=None,
               include_changelog=True, rerank=False, symbol_boost=0.25):
        self.calls.append({"query": query, "distro": distro, "top_k": top_k})
        hits = [
            {
                "record_id": f"hit:{query}:1",
                "text": f"text for {query}",
                "source": f"source/{query}.rst",
                "doc_type": "docs",
                "distros": [distro] if distro else [],
                "section": "section",
                "issue_state": None,
                "url": None,
                "theme": None,
                "version": None,
                "pr_number": None,
                "score": 0.5,
                "final_score": 0.5,
                "symbol_hits": 0,
            }
        ]
        return {
            "query": query,
            "symbols": [],
            "filters": {"expr": f"distro={distro}"},
            "elapsed_ms": 1,
            "results": hits,
        }

    @staticmethod
    def build_expr(distro=None, doc_types=None, issue_state=None, include_changelog=True):
        return f"distro={distro}"


def test_auto_distro_for_single_distro_query():
    retriever = FakeRetriever()
    pipeline = ROS2Pipeline(retriever, symbol_extractor=extract_symbols)
    res = pipeline.retrieve("controller_server 的 use_sim_time 参数在 jazzy 被移除了吗？", top_k=3)
    u = res["understanding"]
    assert u["intent"]["intent"] == "version_change"
    assert u["effective_distro"] == "jazzy"
    assert u["auto_distro"] is True
    assert retriever.calls[0]["distro"] == "jazzy"


def test_subquery_calls_retriever_twice():
    retriever = FakeRetriever()
    pipeline = ROS2Pipeline(retriever, symbol_extractor=extract_symbols)
    res = pipeline.retrieve("对比 humble 和 jazzy 的区别", top_k=3)
    u = res["understanding"]
    assert u["rewrite"]["strategy"] == "subquery"
    assert u["rewrite"]["queries"] == ["humble", "jazzy"]
    assert [c["query"] for c in retriever.calls] == ["humble", "jazzy"]
    assert len(res["results"]) == 2


def test_unknown_intent_still_returns_result_shape():
    retriever = FakeRetriever()
    pipeline = ROS2Pipeline(retriever, symbol_extractor=extract_symbols)
    res = pipeline.retrieve("今天天气怎么样", top_k=3)
    assert res["understanding"]["intent"]["intent"] == "unknown"
    assert res["understanding"]["rewrite"]["strategy"] == "direct"
    assert "results" in res and "filters" in res
