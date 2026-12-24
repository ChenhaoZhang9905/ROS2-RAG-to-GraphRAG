"""M2 config_howto 抽取规则的纯单元测试（不连接 Neo4j）。"""
import json
from pathlib import Path

from kg.build.extract_docs import build_m2_graph
from kg.doc_rules import match_nodes, match_parameters

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "ROS2_data"


def test_doc_rules():
    assert match_parameters("How to set use_sim_time?") == ["use_sim_time"]
    assert set(match_parameters("qos_overrides and frame_id")) == {"qos_overrides", "frame_id"}
    assert set(match_nodes("robot_state_publisher and parameter_blackboard")) == {
        "robot_state_publisher", "parameter_blackboard"
    }


def test_extract_m2_graph_contract():
    with (DATA / "kg_data" / "m1_graph.json").open(encoding="utf-8") as f:
        m1 = json.load(f)
    with (DATA / "corpus_small.jsonl").open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]

    graph = build_m2_graph(m1, rows, "test-build")
    assert graph["stats"]["nodes"] == 886
    assert graph["stats"]["edges"] == 724
    assert graph["stats"]["labels"]["DocSection"] == 190
    assert graph["stats"]["labels"]["Parameter"] == 6
    assert graph["stats"]["labels"]["Node"] == 4
    assert graph["stats"]["relationships"]["PART_OF"] == 235
    assert graph["stats"]["relationships"]["MENTIONS"] == 30
    assert graph["stats"]["relationships"]["HAS_PARAMETER"] == 4
