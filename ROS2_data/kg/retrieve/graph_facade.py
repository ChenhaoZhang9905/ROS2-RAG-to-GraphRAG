"""图谱检索门面：按意图路由到 M0/M1/M2 retriever，并把证据统一成 Chunk ID 列表。"""
import json
import time
from pathlib import Path

from kg.retrieve.config_retriever import ConfigHowToRetriever
from kg.retrieve.error_retriever import ErrorDiagnosisRetriever
from kg.retrieve.graph_retriever import VersionChangeRetriever
from kg.store.neo4j_client import Neo4jClient

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[2]
DEFAULT_CORPUS = ROS2_DIR / "corpus_small.jsonl"


class GraphRetriever:
    def __init__(self, client=None, corpus_path=None):
        self._own_client = client is None
        self.client = client or Neo4jClient()
        self.client.verify_connectivity()
        self.version = VersionChangeRetriever(self.client)
        self.error = ErrorDiagnosisRetriever(self.client)
        self.config = ConfigHowToRetriever(self.client)
        self.chunks = self._load_chunks(Path(corpus_path or DEFAULT_CORPUS))

    @staticmethod
    def _load_chunks(path):
        with open(path, encoding="utf-8") as f:
            return {r["id"]: r for r in (json.loads(line) for line in f if line.strip())}

    def get_chunk(self, chunk_id):
        return self.chunks.get(chunk_id)

    def close(self):
        if self._own_client:
            self.client.close()

    @staticmethod
    def _fact_summary(intent, fact):
        if intent == "version_change":
            return {
                "type": "version",
                "package": fact.get("package"),
                "version": fact.get("version"),
                "prs": [p.get("number") for p in fact.get("prs", [])],
            }
        if intent == "error_diagnosis":
            return {
                "type": "issue",
                "number": fact.get("number"),
                "title": fact.get("title"),
                "state": fact.get("state"),
            }
        if intent == "config_howto":
            return {
                "type": "doc",
                "source": fact.get("source"),
                "section": fact.get("section"),
            }
        return {"type": intent}

    def _filter_facts(self, facts, intent, distro=None, doc_types=None, issue_state=None):
        out = []
        for fact in facts:
            if intent == "config_howto":
                if distro and distro != "all" and fact.get("distros") and distro not in fact["distros"]:
                    continue
                if doc_types and "docs" not in doc_types:
                    continue
            elif intent == "error_diagnosis":
                if doc_types and not ({"issue", "comment"} & set(doc_types)):
                    continue
                if issue_state and issue_state != "all" and fact.get("state") != issue_state:
                    continue
            elif intent == "version_change":
                if doc_types and "changelog" not in doc_types:
                    continue
            out.append(fact)
        return out

    def retrieve(self, query, intent=None, distro=None, doc_types=None,
                 issue_state=None, limit=10):
        t0 = time.time()
        res = {"intent": intent, "entities": {}, "facts": [], "elapsed_ms": 0}
        if intent == "version_change":
            res = self.version.retrieve(query, limit=limit)
        elif intent == "error_diagnosis":
            res = self.error.retrieve(query, limit=limit)
        elif intent == "config_howto":
            res = self.config.retrieve(query, limit=limit)

        facts = self._filter_facts(
            res.get("facts", []), intent, distro=distro,
            doc_types=doc_types, issue_state=issue_state,
        )

        evidence = []
        seen = set()
        for rank, fact in enumerate(facts, 1):
            summary = self._fact_summary(intent, fact)
            for chunk_id in fact.get("evidence", []):
                if chunk_id in seen:
                    continue
                chunk = self.chunks.get(chunk_id)
                if doc_types and chunk and chunk.get("doc_type") not in doc_types:
                    continue
                seen.add(chunk_id)
                evidence.append({
                    "chunk_id": chunk_id,
                    "fact_rank": rank,
                    "fact": summary,
                })

        return {
            "intent": intent,
            "entities": res.get("entities", {}),
            "facts": facts,
            "evidence": evidence,
            "elapsed_ms": int((time.time() - t0) * 1000),
        }
