"""图谱证据与向量结果的 RRF 融合（按 Chunk ID 对齐）。"""


def rrf_fuse(vector_hits, graph_evidence, chunk_loader, top_k=5, k=60,
             vector_weight=1.0, graph_weight=1.0):
    """vector_hits: Milvus 检索结果；graph_evidence: [{chunk_id, fact_rank, fact}]。"""
    vec_rank = {}
    vec_by_id = {}
    for i, hit in enumerate(vector_hits, 1):
        rid = hit.get("record_id")
        if not rid:
            continue
        if rid not in vec_rank:
            vec_rank[rid] = i
            vec_by_id[rid] = hit

    graph_rank = {}
    graph_facts = {}
    for item in graph_evidence or []:
        cid = item.get("chunk_id")
        if not cid:
            continue
        if cid not in graph_rank:
            graph_rank[cid] = item.get("fact_rank") or (len(graph_rank) + 1)
        fact = item.get("fact")
        if fact:
            facts = graph_facts.setdefault(cid, [])
            if fact not in facts:
                facts.append(fact)

    fused = []
    for rid in set(vec_rank) | set(graph_rank):
        if rid in vec_by_id:
            item = dict(vec_by_id[rid])
        else:
            chunk = chunk_loader(rid) if chunk_loader else None
            chunk = chunk or {}
            item = {
                "record_id": rid,
                "text": chunk.get("text", ""),
                "source": chunk.get("source", ""),
                "doc_type": chunk.get("doc_type", ""),
                "distros": chunk.get("distros", []),
                "section": chunk.get("section", ""),
                "issue_state": chunk.get("issue_state"),
                "url": chunk.get("url"),
                "theme": chunk.get("theme"),
                "version": chunk.get("version"),
                "pr_number": chunk.get("pr_number"),
                "score": 0.0,
                "final_score": 0.0,
                "symbol_hits": 0,
            }

        channels = []
        rrf_score = 0.0
        if rid in vec_rank:
            channels.append("vector")
            rrf_score += vector_weight / (k + vec_rank[rid])
            item["vector_rank"] = vec_rank[rid]
        if rid in graph_rank:
            channels.append("graph")
            rrf_score += graph_weight / (k + graph_rank[rid])
            item["graph_rank"] = graph_rank[rid]
        if rid in graph_facts:
            item["graph_facts"] = graph_facts[rid]
        item["channels"] = channels
        item["rrf_score"] = round(rrf_score, 6)
        fused.append(item)

    fused.sort(key=lambda x: (-x.get("rrf_score", 0), -x.get("final_score", 0)))
    return fused[:top_k]
