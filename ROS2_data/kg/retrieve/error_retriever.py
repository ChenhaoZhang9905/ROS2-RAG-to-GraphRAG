"""M1 图谱检索：error_diagnosis（Symptom / ErrorSymbol / Package -> Issue -> Comment）。"""
import re
import time

from kg.error_rules import match_error_symbols, match_packages, match_symptoms


class ErrorDiagnosisRetriever:
    def __init__(self, client):
        self.client = client

    def extract_entities(self, query):
        return {
            "symptoms": match_symptoms(query),
            "packages": match_packages(query),
            "error_symbols": match_error_symbols(query),
        }

    def _query_issues(self, match_clause, where_clause, params, limit):
        query = f"""
        {match_clause}
        {where_clause}
        WITH DISTINCT i
        OPTIONAL MATCH (i)-[:HAS_SYMPTOM]->(s:Symptom)
        OPTIONAL MATCH (i)-[:AFFECTS]->(p:Package)
        OPTIONAL MATCH (i)-[:HAS_EVIDENCE]->(c:Chunk)
        OPTIONAL MATCH (cm:Comment)-[:ON]->(i)
        RETURN i.number AS number, i.title AS title, i.state AS state, i.url AS url,
               collect(DISTINCT s.name) AS symptoms,
               collect(DISTINCT p.name) AS packages,
               collect(DISTINCT c.id) AS evidence,
               collect(DISTINCT {{id: cm.id, url: cm.url}}) AS comments
        ORDER BY i.number DESC
        LIMIT $limit
        """
        rows = self.client.run_read(query, params)
        facts = []
        for row in rows:
            comments = [c for c in (row.get("comments") or []) if c.get("id")]
            facts.append({
                "number": row.get("number"),
                "title": row.get("title"),
                "state": row.get("state"),
                "url": row.get("url"),
                "symptoms": [s for s in (row.get("symptoms") or []) if s],
                "packages": [p for p in (row.get("packages") or []) if p],
                "comments": comments,
                "evidence": row.get("evidence") or [],
            })
        return facts

    def retrieve(self, query, limit=10):
        t0 = time.time()
        entities = self.extract_entities(query)
        merged = {}

        def add_facts(facts, criterion):
            for fact in facts:
                num = fact["number"]
                if num not in merged:
                    merged[num] = dict(fact)
                    merged[num]["matched"] = []
                if criterion not in merged[num]["matched"]:
                    merged[num]["matched"].append(criterion)
                merged[num]["score"] = len(merged[num]["matched"])

        if entities["error_symbols"]:
            symbol_facts = self._query_issues(
                "MATCH (e:ErrorSymbol)-[:REPORTED_IN]->(i:Issue)",
                "WHERE e.symbol IN $symbols",
                {"symbols": entities["error_symbols"], "limit": limit},
                limit,
            )
            add_facts(symbol_facts, "error_symbol")
            if not symbol_facts:
                # 错误码未收录时不拿包名兜底，避免把无关 issue 当成答案
                return {
                    "query": query,
                    "intent": "error_diagnosis",
                    "entities": entities,
                    "facts": [],
                    "elapsed_ms": int((time.time() - t0) * 1000),
                }

        if entities["symptoms"]:
            add_facts(self._query_issues(
                "MATCH (s:Symptom)<-[:HAS_SYMPTOM]-(i:Issue)",
                "WHERE s.name IN $symptoms",
                {"symptoms": entities["symptoms"], "limit": limit},
                limit,
            ), "symptom")

        if entities["packages"]:
            add_facts(self._query_issues(
                "MATCH (i:Issue)-[:AFFECTS]->(p:Package)",
                "WHERE p.name IN $packages",
                {"packages": entities["packages"], "limit": limit},
                limit,
            ), "package")

        facts = sorted(merged.values(), key=lambda x: (-x.get("score", 0), -(x.get("number") or 0)))
        query_terms = [t for t in re.findall(r"[A-Za-z0-9_]+", query.lower()) if len(t) >= 3]
        for fact in facts:
            title = (fact.get("title") or "").lower()
            overlap = sum(1 for t in query_terms if t in title)
            fact["score"] = len(fact.get("matched", [])) * 10 + overlap
        facts.sort(key=lambda x: (-x.get("score", 0), -(x.get("number") or 0)))
        return {
            "query": query,
            "intent": "error_diagnosis",
            "entities": entities,
            "facts": facts[:limit],
            "elapsed_ms": int((time.time() - t0) * 1000),
        }
