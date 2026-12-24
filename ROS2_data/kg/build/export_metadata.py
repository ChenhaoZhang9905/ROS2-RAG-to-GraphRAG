"""从 Neo4j 导出实际 schema 元数据（参考 TCM 项目的 export_tcm_metadata_to_json）。"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[2]
sys.path.insert(0, str(ROS2_DIR))

from kg.store.neo4j_client import Neo4jClient  # noqa: E402

DEFAULT_OUT = ROS2_DIR / "kg_data" / "exported_metadata.json"


def export_metadata(client):
    labels = [r["label"] for r in client.run_read(
        "MATCH (n) UNWIND labels(n) AS label RETURN DISTINCT label ORDER BY label"
    )]
    rel_types = [r["rel_type"] for r in client.run_read(
        "MATCH ()-[r]->() RETURN DISTINCT type(r) AS rel_type ORDER BY rel_type"
    )]
    triples = client.run_read(
        "MATCH (n)-[r]->(m) "
        "RETURN DISTINCT head(labels(n)) AS from, type(r) AS rel_type, head(labels(m)) AS to "
        "ORDER BY from, rel_type, to"
    )
    node_props = client.run_read(
        "MATCH (n) UNWIND labels(n) AS label UNWIND keys(n) AS prop "
        "RETURN DISTINCT label, prop ORDER BY label, prop"
    )
    rel_props = client.run_read(
        "MATCH ()-[r]->() UNWIND keys(r) AS prop "
        "RETURN DISTINCT type(r) AS rel_type, prop ORDER BY rel_type, prop"
    )

    label_props = {}
    for row in node_props:
        if row["prop"] == "id":
            continue
        label_props.setdefault(row["label"], []).append({"name": row["prop"], "description": ""})

    rel_type_props = {}
    for row in rel_props:
        rel_type_props.setdefault(row["rel_type"], []).append({"name": row["prop"], "description": ""})

    return {
        "labels": [
            {"name": label, "description": "", "properties": label_props.get(label, [])}
            for label in labels
        ],
        "relationships": [
            {"type": rel, "description": "", "properties": rel_type_props.get(rel, [])}
            for rel in rel_types
        ],
        "triples": triples,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", default=str(DEFAULT_OUT))
    args = p.parse_args()

    client = Neo4jClient()
    try:
        client.verify_connectivity()
        meta = export_metadata(client)
    finally:
        client.close()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f"已导出：{out}")
    print(f"labels={len(meta['labels'])}, relationships={len(meta['relationships'])}, triples={len(meta['triples'])}")


if __name__ == "__main__":
    main()
