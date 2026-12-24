"""M0 图谱检索：version_change 模板查询（只读）。"""
import re
import time


class VersionChangeRetriever:
    def __init__(self, client):
        self.client = client
        self.packages = [
            r["name"] for r in client.run_read(
                "MATCH (p:Package) RETURN p.name AS name ORDER BY p.name"
            )
            if r.get("name")
        ]

    def extract_entities(self, query):
        versions = []
        for v in re.findall(r"\b\d+\.\d+(?:\.\d+)?\b", query):
            if v not in versions:
                versions.append(v)
        q_lower = query.lower()
        packages = [p for p in self.packages if p.lower() in q_lower]
        packages.sort(key=len, reverse=True)
        return {"packages": packages, "versions": versions}

    def _query_release(self, package=None, version=None, limit=20):
        conditions = []
        params = {"limit": limit}
        if package:
            conditions.append("pkg.name = $package")
            params["package"] = package
        if version:
            conditions.append("rel.version = $version")
            params["version"] = version
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        query = f"""
        MATCH (pkg:Package)-[:HAS_RELEASE]->(rel:ReleaseVersion)
        {where}
        OPTIONAL MATCH (rel)-[:HAS_EVIDENCE]->(c:Chunk)
        WITH pkg, rel, collect(DISTINCT c.id) AS evidence
        OPTIONAL MATCH (rel)-[:INCLUDES_PR]->(pr:PullRequest)
        RETURN pkg.name AS package, rel.version AS version, rel.released_at AS released_at,
               collect(DISTINCT {{number: pr.number, title: pr.title, url: pr.url}}) AS prs,
               evidence
        ORDER BY rel.released_at DESC, rel.version DESC
        LIMIT $limit
        """
        rows = self.client.run_read(query, params)
        facts = []
        for row in rows:
            prs = [p for p in (row.get("prs") or []) if p.get("number") is not None]
            facts.append({
                "package": row.get("package"),
                "version": row.get("version"),
                "released_at": row.get("released_at"),
                "prs": prs,
                "evidence": row.get("evidence") or [],
            })
        return facts

    def _search_pr_title(self, query, limit=10):
        words = [w for w in re.findall(r"[A-Za-z0-9_]+", query.lower()) if len(w) >= 3]
        if not words:
            return []
        query_cypher = """
        MATCH (pkg:Package)-[:HAS_RELEASE]->(rel:ReleaseVersion)-[:INCLUDES_PR]->(pr:PullRequest)
        WHERE ALL(w IN $words WHERE toLower(pr.title) CONTAINS w)
        OPTIONAL MATCH (rel)-[:HAS_EVIDENCE]->(c:Chunk)
        RETURN pkg.name AS package, rel.version AS version, rel.released_at AS released_at,
               collect(DISTINCT {number: pr.number, title: pr.title, url: pr.url}) AS prs,
               collect(DISTINCT c.id) AS evidence
        ORDER BY rel.released_at DESC
        LIMIT $limit
        """
        rows = self.client.run_read(query_cypher, {"words": words, "limit": limit})
        facts = []
        for row in rows:
            prs = [p for p in (row.get("prs") or []) if p.get("number") is not None]
            facts.append({
                "package": row.get("package"),
                "version": row.get("version"),
                "released_at": row.get("released_at"),
                "prs": prs,
                "evidence": row.get("evidence") or [],
            })
        return facts

    def retrieve(self, query, limit=20):
        t0 = time.time()
        entities = self.extract_entities(query)
        packages = entities["packages"]
        versions = entities["versions"]
        facts = []

        if packages and versions:
            for pkg in packages[:2]:
                facts.extend(self._query_release(pkg, versions[0], limit=limit))
        elif packages:
            facts.extend(self._query_release(packages[0], None, limit=limit))
        elif versions:
            facts.extend(self._query_release(None, versions[0], limit=limit))
        else:
            facts.extend(self._search_pr_title(query, limit=limit))

        return {
            "query": query,
            "intent": "version_change",
            "entities": entities,
            "facts": facts[:limit],
            "elapsed_ms": int((time.time() - t0) * 1000),
        }
