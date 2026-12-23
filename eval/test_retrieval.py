"""
对迁移后的现有 Milvus 集合做检索测试（不写入任何数据）。
================================================================
覆盖：
  1. 功能与过滤：无过滤、发行版过滤、doc_type、issue_state、changelog 开关、符号抽取、rerank
  2. 问题集：13 条可核对问题（含 1 条已知缺口、1 条未知问题）
  3. 延迟：记录每次 search 的 elapsed_ms

用法：
  python eval/test_retrieval.py
  python eval/test_retrieval.py --out eval/results_2026-12-23.json
"""
import argparse
import gc
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROS2_DIR = os.path.join(ROOT, "ROS2_data")
sys.path.insert(0, ROS2_DIR)

from retrieve_ros2 import ROS2Retriever  # noqa: E402

SMALL = "ros2_small_v1"
DIAG = "ros2_diag_v1"

# (case_id, collection, query, kwargs, checks)
FUNCTIONAL = [
    ("small_no_filter", SMALL, "lifecycle node", {"top_k": 3}, {}),
    ("small_distro_jazzy", SMALL, "lifecycle node", {"top_k": 3, "distro": "jazzy"}, {"distro": "jazzy"}),
    ("small_distro_humble", SMALL, "lifecycle node", {"top_k": 3, "distro": "humble"}, {"distro": "humble"}),
    ("small_distro_rolling", SMALL, "lifecycle node", {"top_k": 3, "distro": "rolling"}, {"distro": "rolling"}),
    ("small_doc_types_docs", SMALL, "lifecycle node", {"top_k": 3, "doc_types": ["docs"]}, {"doc_types": ["docs"]}),
    ("small_doc_types_issue", SMALL, "MPPI controller publish_optimal_trajectory",
     {"top_k": 3, "doc_types": ["issue"]}, {"doc_types": ["issue"]}),
    ("small_doc_types_changelog", SMALL, "controller_interface 2.15.0 parameters",
     {"top_k": 3, "doc_types": ["changelog"]}, {"doc_types": ["changelog"]}),
    ("small_issue_state_open", SMALL, "Smac Planner reverse_penalty",
     {"top_k": 3, "issue_state": "open"}, {"issue_state": "open"}),
    ("small_issue_state_closed", SMALL, "costmap lock-order inversion",
     {"top_k": 3, "issue_state": "closed"}, {"issue_state": "closed"}),
    ("small_exclude_changelog", SMALL, "controller_interface parameters",
     {"top_k": 5, "include_changelog": False}, {"include_changelog": False}),
    ("small_symbol_extract", SMALL, "TF_OLD_DATA error in controller_server", {"top_k": 3}, {}),
    ("small_rerank", SMALL, "lifecycle node", {"top_k": 3, "rerank": True}, {}),
    ("diag_no_filter", DIAG, "lifecycle node", {"top_k": 3}, {}),
    ("diag_distro_jazzy", DIAG, "lifecycle node", {"top_k": 3, "distro": "jazzy"}, {"distro": "jazzy"}),
    ("diag_distro_rolling", DIAG, "parameter", {"top_k": 3, "distro": "rolling"}, {"distro": "rolling"}),
    ("diag_doc_types_docs", DIAG, "parameter", {"top_k": 3, "doc_types": ["docs"]}, {"doc_types": ["docs"]}),
    ("diag_symbol_extract", DIAG, "TF_OLD_DATA", {"top_k": 3}, {}),
]

# 仅取文档类问题在 diag 集合上跑；问题对应子集内实际存在的 28 篇文档
DIAG_QUESTIONS = [
    {"q": "What is a ROS 2 node?", "gold": ["node is a participant", "participant in the ROS 2 graph"],
     "expected_source": "About-Nodes.rst", "type": "concept", "expect": "answer"},
    {"q": "How are parameters associated with nodes?", "gold": ["associated with individual nodes"],
     "expected_source": "About-Parameters.rst", "type": "concept", "expect": "answer"},
    {"q": "What is a client library?", "gold": ["client libraries are the apis", "apis that allow users to implement"],
     "expected_source": "About-Client-Libraries.rst", "type": "concept", "expect": "answer"},
    {"q": "What is the ROS 2 build system?", "gold": ["build system is what allows developers"],
     "expected_source": "About-Build-System.rst", "type": "concept", "expect": "answer"},
    {"q": "What is a ROS 2 action?", "gold": ["long-running remote procedure call"],
     "expected_source": "About-Actions.rst", "type": "concept", "expect": "answer"},
]


def check_filters(res, distro=None, doc_types=None, issue_state=None, include_changelog=True):
    errors = []
    for h in res["results"]:
        ds = h.get("distros") or []
        if distro and distro not in ds:
            errors.append(f"{h['record_id']} distros={ds}")
        if doc_types and h.get("doc_type") not in doc_types:
            errors.append(f"{h['record_id']} doc_type={h.get('doc_type')}")
        if issue_state and h.get("issue_state") != issue_state:
            errors.append(f"{h['record_id']} issue_state={h.get('issue_state')}")
        if not include_changelog and h.get("doc_type") == "changelog":
            errors.append(f"{h['record_id']} is changelog")
    return errors


def hit_rank(res, gold):
    if not gold:
        return None
    for i, h in enumerate(res["results"], 1):
        hay = " ".join([h.get("text", ""), h.get("source", ""), h.get("record_id", "")]).lower()
        if any(g.lower() in hay for g in gold):
            return i
    return None


def source_rank(res, expected):
    if not expected:
        return None
    for i, h in enumerate(res["results"], 1):
        hay = (h.get("source", "") + " " + h.get("record_id", "")).lower()
        if expected.lower() in hay:
            return i
    return None


def top_info(res):
    if not res["results"]:
        return None
    h = res["results"][0]
    return {
        "record_id": h.get("record_id"),
        "source": h.get("source"),
        "section": h.get("section"),
        "doc_type": h.get("doc_type"),
        "score": h.get("score"),
        "final_score": h.get("final_score"),
        "symbol_hits": h.get("symbol_hits"),
    }


def run_functional(retriever, collection, case_id, query, kwargs, checks):
    res = retriever.search(query, **kwargs)
    errs = check_filters(res, **checks)
    return {
        "case": case_id,
        "collection": collection,
        "query": query,
        "kwargs": kwargs,
        "filters_expr": res["filters"]["expr"],
        "symbols": res["symbols"],
        "result_count": len(res["results"]),
        "elapsed_ms": res["elapsed_ms"],
        "filter_errors": errs,
        "filter_ok": not errs,
        "top": top_info(res),
    }


def run_questions(retriever, collection, questions, top_k=5):
    out = []
    for q in questions:
        res = retriever.search(q["q"], top_k=top_k)
        out.append({
            **q,
            "collection": collection,
            "hit_rank": hit_rank(res, q["gold"]),
            "source_rank": source_rank(res, q["expected_source"]),
            "elapsed_ms": res["elapsed_ms"],
            "result_count": len(res["results"]),
            "top": top_info(res),
        })
    return out


def summarize(rows):
    ans = [r for r in rows if r.get("expect") == "answer"]
    n = len(ans)
    if not n:
        return {}
    def at(k, key):
        return sum(1 for r in ans if r.get(key) and r[key] <= k) / n
    mrr = sum(1.0 / r["hit_rank"] for r in ans if r.get("hit_rank")) / n
    src_mrr = sum(1.0 / r["source_rank"] for r in ans if r.get("source_rank")) / n
    return {
        "answerable": n,
        "hit@1": round(at(1, "hit_rank"), 3),
        "hit@3": round(at(3, "hit_rank"), 3),
        "hit@5": round(at(5, "hit_rank"), 3),
        "mrr": round(mrr, 3),
        "source@1": round(at(1, "source_rank"), 3),
        "source@3": round(at(3, "source_rank"), 3),
        "source@5": round(at(5, "source_rank"), 3),
        "source_mrr": round(src_mrr, 3),
    }


def print_functional(rows):
    print("\n== 功能与过滤测试 ==")
    print("| case | 集合 | 结果 | 耗时ms | 过滤 | 符号 | top1 来源 |")
    print("| --- | --- | ---: | ---: | --- | --- | --- |")
    for r in rows:
        top = r["top"] or {}
        src = (top.get("source") or "-")[:48]
        sym = ",".join(r["symbols"]) or "-"
        ok = "PASS" if r["filter_ok"] else "FAIL"
        print(f"| {r['case']} | {r['collection']} | {r['result_count']} | {r['elapsed_ms']} | {ok} | {sym} | {src} |")


def print_questions(rows, title):
    print(f"\n== {title} ==")
    print("| # | 问题 | 类型 | 期望 | hit@ | source@ | top1 来源 | 耗时ms |")
    print("| ---: | --- | --- | --- | ---: | ---: | --- | ---: |")
    for i, r in enumerate(rows, 1):
        top = r["top"] or {}
        src = (top.get("source") or "-")[:44]
        hr = r["hit_rank"] if r["hit_rank"] else "-"
        sr = r["source_rank"] if r["source_rank"] else "-"
        print(f"| {i} | {r['q'][:46]} | {r['type']} | {r['expect']} | {hr} | {sr} | {src} | {r['elapsed_ms']} |")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", default=os.path.join(ROOT, "eval", "results_2026-12-23.json"))
    p.add_argument("--topk", type=int, default=5)
    args = p.parse_args()

    with open(os.path.join(ROOT, "eval", "questions_small.json"), encoding="utf-8") as f:
        questions = json.load(f)

    results = {"functional": [], "questions": {}}

    print("加载 ros2_small_v1（BGE-M3）...")
    r = ROS2Retriever(collection=SMALL)
    for case_id, coll, query, kwargs, checks in FUNCTIONAL:
        if coll == SMALL:
            results["functional"].append(run_functional(r, coll, case_id, query, kwargs, checks))
    results["questions"][SMALL] = run_questions(r, SMALL, questions, args.topk)
    del r
    gc.collect()

    print("加载 ros2_diag_v1（BGE-M3）...")
    r = ROS2Retriever(collection=DIAG)
    for case_id, coll, query, kwargs, checks in FUNCTIONAL:
        if coll == DIAG:
            results["functional"].append(run_functional(r, coll, case_id, query, kwargs, checks))
    results["questions"][DIAG] = run_questions(r, DIAG, DIAG_QUESTIONS, args.topk)
    del r
    gc.collect()

    results["summary"] = {
        SMALL: summarize(results["questions"][SMALL]),
        DIAG: summarize(results["questions"][DIAG]),
    }

    print_functional(results["functional"])
    print_questions(results["questions"][SMALL], "问题集：ros2_small_v1")
    print_questions(results["questions"][DIAG], "问题集：ros2_diag_v1（仅文档类）")
    print("\n== 汇总 ==")
    print(json.dumps(results["summary"], ensure_ascii=False, indent=2))

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n结果已写入 {args.out}")


if __name__ == "__main__":
    main()
