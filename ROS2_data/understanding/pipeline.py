"""检索编排：意图识别 → 问题改写 → 向量检索 + 图谱检索 → 合并去重 → RRF 融合 → 可选精排。

只封装流程，不改动 ROS2Retriever 的向量检索实现，也不写任何数据。
"""
import time
from typing import Callable, List, Optional

from kg.retrieve.fusion import rrf_fuse

from .intent import IntentClassifier
from .rewriter import QueryRewriter


class ROS2Pipeline:
    def __init__(self, retriever, symbol_extractor: Optional[Callable[[str], List[str]]] = None,
                 enable_llm_rewrite: bool = False, llm_client=None,
                 graph_retriever=None):
        self.retriever = retriever
        self.symbol_extractor = symbol_extractor or (lambda q: [])
        self.classifier = IntentClassifier()
        self.rewriter = QueryRewriter(enable_llm=enable_llm_rewrite, llm_client=llm_client)
        self.graph_retriever = graph_retriever

    def retrieve(self, query: str, top_k: int = 5, distro: Optional[str] = None,
                 doc_types: Optional[List[str]] = None, issue_state: Optional[str] = None,
                 include_changelog: bool = True, rerank: bool = False,
                 symbol_boost: float = 0.25) -> dict:
        t0 = time.time()
        symbols = self.symbol_extractor(query)
        intent = self.classifier.classify(query, symbols=symbols)
        rewrite = self.rewriter.rewrite(query, intent)

        effective_distro = distro
        auto_distro = False
        if effective_distro is None and len(intent.distros) == 1:
            effective_distro = intent.distros[0]
            auto_distro = True

        queries = rewrite.queries or [query]
        per_query = []
        all_hits = []
        search_k = max(top_k * 2, 10) if rerank else top_k

        for sub_q in queries:
            res = self.retriever.search(
                sub_q,
                top_k=search_k,
                distro=effective_distro,
                doc_types=doc_types,
                issue_state=issue_state,
                include_changelog=include_changelog,
                rerank=False,
                symbol_boost=symbol_boost,
            )
            per_query.append({
                "query": sub_q,
                "result_count": len(res.get("results", [])),
                "elapsed_ms": res.get("elapsed_ms"),
            })
            all_hits.extend(res.get("results", []))

        merged = {}
        for hit in all_hits:
            rid = hit.get("record_id")
            if rid is None:
                continue
            if rid not in merged or hit.get("final_score", 0) > merged[rid].get("final_score", 0):
                merged[rid] = hit

        vector_results = sorted(merged.values(), key=lambda x: -x.get("final_score", 0))

        graph_res = None
        graph_error = None
        if self.graph_retriever is not None:
            graph_queries = [query] + [q for q in queries if q != query]
            graph_res = {"intent": intent.intent, "entities": {}, "facts": [], "evidence": [], "elapsed_ms": 0}
            for gq in graph_queries:
                try:
                    candidate = self.graph_retriever.retrieve(
                        gq, intent=intent.intent, distro=effective_distro,
                        doc_types=doc_types, issue_state=issue_state,
                        limit=max(top_k * 2, 10),
                    )
                except Exception as e:  # Neo4j 不可用时降级纯向量
                    graph_error = f"{type(e).__name__}: {e}"
                    break
                graph_res = candidate
                if candidate.get("evidence"):
                    break
            if graph_error:
                graph_res = {
                    "intent": intent.intent, "entities": {}, "facts": [],
                    "evidence": [], "elapsed_ms": 0, "error": graph_error,
                }

        fuse_k = max(top_k * 2, top_k) if rerank else top_k
        if graph_res and graph_res.get("evidence"):
            chunk_loader = getattr(self.graph_retriever, "get_chunk", lambda rid: None)
            results = rrf_fuse(vector_results, graph_res["evidence"], chunk_loader, top_k=fuse_k)
        else:
            results = vector_results[:fuse_k]
            for hit in results:
                hit.setdefault("channels", ["vector"])

        if rerank and results and hasattr(self.retriever, "_rerank"):
            results = self.retriever._rerank(query, results[:fuse_k])
        results = results[:top_k]

        expr = self.retriever.build_expr(effective_distro, doc_types, issue_state, include_changelog)
        understanding = {
            "intent": intent.to_dict(),
            "rewrite": rewrite.to_dict(),
            "effective_distro": effective_distro,
            "auto_distro": auto_distro,
            "per_query": per_query,
            "graph_enabled": self.graph_retriever is not None,
        }
        if self.rewriter.llm_error:
            understanding["llm_error"] = self.rewriter.llm_error

        return {
            "query": query,
            "symbols": symbols,
            "filters": {
                "distro": effective_distro,
                "doc_types": doc_types,
                "issue_state": issue_state,
                "include_changelog": include_changelog,
                "expr": expr,
            },
            "elapsed_ms": int((time.time() - t0) * 1000),
            "understanding": understanding,
            "graph": graph_res,
            "results": results,
        }
