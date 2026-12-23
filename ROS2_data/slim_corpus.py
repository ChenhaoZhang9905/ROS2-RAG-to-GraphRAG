"""
语料瘦身：跨发行版去重 + 标记 changelog + 过滤碎片。
================================================================
为什么必须做：
  BGE-M3 在 CPU 上实测 3.6 条/秒（batch=64）。
  全量 27,214 条要编码 2.1 小时；去重后约 1.1 小时。

去重策略：
  rolling / jazzy / humble 三个分支有 58% 的片段内容完全相同。
  这些不删，而是合并成一条，把发行版存进 distros 数组。
  检索时用 array_contains 过滤，效果等价但只编码一次。

  Milvus 的数组字段支持 `ARRAY_CONTAINS(distros, "jazzy")`，
  所以合并不会丢失版本感知能力。

用法：
    python ROS2_data/slim_corpus.py
    python ROS2_data/slim_corpus.py --min-chars 60 --drop-changelog
"""
import argparse
import hashlib
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "corpus.jsonl")
DST = os.path.join(HERE, "corpus_slim.jsonl")

CHANGELOG_RE = re.compile(r"changelog|release[-_ ]?notes?|migration", re.I)


def norm(text):
    return re.sub(r"\s+", " ", text.strip())


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--min-chars", type=int, default=60)
    p.add_argument("--drop-changelog", action="store_true",
                   help="直接丢弃 changelog（默认保留但打标记）")
    args = p.parse_args()

    rows = [json.loads(l) for l in open(SRC, encoding="utf-8")]
    print(f"读入 {len(rows):,} 条")

    merged = {}
    dropped_short = dropped_changelog = 0

    for r in rows:
        if len(r["text"]) < args.min_chars:
            dropped_short += 1
            continue

        is_cl = bool(CHANGELOG_RE.search(r["source"]) or
                     CHANGELOG_RE.search(r.get("section") or ""))
        if is_cl and args.drop_changelog:
            dropped_changelog += 1
            continue

        # issue / comment 不做跨源合并（ID 本身就是身份）
        if r["doc_type"] in ("issue", "comment"):
            key = r["id"]
        else:
            key = hashlib.md5(norm(r["text"]).encode()).hexdigest()

        if key in merged:
            m = merged[key]
            d = r.get("distro")
            if d and d not in m["distros"]:
                m["distros"].append(d)
            # 保留信息更全的那条 section
            if len(r.get("section") or "") > len(m.get("section") or ""):
                m["section"] = r["section"]
            continue

        item = dict(r)
        item["distros"] = [r["distro"]] if r.get("distro") else []
        item["is_changelog"] = is_cl
        merged[key] = item

    out = list(merged.values())
    with open(DST, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    multi = sum(1 for r in out if len(r["distros"]) > 1)
    cl = sum(1 for r in out if r["is_changelog"])
    chars = sum(len(r["text"]) for r in out)

    print()
    print(f"去重合并：{len(rows):,} → {len(out):,}（减少 {100 - len(out)/len(rows)*100:.1f}%）")
    print(f"  跨版本共享片段：{multi:,} 条（这些只编码一次）")
    print(f"  changelog 标记：{cl:,} 条（默认保留，检索时可过滤）")
    print(f"  过滤碎片（<{args.min_chars} 字符）：{dropped_short:,} 条")
    if args.drop_changelog:
        print(f"  丢弃 changelog：{dropped_changelog:,} 条")
    print()
    print(f"总字符 {chars:,}")
    print(f"预计编码耗时：{len(out)/3.6/60:.0f} 分钟（3.6 条/秒）")
    print(f"输出 {DST}  {os.path.getsize(DST)/1e6:.1f} MB")

    from collections import Counter
    c = Counter(r["doc_type"] for r in out)
    print("按类型：", dict(c))


if __name__ == "__main__":
    main()
