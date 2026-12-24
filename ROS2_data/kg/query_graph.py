"""M0/M1 图谱查询 CLI：version_change / error_diagnosis 模板查询 + 证据回查语料。"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[1]
sys.path.insert(0, str(ROS2_DIR))

from kg.retrieve.config_retriever import ConfigHowToRetriever  # noqa: E402
from kg.retrieve.error_retriever import ErrorDiagnosisRetriever  # noqa: E402
from kg.retrieve.graph_retriever import VersionChangeRetriever  # noqa: E402
from kg.store.neo4j_client import Neo4jClient  # noqa: E402
from retrieve_ros2 import extract_symbols  # noqa: E402
from understanding import IntentClassifier  # noqa: E402

CORPUS = ROS2_DIR / "corpus_small.jsonl"


def load_chunks():
    with open(CORPUS, encoding="utf-8") as f:
        return {r["id"]: r for r in (json.loads(line) for line in f if line.strip())}


def print_version_result(result, chunks):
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


def print_error_result(result, chunks):
    print(f"\n查询：{result['query']}")
    print(f"意图：{result['intent']}　实体：{result['entities']}")
    facts = result["facts"]
    print(f"结果：{len(facts)} 条　耗时：{result['elapsed_ms']} ms")
    for i, fact in enumerate(facts, 1):
        print(f"\n  [{i}] issue #{fact['number']} [{fact.get('state')}] {fact.get('title')}")
        print(f"      症状：{fact['symptoms'] or '-'}　包：{fact['packages'] or '-'}")
        print(f"      匹配：{fact.get('matched')}　评论：{len(fact['comments'])} 条")
        for cm in fact["comments"][:2]:
            print(f"      评论：{cm.get('id')}")
        for ev in fact["evidence"][:2]:
            row = chunks.get(ev)
            text = (row or {}).get("text", "")[:180].replace("\n", " ")
            print(f"      证据：{ev}\n        {text}")


def print_config_result(result, chunks):
    print(f"\n查询：{result['query']}")
    print(f"意图：{result['intent']}　实体：{result['entities']}")
    facts = result["facts"]
    print(f"结果：{len(facts)} 条　耗时：{result['elapsed_ms']} ms")
    for i, fact in enumerate(facts, 1):
        print(f"\n  [{i}] {fact['source']} | {fact['section'][:90]}")
        print(f"      参数：{fact['parameters'] or '-'}　节点：{fact['nodes'] or '-'}　"
              f"匹配：{fact.get('matched')}　distros：{fact.get('distros') or '-'}")
        for ev in fact["evidence"][:2]:
            row = chunks.get(ev)
            text = (row or {}).get("text", "")[:180].replace("\n", " ")
            print(f"      证据：{ev}\n        {text}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--query", required=True)
    p.add_argument("--intent", default="auto",
                   choices=["auto", "version_change", "error_diagnosis", "config_howto"])
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p.add_argument("--stats", action="store_true")
    args = p.parse_args()

    intent = args.intent
    if intent == "auto":
        intent = IntentClassifier().classify(args.query, symbols=extract_symbols(args.query)).intent

    client = Neo4jClient()
    try:
        client.verify_connectivity()
        if args.stats:
            print(json.dumps(client.stats(), ensure_ascii=False, indent=2))

        if intent == "version_change":
            result = VersionChangeRetriever(client).retrieve(args.query, limit=args.limit)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print_version_result(result, load_chunks())
        elif intent == "error_diagnosis":
            result = ErrorDiagnosisRetriever(client).retrieve(args.query, limit=args.limit)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print_error_result(result, load_chunks())
        elif intent == "config_howto":
            result = ConfigHowToRetriever(client).retrieve(args.query, limit=args.limit)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print_config_result(result, load_chunks())
        else:
            print(f"当前图谱 M0/M1/M2 仅支持 version_change / error_diagnosis / config_howto，识别为：{intent}")
    finally:
        client.close()


if __name__ == "__main__":
    main()
