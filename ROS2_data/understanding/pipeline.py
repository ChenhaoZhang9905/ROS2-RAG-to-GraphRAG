"""检索编排：意图识别 → 问题改写 → 向量检索 → 合并去重 → 可选精排。

只封装流程，不改动 ROS2Retriever 的向量检索实现，也不写任何数据。
"""
import time
from typing import Callable, List, Optional

from .intent import IntentClassifier
from .rewriter import QueryRewriter


class ROS2Pipeline:
    def __init__(self, retriever, symbol_extractor: Optional[Callable[[str], List[str]]] = None,
                 enable_llm_rewrite: bool = False, llm_client=None):
        self.retriever = retriever
        self.symbol_extractor = symbol_extractor or (lambda q: [])
        self.classifier = IntentClassifier()
        self.rewriter = QueryRewriter(enable_llm=enable_llm_rewrite, llm_client=llm_client)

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

        results = sorted(merged.values(), key=lambda x: -x.get("final_score", 0))
        if rerank and results and hasattr(self.retriever, "_rerank"):
            results = self.retriever._rerank(query, results[:max(top_k * 2, top_k)])
        results = results[:top_k]

        expr = self.retriever.build_expr(effective_distro, doc_types, issue_state, include_changelog)
        understanding = {
            "intent": intent.to_dict(),
            "rewrite": rewrite.to_dict(),
            "effective_distro": effective_distro,
            "auto_distro": auto_distro,
            "per_query": per_query,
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
            "results": results,
        }
