"""把 M0 抽取结果导入 Neo4j 5（MERGE 幂等，可 --reset 重建）。"""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[2]
sys.path.insert(0, str(ROS2_DIR))

from kg.store.neo4j_client import Neo4jClient  # noqa: E402

DEFAULT_GRAPH = ROS2_DIR / "kg_data" / "m0_graph.json"
SAFE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def ensure_schema(client):
    client.run_write(
        "CREATE CONSTRAINT entity_id IF NOT EXISTS "
        "FOR (n:Entity) REQUIRE n.id IS UNIQUE"
    )
    client.run_write(
        "CREATE INDEX entity_name IF NOT EXISTS FOR (n:Entity) ON (n.name)"
    )
    client.run_write(
        "CREATE INDEX entity_version IF NOT EXISTS FOR (n:Entity) ON (n.version)"
    )


def import_nodes(client, nodes):
    groups = {}
    for node in nodes:
        label = node["label"]
        if not SAFE_NAME.match(label):
            raise ValueError(f"非法标签：{label}")
        groups.setdefault(label, []).append({"id": node["id"], "props": node.get("props", {})})

    for label, rows in groups.items():
        query = (
            f"UNWIND $rows AS row "
            f"MERGE (n:Entity:{label} {{id: row.id}}) "
            f"SET n += row.props"
        )
        client.run_write(query, {"rows": rows})
        print(f"  {label}: {len(rows)} 个节点")


def import_edges(client, edges):
    groups = {}
    for edge in edges:
        rel_type = edge["type"]
        if not SAFE_NAME.match(rel_type):
            raise ValueError(f"非法关系类型：{rel_type}")
        groups.setdefault(rel_type, []).append({
            "start": edge["start"],
            "end": edge["end"],
            "props": edge.get("props", {}),
        })

    for rel_type, rows in groups.items():
        query = (
            f"UNWIND $rows AS row "
            f"MATCH (a:Entity {{id: row.start}}), (b:Entity {{id: row.end}}) "
            f"MERGE (a)-[r:{rel_type}]->(b) "
            f"SET r += row.props"
        )
        client.run_write(query, {"rows": rows})
        print(f"  {rel_type}: {len(rows)} 条边")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--graph", default=str(DEFAULT_GRAPH))
    p.add_argument("--reset", action="store_true", help="导入前清空数据库（仅本地试点使用）")
    args = p.parse_args()

    with open(args.graph, encoding="utf-8") as f:
        graph = json.load(f)

    client = Neo4jClient()
    try:
        client.verify_connectivity()
        print(f"已连接 {client.uri}")
        if args.reset:
            client.clear_database()
            print("已清空现有图谱")
        ensure_schema(client)
        print("导入节点：")
        import_nodes(client, graph["nodes"])
        print("导入边：")
        import_edges(client, graph["edges"])
        print("图谱统计：", json.dumps(client.stats(), ensure_ascii=False))
    finally:
        client.close()


if __name__ == "__main__":
    main()
