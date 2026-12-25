"""GraphRAG C 第一步：LLM 批量抽取实体与关系（带断点续跑）。

实验性试点，不参与在线检索链路。
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve()
ROS2_DIR = HERE.parents[1]
sys.path.insert(0, str(ROS2_DIR))

from graphrag_c.llm import LLM  # noqa: E402

DEFAULT_SRC = ROS2_DIR / "corpus_small.jsonl"
DEFAULT_OUT = ROS2_DIR / "graphrag_c_data" / "extractions.jsonl"

ENTITY_TYPES = {
    "Package", "Node", "Parameter", "Concept", "ReleaseVersion", "PullRequest",
    "Issue", "ErrorSymbol", "Symptom", "Tool", "Other",
}
REL_TYPES = {
    "HAS_PARAMETER", "MENTIONS", "AFFECTS", "FIXES", "REMOVED_IN",
    "INTRODUCED_IN", "DEPENDS_ON", "PART_OF", "RELATED_TO",
}

PROMPT_TMPL = """从下面 ROS 2 文本抽取知识图谱，只输出 JSON，不要解释。
实体类型：Package, Node, Parameter, Concept, ReleaseVersion, PullRequest, Issue, ErrorSymbol, Symptom, Tool, Other。
关系类型：HAS_PARAMETER, MENTIONS, AFFECTS, FIXES, REMOVED_IN, INTRODUCED_IN, DEPENDS_ON, PART_OF, RELATED_TO。
每个实体只保留 name/type；每条关系只保留 source/target/type/evidence_chunk。
source/target 必须是本批实体名；不确定不抽；每个 chunk 最多 5 个实体、5 条关系。
格式：{{"entities":[{{"name":"","type":""}}],"relations":[{{"source":"","target":"","type":"","evidence_chunk":""}}]}}
文本：
{chunks}
"""


def entity_id(name):
    return "ent:" + hashlib.sha1(name.lower().encode("utf-8")).hexdigest()[:12]


def normalize(result, batch_ids):
    entities = {}
    for e in result.get("entities", []) or []:
        name = str(e.get("name", "")).strip()
        if not name or len(name) > 100:
            continue
        etype = str(e.get("type", "Other")).strip()
        if etype not in ENTITY_TYPES:
            etype = "Other"
        key = name.lower()
        if key not in entities:
            entities[key] = {"id": entity_id(name), "name": name, "type": etype}

    relations = []
    seen = set()
    for r in result.get("relations", []) or []:
        src = str(r.get("source", "")).strip()
        tgt = str(r.get("target", "")).strip()
        if not src or not tgt:
            continue
        for name in (src, tgt):
            if name.lower() not in entities:
                entities[name.lower()] = {"id": entity_id(name), "name": name, "type": "Other"}
        rtype = str(r.get("type", "RELATED_TO")).strip()
        if rtype not in REL_TYPES:
            rtype = "RELATED_TO"
        ev = str(r.get("evidence_chunk", "")).strip().strip("[]").strip('"').strip("'")
        if ev not in batch_ids:
            ev = next((cid for cid in batch_ids if cid and cid in ev), None)
        if not ev:
            continue
        key = (src.lower(), tgt.lower(), rtype, ev)
        if key in seen:
            continue
        seen.add(key)
        relations.append({
            "source": entities[src.lower()]["id"],
            "target": entities[tgt.lower()]["id"],
            "type": rtype,
            "evidence_chunk": ev,
        })
    return list(entities.values()), relations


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


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--src", default=str(DEFAULT_SRC))
    p.add_argument("--out", default=str(DEFAULT_OUT))
    p.add_argument("--batch-size", type=int, default=6)
    p.add_argument("--limit", type=int, default=0, help="只处理前 N 条（调试用）")
    p.add_argument("--reset", action="store_true")
    args = p.parse_args()

    rows = [json.loads(line) for line in open(args.src, encoding="utf-8") if line.strip()]
    if args.limit:
        rows = rows[: args.limit]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.reset and out.exists():
        out.unlink()
    done = load_done(out)
    batches = [rows[i:i + args.batch_size] for i in range(0, len(rows), args.batch_size)]
    llm = LLM()
    print(f"chunks={len(rows)}, batches={len(batches)}, done={len(done)}, model={llm.model}")

    for idx, batch in enumerate(batches):
        if idx in done:
            continue
        chunks = "\n\n".join(
            f"[{r['id']}]\n{r.get('text', '')[:500]}" for r in batch
        )
        prompt = PROMPT_TMPL.format(chunks=chunks)
        t0 = time.time()
        result = None
        last_err = None
        for _ in range(2):
            try:
                result = llm.chat_json(prompt, system="你是严谨的 ROS 2 知识图谱抽取器，只输出合法 JSON。",
                                       max_tokens=2500, temperature=0)
                break
            except Exception as e:  # noqa: BLE001
                last_err = e
        if result is None:
            print(f"batch {idx} failed: {last_err}")
            continue
        ents, rels = normalize(result, {r["id"] for r in batch})
        record = {
            "batch": idx,
            "chunk_ids": [r["id"] for r in batch],
            "entities": ents,
            "relations": rels,
        }
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"batch {idx + 1}/{len(batches)} chunks={len(batch)} ents={len(ents)} rels={len(rels)} "
              f"{time.time() - t0:.1f}s tokens={llm.stats()['total_tokens']}")

    print("LLM stats:", json.dumps(llm.stats(), ensure_ascii=False))


if __name__ == "__main__":
    main()
