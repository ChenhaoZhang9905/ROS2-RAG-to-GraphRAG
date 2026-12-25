"""kg_v2 离线构建：corpus_slim → LLM 抽取 → 校验/归一 → 三元组 JSONL。

实验性试点，不参与在线检索链路。
用法：
    python ROS2_data/kg_v2/offline_build.py --limit 48 --reset
    python ROS2_data/kg_v2/offline_build.py --limit 0 --reset   # 全量，耗时较长
"""
import argparse
import hashlib
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[1]
sys.path.insert(0, str(ROS2_DIR))

from kg_v2.llm import LLM  # noqa: E402
from kg_v2.ontology import ENTITY_TYPES, RELATION_TYPES, TRIPLE_FIELDS  # noqa: E402

DEFAULT_SRC = ROS2_DIR / "corpus_slim.jsonl"
DEFAULT_OUT_DIR = ROS2_DIR / "kg_v2_data"

PROMPT_TMPL = """你是 ROS 2 知识图谱抽取器。从下面文本中抽取实体和关系，只输出 JSON，不要解释。
实体类型（必须用这些）：{entity_types}。
关系类型（优先具体类型，不要都用 RELATED_TO）：{relation_types}。
要求：
- 每个实体只保留 name/type；
- 每条关系保留 source/target/type/evidence_chunk；
- source/target 必须是本批抽出的实体名；
- evidence_chunk 必须是对应文本的 chunk id；
- 只抽文本明确支持的关系，不确定不抽；
- 优先抽多跳关系：PR 修复 issue 用 FIXES，版本包含 PR 用 INCLUDES_PR，包依赖包用 DEPENDS_ON，版本移除/引入/变更参数或节点用 REMOVED_IN/INTRODUCED_IN/CHANGED_IN，节点/插件配置参数用 HAS_PARAMETER/CONFIGURED_BY，错误符号表现为症状用 MANIFESTS_AS，issue 影响包用 AFFECTS，issue 有症状用 HAS_SYMPTOM，文档章节提及/记录用 DOCUMENTS/MENTIONS/PART_OF；
- RELATED_TO 只用于无法归类的明确关系；
- 每个 chunk 最多 6 个实体、6 条关系。
输出格式：{{"entities":[{{"name":"","type":""}}],"relations":[{{"source":"","target":"","type":"","evidence_chunk":""}}]}}
文本：
{chunks}
"""

PR_RE = re.compile(r"^(?:#|PR\s*#?)?(\d+)$", re.I)


def select_rows(rows, slice_name, limit):
    if limit:
        return rows[:limit]
    if slice_name == "first":
        return rows
    issues = [
        r for r in rows
        if r["doc_type"] == "issue" and (
            re.search(r"#\d+", r.get("text", "")) or
            re.search(r"\b(fix|fixed|fixes|resolved|closed by)\b", r.get("text", ""), re.I)
        )
    ][:120]
    issue_sources = {r["source"] for r in issues}
    comments = [r for r in rows if r["doc_type"] == "comment" and r["source"] in issue_sources][:40]
    docs = [r for r in rows if r["doc_type"] == "docs"]
    jazzy = [r for r in docs if "jazzy" in (r.get("source") or "").lower()][:70]
    nav2 = [
        r for r in docs
        if "nav2" in (r.get("source") or "").lower() and any(
            k in r.get("text", "").lower() for k in ["parameter", "plugin", "lifecycle", "controller", "planner"]
        )
    ][:70]
    selected = issues + comments + jazzy + nav2
    seen = set()
    out = []
    for r in selected:
        if r["id"] not in seen:
            seen.add(r["id"])
            out.append(r)
    return out


def entity_id(name):
    return "ent:" + hashlib.sha1(name.lower().encode("utf-8")).hexdigest()[:12]


def load_done(path):
    done = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    done.add(json.loads(line)["batch"])
                except Exception:
                    continue
    return done


def normalize(result, batch_ids, build_id):
    entities = {}
    for e in result.get("entities", []) or []:
        name = str(e.get("name", "")).strip()
        if not name or len(name) > 120:
            continue
        etype = str(e.get("type", "Other")).strip()
        if etype not in ENTITY_TYPES:
            etype = "Concept"
        key = name.lower()
        if key not in entities:
            entities[key] = {"id": entity_id(name), "name": name, "type": etype, "aliases": []}
        elif entities[key]["type"] == "Concept" and etype != "Concept":
            entities[key]["type"] = etype

    triples = []
    seen = set()
    for r in result.get("relations", []) or []:
        src = str(r.get("source", "")).strip()
        tgt = str(r.get("target", "")).strip()
        pred = str(r.get("type", "")).strip().upper()
        if not src or not tgt or pred not in RELATION_TYPES:
            continue
        for name in (src, tgt):
            if name.lower() not in entities:
                entities[name.lower()] = {
                    "id": entity_id(name), "name": name, "type": "Concept", "aliases": []
                }
        ev = str(r.get("evidence_chunk", "")).strip().strip("[]").strip('"').strip("'")
        if ev not in batch_ids:
            ev = next((cid for cid in batch_ids if cid and cid in ev), None)
        if not ev:
            continue
        s_ent = entities[src.lower()]
        t_ent = entities[tgt.lower()]
        key = (s_ent["id"], pred, t_ent["id"], ev)
        if key in seen or s_ent["id"] == t_ent["id"]:
            continue
        seen.add(key)
        triple = {
            "subject": s_ent["id"],
            "subject_type": s_ent["type"],
            "predicate": pred,
            "object": t_ent["id"],
            "object_type": t_ent["type"],
            "evidence_chunk": ev,
            "confidence": 0.8,
            "extractor": "llm",
            "build_id": build_id,
        }
        triples.append({k: triple[k] for k in TRIPLE_FIELDS})
    return list(entities.values()), triples


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--src", default=str(DEFAULT_SRC))
    p.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    p.add_argument("--batch-size", type=int, default=6)
    p.add_argument("--slice", dest="slice_name", default="first", choices=["first", "pilot"])
    p.add_argument("--limit", type=int, default=0, help="只处理前 N 条；0 表示按 slice")
    p.add_argument("--build-id", default="kgv2-20261225")
    p.add_argument("--reset", action="store_true")
    args = p.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_path = out_dir / "extractions.jsonl"
    if args.reset:
        for name in ["extractions.jsonl", "entities.jsonl", "triples.jsonl", "stats.json"]:
            f = out_dir / name
            if f.exists():
                f.unlink()

    rows = [json.loads(line) for line in open(args.src, encoding="utf-8") if line.strip()]
    rows = select_rows(rows, args.slice_name, args.limit)
    batches = [rows[i:i + args.batch_size] for i in range(0, len(rows), args.batch_size)]
    done = load_done(raw_path)
    llm = LLM()
    print(f"chunks={len(rows)}, batches={len(batches)}, done={len(done)}, model={llm.model}")

    prompt_head = PROMPT_TMPL.split("{chunks}")[0].format(
        entity_types=", ".join(ENTITY_TYPES.keys()),
        relation_types=", ".join(RELATION_TYPES.keys()),
    )

    for idx, batch in enumerate(batches):
        if idx in done:
            continue
        chunks = "\n\n".join(f"[{r['id']}]\n{r.get('text', '')[:500]}" for r in batch)
        t0 = time.time()
        result = None
        last_err = None
        for _ in range(2):
            try:
                result = llm.chat_json(
                    prompt_head + "文本：\n" + chunks,
                    system="你是严谨的 ROS 2 知识图谱抽取器，只输出合法 JSON。",
                    max_tokens=2500, temperature=0,
                )
                break
            except Exception as e:  # noqa: BLE001
                last_err = e
        if result is None:
            print(f"batch {idx} failed: {last_err}")
            continue
        ents, triples = normalize(result, {r["id"] for r in batch}, args.build_id)
        record = {
            "batch": idx,
            "chunk_ids": [r["id"] for r in batch],
            "entities": ents,
            "triples": triples,
        }
        with raw_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"batch {idx + 1}/{len(batches)} chunks={len(batch)} ents={len(ents)} triples={len(triples)} "
              f"{time.time() - t0:.1f}s tokens={llm.stats()['total_tokens']}")

    entities = {}
    triples = []
    seen_triples = set()
    for line in raw_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        for e in d.get("entities", []):
            if e["id"] not in entities:
                entities[e["id"]] = e
        for t in d.get("triples", []):
            key = (t["subject"], t["predicate"], t["object"], t["evidence_chunk"])
            if key not in seen_triples:
                seen_triples.add(key)
                triples.append(t)

    with (out_dir / "entities.jsonl").open("w", encoding="utf-8") as f:
        for e in entities.values():
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    with (out_dir / "triples.jsonl").open("w", encoding="utf-8") as f:
        for t in triples:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")

    stats = {
        "build_id": args.build_id,
        "chunks": len(rows),
        "batches": len(batches),
        "entities": len(entities),
        "triples": len(triples),
        "entity_types": dict(Counter(e["type"] for e in entities.values())),
        "predicates": dict(Counter(t["predicate"] for t in triples)),
        "llm": llm.stats(),
    }
    (out_dir / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print("stats:", json.dumps({k: v for k, v in stats.items() if k != "llm"}, ensure_ascii=False))
    print("LLM:", json.dumps(llm.stats(), ensure_ascii=False))
    print("out:", out_dir)


if __name__ == "__main__":
    main()
