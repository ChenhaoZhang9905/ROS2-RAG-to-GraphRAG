"""等待 Neo4j Bolt 就绪（CI 服务容器启动后使用）。"""
import os
import sys
import time

from neo4j import GraphDatabase

URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
USER = os.getenv("NEO4J_USER", "neo4j")
PASSWORD = os.getenv("NEO4J_PASSWORD", "ros2kg123")


def main():
    last_error = None
    for i in range(30):
        try:
            driver = GraphDatabase.driver(URI, auth=(USER, PASSWORD), connection_timeout=5)
            driver.verify_connectivity()
            driver.close()
            print(f"Neo4j ready: {URI}")
            return 0
        except Exception as e:  # noqa: BLE001
            last_error = e
            print(f"waiting {i + 1}/30: {type(e).__name__}: {str(e)[:120]}")
            time.sleep(2)
    print(f"Neo4j not ready: {last_error}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
