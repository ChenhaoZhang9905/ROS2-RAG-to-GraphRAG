"""M1 error_diagnosis 抽取规则的纯单元测试（不连接 Neo4j）。"""
import json
from pathlib import Path

from kg.build.extract_error import build_m1_graph
from kg.error_rules import match_error_symbols, match_packages, match_symptoms

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "ROS2_data"


def test_error_rules():
    assert match_symptoms("Lifecycle Manager change_state timeout") == ["timeout"]
    assert "deadlock" in match_symptoms("Dynamic Parameter deadlock")
    assert "nav2_mppi_controller" in match_packages("MPPI controller ignores parameter")
    assert "nav2_lifecycle_manager" in match_packages("Lifecycle Manager timeout")
    assert match_error_symbols("RCLCPP_ERROR and TF_OLD_DATA") == ["RCLCPP_ERROR", "TF_OLD_DATA"]


def test_extract_m1_graph_contract():
    with (DATA / "kg_data" / "m0_graph.json").open(encoding="utf-8") as f:
        m0 = json.load(f)
    with (DATA / "corpus_small.jsonl").open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]

    graph = build_m1_graph(m0, rows, "test-build")
    assert graph["stats"]["nodes"] == 451
    assert graph["stats"]["edges"] == 455
    assert graph["stats"]["labels"]["Symptom"] == 12
    assert graph["stats"]["labels"]["ErrorSymbol"] == 2
    assert graph["stats"]["relationships"]["HAS_SYMPTOM"] == 31
    assert graph["stats"]["relationships"]["AFFECTS"] == 31
    assert graph["stats"]["relationships"]["REPORTED_IN"] == 3
