"""
把 corpus_slim.jsonl 灌进 Milvus。
================================================================
独立于 edu_rag 的 VectorStore，原因有三：
  1. VectorStore._doc_from_hit 会丢弃 source / id / 分数，这套元数据存了也取不出
  2. 新场景需要 distro / doc_type / issue_state 等字段，旧 schema 没有
  3. 独立脚本可以断点续传，66 分钟的编码不会因为一次中断全废

用法：
    python ROS2_data/ingest_ros2.py --limit 200      # 冒烟测试，先入 200 条
    python ROS2_data/ingest_ros2.py                  # 全量（约 66 分钟）
    python ROS2_data/ingest_ros2.py --recreate       # 删集合重建
    python ROS2_data/ingest_ros2.py --reset          # 从第 0 条重新开始

断点续传：
    进度写在 ROS2_data/.ingest_ckpt.json。中断后重跑同一条命令即可续上。
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SRC = os.path.join(HERE, "corpus_slim.jsonl")

DEFAULT_COLLECTION = "ros2_diag_v1"
DB = "itcast09"
MODEL = os.path.join(os.path.dirname(HERE), "models", "bge-m3")


def load_rows(src, order="file"):
    rows = []
    with open(src, encoding="utf-8") as f:
        for line in f:
            rows.append(json.loads(line))
    if order == "priority":
        # 诊断场景最需要 issue / comment / nav2，先灌这些，能提前评估效果
        rank = {"comment": 0, "issue": 1, "changelog": 2, "docs": 3}
        rows.sort(key=lambda r: (0 if r.get("distro") == "nav2" else 1,
                                 rank.get(r.get("doc_type"), 9)))
    return rows


def to_sparse(row):
    if hasattr(row, "col"):
        idx, val = row.col, row.data
    else:
        idx, val = row.indices, row.data
    return {int(i): float(v) for i, v in zip(idx, val)}


def build_schema(client, dim):
    from pymilvus import DataType
    schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field("id", DataType.VARCHAR, is_primary=True, max_length=64)
    schema.add_field("text", DataType.VARCHAR, max_length=8192)
    schema.add_field("dense_vector", DataType.FLOAT_VECTOR, dim=dim)
    schema.add_field("sparse_vector", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_field("source", DataType.VARCHAR, max_length=512)
    schema.add_field("doc_type", DataType.VARCHAR, max_length=16)
    schema.add_field("distro", DataType.VARCHAR, max_length=16)
    schema.add_field("distros", DataType.ARRAY, element_type=DataType.VARCHAR,
                     max_capacity=8, max_length=16)
    schema.add_field("section", DataType.VARCHAR, max_length=512)
    schema.add_field("issue_state", DataType.VARCHAR, max_length=16)
    schema.add_field("url", DataType.VARCHAR, max_length=512)
    schema.add_field("is_changelog", DataType.BOOL)
    schema.add_field("chunk_index", DataType.INT64)
    # 小库/多跳需要的字段：主题过滤、版本、PR 号
    schema.add_field("theme", DataType.VARCHAR, max_length=32)
    schema.add_field("version", DataType.VARCHAR, max_length=32)
    schema.add_field("pr_number", DataType.INT64)
    return schema


def build_index(client):
    ip = client.prepare_index_params()
    ip.add_index(field_name="dense_vector", index_type="IVF_FLAT",
                 metric_type="IP", params={"nlist": 256})
    ip.add_index(field_name="sparse_vector", index_type="SPARSE_INVERTED_INDEX",
                 metric_type="IP", params={"drop_ratio_build": 0.2})
    return ip


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=0, help="0 表示全部")
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--recreate", action="store_true")
    p.add_argument("--reset", action="store_true")
    p.add_argument("--order", default="file", choices=["file", "priority"],
                   help="priority：先灌 nav2 / issue / comment，便于提前评估")
    p.add_argument("--src", default=DEFAULT_SRC, help="语料文件")
    p.add_argument("--collection", default=DEFAULT_COLLECTION, help="目标集合名")
    p.add_argument("--host", default="localhost")
    p.add_argument("--port", default=19530, type=int)
    args = p.parse_args()

    SRC = args.src
    coll = args.collection
    # 进度文件按集合名区分，避免小库和大库互相覆盖
    CKPT = os.path.join(HERE, f".ingest_ckpt_{coll}.json")

    if not os.path.exists(SRC):
        sys.exit(f"找不到 {SRC}，先跑 build_corpus.py 和 slim_corpus.py")

    rows = load_rows(SRC, args.order)
    total = min(len(rows), args.limit) if args.limit else len(rows)
    print(f"语料 {len(rows):,} 条，本次处理 {total:,} 条")

    print("加载 BGE-M3 ...")
    t0 = time.time()
    from milvus_model.hybrid import BGEM3EmbeddingFunction
    ef = BGEM3EmbeddingFunction(model_name_or_path=MODEL, use_f16=False,
                                device="cpu", batch_size=args.batch)
    dim = ef.dim["dense"]
    print(f"  维度 {dim}，加载 {time.time()-t0:.1f}s")

    from pymilvus import MilvusClient
    client = MilvusClient(uri=f"http://{args.host}:{args.port}", db_name=DB)

    if args.recreate and client.has_collection(coll):
        client.drop_collection(coll)
        print(f"已删除集合 {coll}")

    if not client.has_collection(coll):
        client.create_collection(coll, schema=build_schema(client, dim),
                                 index_params=build_index(client))
        print(f"已创建集合 {coll}")

    start = 0
    if os.path.exists(CKPT) and not args.reset:
        start = json.load(open(CKPT, encoding="utf-8")).get("done", 0)
        print(f"从第 {start:,} 条续跑")
    elif args.reset and os.path.exists(CKPT):
        os.unlink(CKPT)

    t0 = time.time()
    done = start
    while done < total:
        batch = rows[done:min(done + args.batch, total)]
        texts = [r["text"] for r in batch]

        emb = ef(texts)
        data = []
        for i, r in enumerate(batch):
            data.append({
                "id": r["id"][:64],
                "text": r["text"][:8000],
                "dense_vector": emb["dense"][i],
                "sparse_vector": to_sparse(emb["sparse"][i]),
                "source": (r.get("source") or "")[:500],
                "doc_type": (r.get("doc_type") or "")[:16],
                "distro": (r.get("distro") or "")[:16],
                "distros": [d[:16] for d in (r.get("distros") or [])][:8],
                "section": (r.get("section") or "")[:500],
                "issue_state": (r.get("issue_state") or "")[:16],
                "url": (r.get("url") or "")[:500],
                "is_changelog": bool(r.get("is_changelog")),
                "chunk_index": int(r.get("chunk_index") or 0),
                "theme": (r.get("theme") or "")[:32],
                "version": (r.get("version") or "")[:32],
                "pr_number": int(r.get("pr_number") or 0),
            })

        client.insert(coll, data)
        done += len(batch)

        json.dump({"done": done}, open(CKPT, "w", encoding="utf-8"))
        el = time.time() - t0
        rate = (done - start) / el if el > 0 else 0
        eta = (total - done) / rate / 60 if rate > 0 else 0
        print(f"  {done:>6,}/{total:,}  {rate:4.1f} 条/秒  剩余 {eta:4.0f} 分钟", flush=True)

    client.load_collection(coll)
    # get_collection_stats 在未 flush 时会返回 0，用 count(*) 才准
    client.flush(coll)
    try:
        cnt = client.query(coll, filter='id != ""',
                           output_fields=["count(*)"])[0]["count(*)"]
    except Exception:
        cnt = client.get_collection_stats(coll).get("row_count")
    print()
    print(f"完成：集合 {coll} 共 {cnt:,} 条")
    print(f"总耗时 {(time.time()-t0)/60:.1f} 分钟")


if __name__ == "__main__":
    main()
