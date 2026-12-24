"""M2 图谱检索：config_howto（Parameter / Node / Plugin -> DocSection -> Chunk）。"""
import re
import time

from kg.doc_rules import match_nodes, match_parameters, match_plugins

STOPWORDS = {
    "how", "to", "the", "a", "an", "of", "for", "in", "on", "with", "what",
    "is", "are", "and", "or", "configure", "configuration", "set", "use",
    "using", "guide", "tutorial", "ros2", "do", "does", "i", "can",
}


class ConfigHowToRetriever:
    def __init__(self, client):
        self.client = client

    def extract_entities(self, query):
        return {
            "parameters": match_parameters(query),
            "nodes": match_nodes(query),
            "plugins": match_plugins(query),
        }

    def _query_docs(self, match_clause, where_clause, params, limit):
        query = f"""
        {match_clause}
        {where_clause}
        WITH DISTINCT d
        OPTIONAL MATCH (d)<-[:PART_OF]-(c:Chunk)
        OPTIONAL MATCH (d)-[:MENTIONS]->(p:Parameter)
        OPTIONAL MATCH (d)-[:MENTIONS]->(n:Node)
        RETURN d.source AS source, d.section AS section, d.distros AS distros,
               collect(DISTINCT c.id) AS evidence,
               collect(DISTINCT p.name) AS parameters,
               collect(DISTINCT n.name) AS nodes
        ORDER BY size(evidence) DESC
        LIMIT $limit
        """
        rows = self.client.run_read(query, params)
        return [self._row_to_fact(row) for row in rows]

    def _query_keyword(self, words, limit):
        query = """
        MATCH (d:DocSection)<-[:PART_OF]-(c:Chunk)
        WHERE ANY(w IN $words WHERE toLower(d.section) CONTAINS w OR toLower(d.source) CONTAINS w)
        WITH DISTINCT d
        OPTIONAL MATCH (d)<-[:PART_OF]-(c2:Chunk)
        OPTIONAL MATCH (d)-[:MENTIONS]->(p:Parameter)
        OPTIONAL MATCH (d)-[:MENTIONS]->(n:Node)
        RETURN d.source AS source, d.section AS section, d.distros AS distros,
               collect(DISTINCT c2.id) AS evidence,
               collect(DISTINCT p.name) AS parameters,
               collect(DISTINCT n.name) AS nodes
        ORDER BY size(evidence) DESC
        LIMIT $limit
        """
        rows = self.client.run_read(query, {"words": words, "limit": limit})
        return [self._row_to_fact(row) for row in rows]

    @staticmethod
    def _row_to_fact(row):
        return {
            "source": row.get("source"),
            "section": row.get("section"),
            "distros": row.get("distros") or [],
            "evidence": row.get("evidence") or [],
            "parameters": [p for p in (row.get("parameters") or []) if p],
            "nodes": [n for n in (row.get("nodes") or []) if n],
            "plugins": [],
        }

    def retrieve(self, query, limit=10):
        t0 = time.time()
        entities = self.extract_entities(query)
        merged = {}

        def add_facts(facts, criterion):
            for fact in facts:
                key = (fact["source"], fact["section"])
                if key not in merged:
                    merged[key] = dict(fact)
                    merged[key]["matched"] = []
                if criterion not in merged[key]["matched"]:
                    merged[key]["matched"].append(criterion)

        if entities["parameters"]:
            add_facts(self._query_docs(
                "MATCH (p:Parameter)<-[:MENTIONS]-(d:DocSection)",
                "WHERE p.name IN $parameters",
                {"parameters": entities["parameters"], "limit": limit},
                limit,
            ), "parameter")

        if entities["nodes"]:
            add_facts(self._query_docs(
                "MATCH (n:Node)<-[:MENTIONS]-(d:DocSection)",
                "WHERE n.name IN $nodes",
                {"nodes": entities["nodes"], "limit": limit},
                limit,
            ), "node")

        if entities["plugins"]:
            add_facts(self._query_docs(
                "MATCH (pl:Plugin)<-[:MENTIONS]-(d:DocSection)",
                "WHERE pl.name IN $plugins",
                {"plugins": entities["plugins"], "limit": limit},
                limit,
            ), "plugin")

        if not merged:
            words = [
                w for w in re.findall(r"[a-z0-9_]+", query.lower())
                if len(w) >= 3 and w not in STOPWORDS
            ]
            if words:
                add_facts(self._query_keyword(words, limit), "keyword")

        facts = list(merged.values())
        query_terms = [t for t in re.findall(r"[A-Za-z0-9_]+", query.lower()) if len(t) >= 3]
        for fact in facts:
            text = ((fact.get("section") or "") + " " + (fact.get("source") or "")).lower()
            overlap = sum(1 for t in query_terms if t in text)
            fact["score"] = len(fact.get("matched", [])) * 10 + overlap
        facts.sort(key=lambda x: (-x.get("score", 0), x.get("source") or ""))

        return {
            "query": query,
            "intent": "config_howto",
            "entities": entities,
            "facts": facts[:limit],
            "elapsed_ms": int((time.time() - t0) * 1000),
        }
