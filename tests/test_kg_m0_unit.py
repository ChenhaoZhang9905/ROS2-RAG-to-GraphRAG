"""M0 图谱抽取与实体抽取的纯单元测试（不连接 Neo4j）。"""
import json
from pathlib import Path

from kg.build.extract_changelog import build_graph
from kg.retrieve.graph_retriever import VersionChangeRetriever

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "ROS2_data"


def test_extract_m0_graph_contract():
    with (DATA / "corpus_small.jsonl").open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]

    graph = build_graph(rows, "test-build")
    assert graph["stats"]["nodes"] == 423
    assert graph["stats"]["edges"] == 390
    assert graph["stats"]["labels"] == {
        "Chunk": 177, "Package": 9, "ReleaseVersion": 102,
        "PullRequest": 107, "Issue": 24, "Comment": 4,
    }
    assert graph["stats"]["relationships"] == {
        "HAS_RELEASE": 102, "HAS_EVIDENCE": 177,
        "INCLUDES_PR": 107, "ON": 4,
    }

    for edge in graph["edges"]:
        if edge["type"] in {"HAS_RELEASE", "INCLUDES_PR", "ON"}:
            assert edge["props"].get("evidence"), f"{edge['type']} 缺少证据"


class FakeClient:
    def run_read(self, query, params=None):
        if "MATCH (p:Package)" in query:
            return [{"name": "controller_interface"}, {"name": "controller_manager"}]
        return []


def test_version_entity_extraction():
    retriever = VersionChangeRetriever(FakeClient())
    entities = retriever.extract_entities("controller_interface 2.15.0 remove autodeclare parameters")
    assert entities["packages"] == ["controller_interface"]
    assert entities["versions"] == ["2.15.0"]
