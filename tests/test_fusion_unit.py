"""RRF 融合的纯单元测试（不连接 Milvus / Neo4j）。"""
from kg.retrieve.fusion import rrf_fuse


def _vector_hit(rid, score=0.8):
    return {
        "record_id": rid,
        "text": f"text-{rid}",
        "source": f"source-{rid}.rst",
        "doc_type": "docs",
        "distros": [],
        "section": "section",
        "issue_state": None,
        "url": None,
        "theme": None,
        "version": None,
        "pr_number": None,
        "score": score,
        "final_score": score,
        "symbol_hits": 0,
    }


def test_rrf_boosts_both_channels_and_keeps_graph_only():
    vector_hits = [_vector_hit("a", 0.8), _vector_hit("c", 0.7)]
    graph_evidence = [
        {"chunk_id": "a", "fact_rank": 1, "fact": {"type": "issue", "number": 1}},
        {"chunk_id": "b", "fact_rank": 2, "fact": {"type": "issue", "number": 2}},
        {"chunk_id": "b", "fact_rank": 2, "fact": {"type": "issue", "number": 2}},
    ]
    chunks = {
        "b": {
            "text": "graph only text",
            "source": "issue-b",
            "doc_type": "issue",
            "distros": [],
            "section": "issue title",
        }
    }
    out = rrf_fuse(vector_hits, graph_evidence, lambda rid: chunks.get(rid), top_k=5)
    by_id = {h["record_id"]: h for h in out}
    assert set(by_id) == {"a", "b", "c"}
    assert set(by_id["a"]["channels"]) == {"vector", "graph"}
    assert by_id["a"]["rrf_score"] > by_id["c"]["rrf_score"]
    assert by_id["b"]["channels"] == ["graph"]
    assert by_id["b"]["text"] == "graph only text"
    assert len(by_id["b"]["graph_facts"]) == 1
    assert by_id["c"]["channels"] == ["vector"]


def test_rrf_top_k_limit():
    vector_hits = [_vector_hit(str(i)) for i in range(10)]
    out = rrf_fuse(vector_hits, [], None, top_k=3)
    assert len(out) == 3
