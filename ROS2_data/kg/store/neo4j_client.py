"""Neo4j 5 连接封装（参考 TCM 项目的 Neo4jClient，增加只读/超时/统计）。"""
import os


class Neo4jClient:
    def __init__(self, uri=None, user=None, password=None, timeout=10.0):
        self.uri = uri or os.getenv("NEO4J_URI", "bolt://localhost:7687")
        self.user = user or os.getenv("NEO4J_USER", "neo4j")
        self.password = password or os.getenv("NEO4J_PASSWORD", "ros2kg123")
        self.timeout = timeout
        try:
            from neo4j import GraphDatabase
        except ImportError as e:
            raise RuntimeError("未安装 neo4j 驱动，请 pip install neo4j") from e
        self.driver = GraphDatabase.driver(
            self.uri, auth=(self.user, self.password),
            connection_timeout=self.timeout,
        )

    def close(self):
        if getattr(self, "driver", None) is not None:
            self.driver.close()

    def verify_connectivity(self):
        self.driver.verify_connectivity()

    def run_read(self, query, params=None):
        def work(tx):
            return [record.data() for record in tx.run(query, params or {})]
        with self.driver.session() as session:
            return session.execute_read(work)

    def run_write(self, query, params=None):
        def work(tx):
            return [record.data() for record in tx.run(query, params or {})]
        with self.driver.session() as session:
            return session.execute_write(work)

    def clear_database(self):
        self.run_write("MATCH (n) DETACH DELETE n")

    def validate_cypher(self, query):
        try:
            self.run_read(f"EXPLAIN {query}")
            return True
        except Exception:
            return False

    def stats(self):
        nodes = self.run_read("MATCH (n) RETURN count(n) AS c")[0]["c"]
        edges = self.run_read("MATCH ()-[r]->() RETURN count(r) AS c")[0]["c"]
        labels = self.run_read(
            "MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS c ORDER BY c DESC"
        )
        rels = self.run_read(
            "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS c ORDER BY c DESC"
        )
        return {
            "nodes": nodes,
            "edges": edges,
            "labels": {r["label"]: r["c"] for r in labels},
            "relationships": {r["type"]: r["c"] for r in rels},
        }
