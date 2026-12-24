"""
ROS 2 诊断检索 —— 独立于 edu_rag 的 VectorStore。
================================================================
为什么不复用旧检索：
  vector_store.py 的 _doc_from_hit 只保留 parent_content，
  source / id / 分数全丢；且旧方法不认识 distros / doc_type / issue_state
  这些新字段，过滤和返回都做不到。

本脚本的两个核心设计：

1. 版本感知过滤
   rolling / jazzy / humble 的片段在入库时合并成一条，版本存进 distros 数组。
   检索时用 ARRAY_CONTAINS(distros, "jazzy") 过滤——同一个问题在不同发行版
   可能答案不同，答错版本比不答更糟。

2. 符号加权（不是纯语义检索）
   报错文本一半是符号（TF_OLD_DATA、[controller_server]、xxx.cpp），
   一半是自然语言。纯语义检索会把 TF_OLD_DATA 和 TF_OLD_TIMESTAMP 混为一谈。
   所以先从 query 里抽出符号，命中符号的候选在融合分上加权置顶。

用法：
    python ROS2_data/retrieve_ros2.py "TF_OLD_DATA error in controller_server"
    python ROS2_data/retrieve_ros2.py --query "..." --distro jazzy --topk 5
    python ROS2_data/retrieve_ros2.py --query "..." --no-understanding   # 退回原始检索
    python ROS2_data/retrieve_ros2.py --query "..." --no-graph           # 只用向量，关闭图谱
    python ROS2_data/retrieve_ros2.py --query "..." --llm-rewrite        # 可选 LLM 改写
    python ROS2_data/retrieve_ros2.py --self-test
    python ROS2_data/retrieve_ros2.py --query "..." --json
"""
import argparse
import json
import os
import re
import sys
import time

from understanding import ROS2Pipeline

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MODEL = os.path.join(os.path.dirname(HERE), "models", "bge-m3")
COLLECTION = "ros2_diag_v1"
DB = "itcast09"

# ---- 符号抽取 -------------------------------------------------------------
# 只抽真正有区分度的符号，避免把普通英文大写词（ROS、API）也算进去
SYMBOL_PATTERNS = [
    r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b",        # TF_OLD_DATA, RCLCPP_ERROR
    r"\b[A-Za-z_]\w*::[A-Za-z_]\w*\b",       # Nav2::Controller
    r"\[([a-z][a-z0-9_]{2,})\]",             # [controller_server]
    r"\b[EeFf]\d{3,5}\b",                    # E1024
    r"\b[\w-]+\.(?:cpp|hpp|h|py|yaml|yml|xml|launch)\b",  # xxx.cpp
]


def extract_symbols(query):
    found = []
    for pat in SYMBOL_PATTERNS:
        for m in re.finditer(pat, query):
            s = (m.group(1) if m.groups() else m.group(0)).strip()
            if s and s.lower() not in [x.lower() for x in found]:
                found.append(s)
    return found


class ROS2Retriever:
    def __init__(self, host="localhost", port=19530, db=DB,
                 collection=COLLECTION, model_path=None):
        self.collection = collection
        self.db = db
        self.model_path = model_path or os.getenv("BGE_M3_PATH") or DEFAULT_MODEL

        if not os.path.isdir(self.model_path):
            raise SystemExit(f"找不到 BGE-M3：{self.model_path}")

        t0 = time.time()
        from milvus_model.hybrid import BGEM3EmbeddingFunction
        self.ef = BGEM3EmbeddingFunction(model_name_or_path=self.model_path,
                                         use_f16=False, device="cpu", batch_size=8)
        self._load_s = time.time() - t0

        from pymilvus import MilvusClient
        self.client = MilvusClient(uri=f"http://{host}:{port}", db_name=db)
        if not self.client.has_collection(collection):
            raise SystemExit(f"集合不存在：{db}.{collection}，先跑 ingest_ros2.py")
        self.client.load_collection(collection)

    # ---- 过滤条件 ---------------------------------------------------------
    @staticmethod
    def build_expr(distro=None, doc_types=None, issue_state=None,
                   include_changelog=True):
        parts = []
        if distro and distro != "all":
            parts.append(f'ARRAY_CONTAINS(distros, "{distro}")')
        if doc_types:
            quoted = ", ".join(f'"{d}"' for d in doc_types)
            parts.append(f"doc_type in [{quoted}]")
        if issue_state and issue_state != "all":
            parts.append(f'issue_state == "{issue_state}"')
        if not include_changelog:
            parts.append("is_changelog == false")
        return " and ".join(parts)

    # ---- 检索 -------------------------------------------------------------
    def search(self, query, top_k=5, distro=None, doc_types=None,
               issue_state=None, include_changelog=True,
               rerank=False, symbol_boost=0.25):
        from pymilvus import AnnSearchRequest, WeightedRanker

        t0 = time.time()
        symbols = extract_symbols(query)
        expr = self.build_expr(distro, doc_types, issue_state, include_changelog)

        emb = self.ef([query])
        dense = emb["dense"][0]
        sparse = self._sparse_row(emb["sparse"][0])

        fetch = max(top_k * 4, 20)
        res = self.client.hybrid_search(
            collection_name=self.collection,
            reqs=[
                AnnSearchRequest(data=[dense], anns_field="dense_vector",
                                 param={"metric_type": "IP", "nprobe": 16},
                                 limit=fetch, expr=expr),
                AnnSearchRequest(data=[sparse], anns_field="sparse_vector",
                                 param={"metric_type": "IP"},
                                 limit=fetch, expr=expr),
            ],
            ranker=WeightedRanker(0.7, 0.3),
            limit=fetch,
            output_fields=["id", "text", "source", "doc_type", "distro", "distros",
                           "section", "issue_state", "url", "chunk_index",
                           "theme", "version", "pr_number"],
        )[0]

        hits, seen = [], set()
        for h in res:
            e = h["entity"]
            rid = e.get("id") or e.get("source", "") + str(e.get("chunk_index"))
            if rid in seen:
                continue
            seen.add(rid)

            text = e.get("text", "")
            base = float(h.get("distance", 0.0))
            sym_hits = sum(1 for s in symbols if s.lower() in text.lower())
            # 符号命中的候选加权置顶；未命中的不罚，只奖励
            score = base * (1.0 + symbol_boost * min(sym_hits, 3))

            hits.append({
                "record_id": rid,
                "text": text,
                "source": e.get("source"),
                "doc_type": e.get("doc_type"),
                "distros": list(e.get("distros") or []),
                "section": e.get("section"),
                "issue_state": e.get("issue_state") or None,
                "url": e.get("url") or None,
                "theme": e.get("theme") or None,
                "version": e.get("version") or None,
                "pr_number": e.get("pr_number") or None,
                "score": round(base, 4),
                "final_score": round(score, 4),
                "symbol_hits": sym_hits,
            })

        hits.sort(key=lambda x: -x["final_score"])
        hits = hits[:top_k]

        if rerank and hits:
            hits = self._rerank(query, hits)

        return {
            "query": query,
            "symbols": symbols,
            "filters": {"distro": distro, "doc_types": doc_types,
                        "issue_state": issue_state,
                        "include_changelog": include_changelog,
                        "expr": expr},
            "elapsed_ms": int((time.time() - t0) * 1000),
            "results": hits,
        }

    @staticmethod
    def _sparse_row(row):
        if hasattr(row, "col"):
            idx, val = row.col, row.data
        else:
            idx, val = row.indices, row.data
        return {int(i): float(v) for i, v in zip(idx, val)}

    def _rerank(self, query, hits):
        """可选精排。CPU 上 3 条候选约 2 秒，默认关闭。"""
        from sentence_transformers import CrossEncoder
        path = os.path.join(os.path.dirname(self.model_path), "bge-reranker-large")
        if not os.path.isdir(path):
            return hits
        ce = CrossEncoder(path, device="cpu")
        scores = ce.predict([[query, h["text"]] for h in hits])
        for h, s in zip(hits, scores):
            h["rerank_score"] = round(float(s), 4)
        return sorted(hits, key=lambda x: -x["rerank_score"])


def print_result(r, show_text=220):
    print(f"\n查询：{r['query']}")
    u = r.get("understanding")
    if u:
        it = u.get("intent", {})
        rw = u.get("rewrite", {})
        print(f"意图：{it.get('intent')}（{it.get('confidence')}）"
              f"　策略：{rw.get('strategy')}　改写：{rw.get('queries')}")
        if u.get("auto_distro"):
            print(f"自动发行版过滤：{u.get('effective_distro')}")
    if r["symbols"]:
        print(f"抽取符号：{', '.join(r['symbols'])}")
    g = r.get("graph")
    if g is not None:
        if g.get("error"):
            print(f"图谱：不可用（{g['error']}）")
        else:
            print(f"图谱：意图={g.get('intent')}　事实={len(g.get('facts', []))}　"
                  f"证据={len(g.get('evidence', []))}　耗时={g.get('elapsed_ms')} ms")
    print(f"过滤：{r['filters']['expr'] or '(无)'}")
    print(f"耗时：{r['elapsed_ms']} ms　结果：{len(r['results'])} 条")
    if not r["results"]:
        print("  （无结果）")
        return
    for i, h in enumerate(r["results"], 1):
        tag = h["doc_type"]
        if h["issue_state"]:
            tag += f"/{h['issue_state']}"
        ds = ",".join(h["distros"]) if h["distros"] else "-"
        extra = ""
        if h.get("version"):
            extra += f"  v{h['version']}"
        if h.get("pr_number"):
            extra += f"  PR#{h['pr_number']}"
        if h.get("theme"):
            extra += f"  [{h['theme']}]"
        channels = "+".join(h.get("channels", [])) if h.get("channels") else "-"
        rrf = f" rrf={h['rrf_score']:.4f}" if h.get("rrf_score") is not None else ""
        print(f"\n  [{i}] {h['final_score']:.4f}（原始 {h['score']:.4f}"
              f"，符号命中 {h['symbol_hits']}）{rrf}  渠道={channels}  {tag}  [{ds}]{extra}")
        print(f"      来源：{h['source']}")
        if h["section"]:
            print(f"      章节：{h['section'][:90]}")
        if h.get("graph_facts"):
            print(f"      图谱事实：{h['graph_facts'][:2]}")
        print(f"      正文：{h['text'][:show_text].replace(chr(10), ' ')}")


SELF_TEST = [
    ("TF_OLD_DATA error, robot pose jumps", "jazzy", ["docs"]),
    ("controller_server fails to load behavior tree", "jazzy", None),
    ("costmap not updating, robot stuck", "humble", None),
    ("how to configure planner plugin", "rolling", ["docs"]),
    ("TF_OLD_DATA", None, ["issue", "comment"]),
]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("query", nargs="?", help="查询文本")
    p.add_argument("--query", dest="query_opt", help="查询文本（同位置参数）")
    p.add_argument("--topk", type=int, default=5)
    p.add_argument("--distro", default=None,
                   help="rolling / jazzy / humble / nav2 / all")
    p.add_argument("--doc-types", nargs="*", default=None,
                   help="docs issue comment")
    p.add_argument("--issue-state", default=None, help="open / closed / all")
    p.add_argument("--exclude-changelog", action="store_true",
                   help="排除 changelog（默认包含，多跳需要）")
    p.add_argument("--rerank", action="store_true", help="开启精排（慢）")
    p.add_argument("--no-understanding", action="store_true",
                   help="关闭意图识别与问题改写，退回原始检索")
    p.add_argument("--no-graph", action="store_true",
                   help="关闭 Neo4j 图谱通道，只用 Milvus 向量检索")
    p.add_argument("--llm-rewrite", action="store_true",
                   help="启用 LLM 辅助改写（需配置 LLM_API_KEY 或 DASHSCOPE_API_KEY）")
    p.add_argument("--json", action="store_true")
    p.add_argument("--self-test", action="store_true")
    p.add_argument("--collection", default=COLLECTION)
    args = p.parse_args()

    q = args.query or args.query_opt
    if not q and not args.self_test:
        p.error("需要提供 query 或 --self-test")

    r = ROS2Retriever(collection=args.collection)
    print(f"BGE-M3 加载 {r._load_s:.1f}s，集合 {DB}.{args.collection}")

    pipeline = None
    graph_retriever = None
    if not args.no_understanding:
        if not args.no_graph:
            try:
                from kg.retrieve.graph_facade import GraphRetriever
                graph_retriever = GraphRetriever()
                print(f"Neo4j 图谱通道已启用：{graph_retriever.client.uri}")
            except Exception as e:
                print(f"Neo4j 图谱通道不可用，降级纯向量：{type(e).__name__}: {e}")
        pipeline = ROS2Pipeline(
            r, symbol_extractor=extract_symbols,
            enable_llm_rewrite=args.llm_rewrite,
            graph_retriever=graph_retriever,
        )

    if args.self_test:
        out = []
        for query, distro, dts in SELF_TEST:
            if pipeline:
                res = pipeline.retrieve(query, top_k=args.topk, distro=distro,
                                        doc_types=dts, rerank=args.rerank)
            else:
                res = r.search(query, top_k=args.topk, distro=distro,
                               doc_types=dts, rerank=args.rerank)
            out.append(res)
            print_result(res)
        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        if graph_retriever:
            graph_retriever.close()
        return

    if pipeline:
        res = pipeline.retrieve(
            q, top_k=args.topk, distro=args.distro, doc_types=args.doc_types,
            issue_state=args.issue_state,
            include_changelog=not args.exclude_changelog, rerank=args.rerank,
        )
    else:
        res = r.search(q, top_k=args.topk, distro=args.distro,
                       doc_types=args.doc_types, issue_state=args.issue_state,
                       include_changelog=not args.exclude_changelog, rerank=args.rerank)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print_result(res, show_text=400)
    if graph_retriever:
        graph_retriever.close()


if __name__ == "__main__":
    main()
