"""B0 纯向量 / B1 纯图谱 / B2 混合检索 对比评测。

用法：
    python eval/eval_hybrid.py --gold eval/gold_graph.json --collection ros2_small_v1 --topk 10
需要本地 Milvus + Neo4j + BGE-M3。
"""
import argparse
import json
import math
import random
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ROS2_data"))

from kg.retrieve.fusion import rrf_fuse  # noqa: E402
from kg.retrieve.graph_facade import GraphRetriever  # noqa: E402
from retrieve_ros2 import ROS2Retriever, extract_symbols  # noqa: E402
from understanding import IntentClassifier, ROS2Pipeline  # noqa: E402

GOLD_DEFAULT = ROOT / "eval" / "gold_graph.json"
OUT_DEFAULT = ROOT / "eval" / "hybrid_results.json"
REPORT_DEFAULT = ROOT / "eval" / "hybrid_report.md"


def percentile(values, p):
    if not values:
        return 0.0
    s = sorted(values)
    idx = max(0, min(len(s) - 1, int(math.ceil(p * len(s))) - 1))
    return s[idx]


def ranks(results, gold):
    ids = [r.get("record_id") for r in results]
    for i, rid in enumerate(ids, 1):
        if rid in gold:
            return i
    return None


def evaluate_mode(results, gold, top_k):
    first = ranks(results, gold)
    ids5 = [r.get("record_id") for r in results[:5]]
    return {
        "hit@1": bool(first and first <= 1),
        "hit@3": bool(first and first <= 3),
        "hit@5": bool(first and first <= 5),
        "mrr@10": round(1.0 / first, 4) if first else 0.0,
        "recall@5": round(len(set(ids5) & gold) / len(gold), 4) if gold else 0.0,
    }


def summarize(rows, mode):
    answer_rows = [r for r in rows if r["expect"] == "answer" and r["gold_chunks"]]
    if not answer_rows:
        return {}
    lat = [r["latency_ms"][mode] for r in answer_rows]
    return {
        "n": len(answer_rows),
        "hit@1": round(sum(r["metrics"][mode]["hit@1"] for r in answer_rows) / len(answer_rows), 4),
        "hit@3": round(sum(r["metrics"][mode]["hit@3"] for r in answer_rows) / len(answer_rows), 4),
        "hit@5": round(sum(r["metrics"][mode]["hit@5"] for r in answer_rows) / len(answer_rows), 4),
        "mrr@10": round(sum(r["metrics"][mode]["mrr@10"] for r in answer_rows) / len(answer_rows), 4),
        "recall@5": round(sum(r["metrics"][mode]["recall@5"] for r in answer_rows) / len(answer_rows), 4),
        "avg_ms": round(statistics.mean(lat), 1) if lat else 0.0,
        "p95_ms": round(percentile(lat, 0.95), 1),
    }


def bootstrap_ci(values, n=1000, seed=42):
    if not values:
        return [0.0, 0.0]
    rng = random.Random(seed)
    means = []
    for _ in range(n):
        sample = [values[rng.randrange(len(values))] for _ in values]
        means.append(sum(sample) / len(sample))
    means.sort()
    return [round(means[int(0.025 * n)], 4), round(means[int(0.975 * n)], 4)]


def compact_results(results, limit=5):
    out = []
    for r in results[:limit]:
        out.append({
            "record_id": r.get("record_id"),
            "source": r.get("source"),
            "section": r.get("section"),
            "channels": r.get("channels", []),
            "rrf_score": r.get("rrf_score"),
            "final_score": r.get("final_score"),
            "graph_facts": r.get("graph_facts", []),
        })
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--gold", default=str(GOLD_DEFAULT))
    p.add_argument("--collection", default="ros2_small_v1")
    p.add_argument("--topk", type=int, default=10)
    p.add_argument("--out", default=str(OUT_DEFAULT))
    p.add_argument("--report", default=str(REPORT_DEFAULT))
    args = p.parse_args()

    gold = json.load(open(args.gold, encoding="utf-8"))
    retriever = ROS2Retriever(collection=args.collection)
    graph = GraphRetriever()
    classifier = IntentClassifier()
    vec_pipe = ROS2Pipeline(retriever, symbol_extractor=extract_symbols)
    hyb_pipe = ROS2Pipeline(retriever, symbol_extractor=extract_symbols, graph_retriever=graph)

    rows = []
    try:
        for item in gold:
            q = item["q"]
            gold_chunks = set(item.get("gold_chunks") or [])
            pred_intent = classifier.classify(q, symbols=extract_symbols(q)).intent

            t0 = time.time()
            vec_res = vec_pipe.retrieve(q, top_k=args.topk)
            vec_ms = int((time.time() - t0) * 1000)

            t0 = time.time()
            hyb_res = hyb_pipe.retrieve(q, top_k=args.topk)
            hyb_ms = int((time.time() - t0) * 1000)

            t0 = time.time()
            graph_res = graph.retrieve(q, intent=pred_intent, limit=args.topk * 2)
            graph_results = rrf_fuse([], graph_res.get("evidence", []), graph.get_chunk, top_k=args.topk)
            graph_ms = int((time.time() - t0) * 1000)

            results_by_mode = {
                "vector": vec_res["results"],
                "graph": graph_results,
                "hybrid": hyb_res["results"],
            }
            metrics = {
                mode: evaluate_mode(results, gold_chunks, args.topk)
                for mode, results in results_by_mode.items()
            }
            # 图谱贡献：混合 top5 命中 gold 且该 gold 来自 graph 通道，而纯向量 top5 未命中
            vec_top5 = {r.get("record_id") for r in results_by_mode["vector"][:5]}
            hyb_top5_graph_gold = [
                r.get("record_id") for r in results_by_mode["hybrid"][:5]
                if r.get("record_id") in gold_chunks and "graph" in r.get("channels", [])
            ]
            graph_contribution = bool(hyb_top5_graph_gold) and not bool(vec_top5 & gold_chunks)

            # 图谱 top1 贡献：混合 top1 命中 gold 且来自 graph 通道，而纯向量 top1 未命中
            vec_top1 = results_by_mode["vector"][0].get("record_id") if results_by_mode["vector"] else None
            hyb_top1 = results_by_mode["hybrid"][0] if results_by_mode["hybrid"] else {}
            graph_top1_contribution = bool(
                hyb_top1.get("record_id") in gold_chunks
                and "graph" in hyb_top1.get("channels", [])
                and vec_top1 not in gold_chunks
            )

            rows.append({
                "id": item["id"],
                "q": q,
                "intent_gold": item["intent"],
                "intent_pred": pred_intent,
                "intent_ok": pred_intent == item["intent"],
                "expect": item["expect"],
                "gold_chunks": sorted(gold_chunks),
                "gold_sources": item.get("gold_sources", []),
                "notes": item.get("notes", ""),
                "latency_ms": {"vector": vec_ms, "graph": graph_ms, "hybrid": hyb_ms},
                "metrics": metrics,
                "graph_contribution@5": graph_contribution,
                "graph_top1_contribution": graph_top1_contribution,
                "graph": {
                    "facts": len(graph_res.get("facts", [])),
                    "evidence": len(graph_res.get("evidence", [])),
                },
                "results": {mode: compact_results(res) for mode, res in results_by_mode.items()},
            })
    finally:
        graph.close()

    answer_rows = [r for r in rows if r["expect"] == "answer" and r["gold_chunks"]]
    gap_rows = [r for r in rows if r["expect"] != "answer"]

    summary = {mode: summarize(rows, mode) for mode in ("vector", "graph", "hybrid")}
    by_intent = {}
    for intent in sorted({r["intent_gold"] for r in answer_rows}):
        sub = [r for r in answer_rows if r["intent_gold"] == intent]
        by_intent[intent] = {mode: summarize(sub, mode) for mode in ("vector", "graph", "hybrid")}

    wins = ties = losses = 0
    for r in answer_rows:
        h = r["metrics"]["hybrid"]["hit@5"]
        v = r["metrics"]["vector"]["hit@5"]
        if h and not v:
            wins += 1
        elif v and not h:
            losses += 1
        else:
            ties += 1
    hit5_diff = [float(r["metrics"]["hybrid"]["hit@5"]) - float(r["metrics"]["vector"]["hit@5"]) for r in answer_rows]
    mrr_diff = [r["metrics"]["hybrid"]["mrr@10"] - r["metrics"]["vector"]["mrr@10"] for r in answer_rows]
    graph_contrib = sum(1 for r in answer_rows if r["graph_contribution@5"])
    graph_top1_contrib = sum(1 for r in answer_rows if r["graph_top1_contribution"])
    intent_acc = round(sum(1 for r in rows if r["intent_ok"]) / len(rows), 4)

    payload = {
        "meta": {
            "gold": str(args.gold),
            "collection": args.collection,
            "topk": args.topk,
            "gold_count": len(rows),
            "answer_count": len(answer_rows),
            "gap_unknown_count": len(gap_rows),
        },
        "summary": summary,
        "by_intent": by_intent,
        "comparison": {
            "hybrid_vs_vector": {"wins": wins, "ties": ties, "losses": losses},
            "graph_contribution@5": graph_contrib,
            "graph_top1_contribution": graph_top1_contrib,
            "intent_accuracy": intent_acc,
            "hit5_diff_mean": round(statistics.mean(hit5_diff), 4) if hit5_diff else 0.0,
            "hit5_diff_bootstrap_95ci": bootstrap_ci(hit5_diff),
            "mrr_diff_mean": round(statistics.mean(mrr_diff), 4) if mrr_diff else 0.0,
            "mrr_diff_bootstrap_95ci": bootstrap_ci(mrr_diff),
        },
        "gap_unknown": [
            {
                "id": r["id"], "q": r["q"], "expect": r["expect"],
                "intent_pred": r["intent_pred"], "intent_ok": r["intent_ok"],
                "graph_facts": r["graph"]["facts"], "graph_evidence": r["graph"]["evidence"],
                "hybrid_top1": r["results"]["hybrid"][0]["record_id"] if r["results"]["hybrid"] else None,
            }
            for r in gap_rows
        ],
        "rows": rows,
    }

    out = Path(args.out)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = []
    lines.append("# 混合检索第一版对比结果\n")
    lines.append(f"- gold：{args.gold}（{len(rows)} 条：answer {len(answer_rows)}，gap/unknown {len(gap_rows)}）")
    lines.append(f"- 集合：`{args.collection}`，`top_k={args.topk}`，BGE-M3，RRF k=60 两路等权\n")
    lines.append("## 总体\n")
    lines.append("| 模式 | n | Hit@1 | Hit@3 | Hit@5 | MRR@10 | Recall@5 | 平均 ms | P95 ms |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for mode in ("vector", "graph", "hybrid"):
        s = summary[mode]
        lines.append(f"| {mode} | {s['n']} | {s['hit@1']:.3f} | {s['hit@3']:.3f} | {s['hit@5']:.3f} | "
                     f"{s['mrr@10']:.3f} | {s['recall@5']:.3f} | {s['avg_ms']} | {s['p95_ms']} |")
    lines.append("\n## 分意图（answer 题）\n")
    lines.append("| 意图 | 模式 | n | Hit@3 | Hit@5 | MRR@10 | Recall@5 |")
    lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: |")
    for intent, modes in by_intent.items():
        for mode in ("vector", "graph", "hybrid"):
            s = modes[mode]
            lines.append(f"| {intent} | {mode} | {s['n']} | {s['hit@3']:.3f} | {s['hit@5']:.3f} | "
                         f"{s['mrr@10']:.3f} | {s['recall@5']:.3f} |")
    lines.append("\n## 混合 vs 纯向量\n")
    lines.append(f"- Hit@5 胜/平/负：**{wins} / {ties} / {losses}**")
    lines.append(f"- 图谱贡献（混合命中且 graph 通道命中、纯向量 top5 未命中）：**{graph_contrib}/{len(answer_rows)}**")
    lines.append(f"- 图谱 top1 贡献（混合 top1 命中 gold 且含 graph 通道、纯向量 top1 未命中）：**{graph_top1_contrib}/{len(answer_rows)}**")
    lines.append(f"- 意图准确率：**{intent_acc:.3f}**（{sum(1 for r in rows if r['intent_ok'])}/{len(rows)}）")
    lines.append(f"- Hit@5 差值均值：{payload['comparison']['hit5_diff_mean']:+.4f}，bootstrap 95% CI "
                 f"{payload['comparison']['hit5_diff_bootstrap_95ci']}")
    lines.append(f"- MRR 差值均值：{payload['comparison']['mrr_diff_mean']:+.4f}，bootstrap 95% CI "
                 f"{payload['comparison']['mrr_diff_bootstrap_95ci']}\n")
    lines.append("## 逐题结果\n")
    lines.append("| ID | 意图 | 期望 | B0 Hit@5 | B0 MRR | B2 Hit@5 | B2 MRR | top1 渠道 | 图谱事实/证据 | 备注 |")
    lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | --- | --- | --- |")
    for r in rows:
        b0 = r["metrics"]["vector"]
        b2 = r["metrics"]["hybrid"]
        top1 = r["results"]["hybrid"][0] if r["results"]["hybrid"] else {}
        if r["expect"] == "answer":
            b0s = f"{int(b0['hit@5'])}"
            b2s = f"{int(b2['hit@5'])}"
            b0m = f"{b0['mrr@10']:.3f}"
            b2m = f"{b2['mrr@10']:.3f}"
        else:
            b0s = b2s = "-"
            b0m = b2m = "-"
        lines.append(f"| {r['id']} | {r['intent_gold']} | {r['expect']} | {b0s} | {b0m} | {b2s} | {b2m} | "
                     f"{'+'.join(top1.get('channels', [])) or '-'} | "
                     f"{r['graph']['facts']}/{r['graph']['evidence']} | {r['notes']} |")
    lines.append("\n## Gap / Unknown\n")
    lines.append("| ID | 查询 | 期望 | 预测意图 | 图谱事实/证据 | 混合 top1 |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for g in payload["gap_unknown"]:
        lines.append(f"| {g['id']} | {g['q'][:44]} | {g['expect']} | {g['intent_pred']} | "
                     f"{g['graph_facts']}/{g['graph_evidence']} | {g['hybrid_top1']} |")
    report = Path(args.report)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n".join(lines[:30]))
    print(f"\nJSON: {out}\nReport: {report}")


if __name__ == "__main__":
    main()
