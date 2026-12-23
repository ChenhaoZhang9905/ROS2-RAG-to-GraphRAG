"""语料与问题集的数据契约测试（不加载模型、不连接 Milvus）。"""
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "ROS2_data"
EVAL = ROOT / "eval"


def load_jsonl(name):
    with (DATA / name).open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_small_corpus_contract():
    rows = load_jsonl("corpus_small.jsonl")
    assert len(rows) == 412
    counts = Counter(r["doc_type"] for r in rows)
    assert counts == {"docs": 235, "changelog": 149, "issue": 24, "comment": 4}

    docs = [r for r in rows if r["doc_type"] == "docs"]
    assert all(r.get("distros") for r in docs), "docs 的 distros 必须非空，否则发行版过滤失效"
    assert len({r["id"] for r in rows}) == len(rows), "语料 ID 必须唯一"


def test_slim_corpus_contract():
    rows = load_jsonl("corpus_slim.jsonl")
    assert len(rows) == 14268
    counts = Counter(r["doc_type"] for r in rows)
    assert counts == {"docs": 11311, "issue": 2159, "comment": 798}

    docs = [r for r in rows if r["doc_type"] == "docs"]
    assert all(r.get("distros") for r in docs), "slim docs 的 distros 必须非空"
    assert len({r["id"] for r in rows}) == len(rows), "slim 语料 ID 必须唯一"


def test_full_corpus_contract():
    rows = load_jsonl("corpus.jsonl")
    assert len(rows) == 27214
    assert len({r["id"] for r in rows}) == len(rows), "全量语料 ID 必须唯一"


def test_questions_file_contract():
    with (EVAL / "questions_small.json").open(encoding="utf-8") as f:
        questions = json.load(f)
    assert len(questions) == 13
    for q in questions:
        assert {"q", "gold", "type", "expect"} <= set(q.keys())
        assert q["expect"] in {"answer", "gap", "unknown"}
