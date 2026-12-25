"""kg_v2 三元组校验：从 extractions.jsonl 过滤域/值域不合法的关系，输出有效三元组。

实验性试点，不参与在线检索链路。
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[1]
sys.path.insert(0, str(ROS2_DIR))

from kg_v2.ontology import valid_pair  # noqa: E402

DEFAULT_DIR = ROS2_DIR / "kg_v2_data"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", default=str(DEFAULT_DIR))
    args = p.parse_args()
    d = Path(args.data_dir)
    raw = d / "extractions.jsonl"
    if not raw.exists():
        raise SystemExit(f"缺少 {raw}，先运行 offline_build.py")

    entities = {}
    valid, rejected = [], []
    for line in raw.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        for e in rec.get("entities", []):
            entities.setdefault(e["id"], e)
        for t in rec.get("triples", []):
            if valid_pair(t["subject_type"], t["predicate"], t["object_type"]):
                valid.append(t)
            else:
                rejected.append(t)

    seen = set()
    deduped = []
    for t in valid:
        key = (t["subject"], t["predicate"], t["object"], t["evidence_chunk"])
        if key not in seen:
            seen.add(key)
            deduped.append(t)

    with (d / "entities.jsonl").open("w", encoding="utf-8") as f:
        for e in entities.values():
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    with (d / "triples.jsonl").open("w", encoding="utf-8") as f:
        for t in deduped:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    with (d / "rejected_triples.jsonl").open("w", encoding="utf-8") as f:
        for t in rejected:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")

    stats = {
        "entities": len(entities),
        "valid_triples": len(deduped),
        "rejected_triples": len(rejected),
        "predicates_valid": dict(Counter(t["predicate"] for t in deduped)),
        "rejected_by_predicate": dict(Counter(t["predicate"] for t in rejected)),
        "rejected_pairs": dict(Counter(
            f"{t['subject_type']}-{t['predicate']}->{t['object_type']}" for t in rejected
        )),
    }
    (d / "validation_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
