"""M0 图谱查询 CLI：version_change 模板查询 + 证据回查语料。"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[1]
sys.path.insert(0, str(ROS2_DIR))

from kg.retrieve.graph_retriever import VersionChangeRetriever  # noqa: E402
from kg.store.neo4j_client import Neo4jClient  # noqa: E402

CORPUS = ROS2_DIR / "corpus_small.jsonl"


def load_chunks():
    with open(CORPUS, encoding="utf-8") as f:
        return {r["id"]: r for r in (json.loads(line) for line in f if line.strip())}


def print_result(result, chunks):
    print(f"\n查询：{result['query']}")
    print(f"意图：{result['intent']}　实体：{result['entities']}")
    facts = result["facts"]
    print(f"结果：{len(facts)} 条　耗时：{result['elapsed_ms']} ms")
    for i, fact in enumerate(facts, 1):
        print(f"\n  [{i}] {fact['package']} {fact['version']}（{fact.get('released_at') or '-'}）")
        if not fact["prs"]:
            print("      PR：（无）")
        for pr in fact["prs"]:
            print(f"      PR #{pr.get('number')}: {(pr.get('title') or '')[:160]}")
        for ev in fact["evidence"][:2]:
            row = chunks.get(ev)
            text = (row or {}).get("text", "")[:180].replace("\n", " ")
            print(f"      证据：{ev}\n        {text}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--query", required=True)
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p.add_argument("--stats", action="store_true")
    args = p.parse_args()

    client = Neo4jClient()
    try:
        client.verify_connectivity()
        if args.stats:
            print(json.dumps(client.stats(), ensure_ascii=False, indent=2))
        retriever = VersionChangeRetriever(client)
        result = retriever.retrieve(args.query, limit=args.limit)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print_result(result, load_chunks())
    finally:
        client.close()


if __name__ == "__main__":
    main()
