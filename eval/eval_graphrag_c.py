"""GraphRAG C 试点对比：向量 RAG / 当前混合 RAG / C-global（社区摘要）。

实验性试点评测脚本，不参与在线检索链路。
需要本地 Milvus + Neo4j + BGE-M3，以及环境变量 DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL。
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROS2_DIR = ROOT / "ROS2_data"
sys.path.insert(0, str(ROS2_DIR))

from graphrag_c.llm import LLM  # noqa: E402
from kg.retrieve.graph_facade import GraphRetriever  # noqa: E402
from retrieve_ros2 import ROS2Retriever, extract_symbols  # noqa: E402
from understanding import ROS2Pipeline  # noqa: E402

COMMUNITIES = ROS2_DIR / "graphrag_c_data" / "communities.json"
OUT_JSON = ROOT / "eval" / "graphrag_c_results.json"
OUT_REPORT = ROOT / "eval" / "graphrag_c_report.md"

QUESTIONS = [
    {
        "id": "G1",
        "q": "总结这份语料中 ROS 2 参数处理的主要主题。",
        "keywords": ["参数", "parameter", "ros2 param", "声明", "declare", "YAML"],
        "expected": ["参数与节点关联", "参数声明/类型/回调", "ros2 param get/set/list", "YAML/params file", "parameter_blackboard"],
    },
    {
        "id": "G2",
        "q": "Nav2 的 issue 中反复出现哪些生命周期相关问题？",
        "keywords": ["Nav2", "生命周期", "lifecycle", "超时", "死锁", "崩溃", "数据竞争"],
        "expected": ["change_state 超时/重试", "生命周期管理器死锁", "崩溃/段错误", "数据竞争/UAF", "关闭/启动阶段问题"],
    },
    {
        "id": "G3",
        "q": "controller_interface 和 controller_manager 的 changelog 主要涉及哪些变更主题？",
        "keywords": ["controller_interface", "controller_manager", "控制器", "changelog", "版本"],
        "expected": ["生命周期管理", "参数声明/覆盖", "异步控制器", "spawner/参数文件", "硬件接口"],
    },
    {
        "id": "G4",
        "q": "tf2 的用途是什么？它的 changelog/issue 中出现了哪些问题？",
        "keywords": ["tf2", "坐标", "transform", "frame", "Buffer"],
        "expected": ["坐标变换库", "tf2_ros/geometry2", "waitForTransform/Buffer", "内存泄漏/竞争", "头文件/依赖/文档"],
    },
    {
        "id": "G5",
        "q": "文档如何描述通过命令行和 YAML 配置参数？",
        "keywords": ["命令行", "YAML", "ros2 param", "参数", "parameter_blackboard", "Node-arguments"],
        "expected": ["ros2 param get/set/list", "--ros-args -p", "params file/YAML", "通配符/节点名", "qos_overrides"],
    },
    {
        "id": "G6",
        "q": "Nav2 issue 中常见的故障症状和受影响包有哪些？",
        "keywords": ["Nav2", "症状", "故障", "deadlock", "timeout", "data race", "包"],
        "expected": ["AMCL 死锁", "lifecycle_manager 超时/崩溃", "costmap 数据竞争/锁顺序", "nav2_util 高 CPU", "MPPI 参数被忽略"],
    },
]


def select_communities(question, communities, top_n=6):
    scored = []
    for c in communities:
        text = " ".join([c.get("title", ""), c.get("summary", "")] +
                        c.get("key_entities", []) +
                        [e.get("name", "") for e in c.get("entities", [])]).lower()
        score = sum(1 for kw in question["keywords"] if kw.lower() in text)
        scored.append((score, c.get("size", 0), c))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return [c for _, _, c in scored[:top_n]]


def format_chunks(results, limit=5):
    parts = []
    for r in results[:limit]:
        parts.append(f"[{r.get('record_id')}] {r.get('source')} | {r.get('section')}\n{(r.get('text') or '')[:600]}")
    return "\n\n".join(parts)


def format_communities(communities):
    parts = []
    for c in communities:
        parts.append(f"[{c['id']}] {c['title']}\n{c['summary']}\n关键实体：{', '.join(c.get('key_entities', []))}")
    return "\n\n".join(parts)


def answer_rag(llm, question, context, mode):
    prompt = f"""你是 ROS 2 技术文档问答助手。请只根据下面检索片段回答，用中文，引用片段编号（如 [chunk_id]），不要编造片段之外的信息；信息不足时明确说明。
问题：{question}
检索片段：
{context}
回答："""
    return llm.chat(prompt, system="你是严谨的 ROS 2 技术文档问答助手。", max_tokens=900, temperature=0)


def answer_c_global(llm, question, context):
    prompt = f"""你是 ROS 2 技术文档分析助手。请只根据下面的社区摘要回答全局问题，用中文，引用社区编号（如 [C14]），不要编造摘要之外的信息；摘要不足时明确说明。
问题：{question}
社区摘要：
{context}
回答："""
    return llm.chat(prompt, system="你是严谨的 ROS 2 知识图谱社区摘要问答助手。", max_tokens=900, temperature=0)


def judge_answer(llm, question, expected, answer, context):
    prompt = f"""请评估回答质量，只输出 JSON：{{"coverage":0-5,"correctness":0-5,"faithfulness":0-5,"reason":"简短理由"}}。
评分标准：
- coverage：覆盖 expected points 的程度；
- correctness：事实是否正确、是否直接回答问题；
- faithfulness：回答是否只依赖给定上下文、引用是否合理，是否编造。
问题：{question}
expected points：{expected}
上下文（截断）：{context[:3500]}
回答：{answer}
"""
    try:
        return llm.chat_json(prompt, system="你是严格的 RAG 答案评审员，只输出合法 JSON。", max_tokens=300, temperature=0)
    except Exception as e:  # noqa: BLE001
        return {"coverage": 0, "correctness": 0, "faithfulness": 0, "reason": f"judge error: {e}"}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--topk", type=int, default=5)
    args = p.parse_args()

    data = json.loads(COMMUNITIES.read_text(encoding="utf-8"))
    communities = data["communities"]
    llm = LLM()
    retriever = ROS2Retriever(collection="ros2_small_v1")
    graph = GraphRetriever()
    vec_pipe = ROS2Pipeline(retriever, symbol_extractor=extract_symbols)
    hyb_pipe = ROS2Pipeline(retriever, symbol_extractor=extract_symbols, graph_retriever=graph)

    rows = []
    try:
        for q in QUESTIONS:
            selected = select_communities(q, communities, top_n=6)
            c_context = format_communities(selected)

            t0 = time.time()
            vec_res = vec_pipe.retrieve(q["q"], top_k=args.topk)
            vec_context = format_chunks(vec_res["results"], args.topk)
            vec_answer = answer_rag(llm, q["q"], vec_context, "vector")
            vec_ms = int((time.time() - t0) * 1000)

            t0 = time.time()
            hyb_res = hyb_pipe.retrieve(q["q"], top_k=args.topk)
            hyb_context = format_chunks(hyb_res["results"], args.topk)
            hyb_answer = answer_rag(llm, q["q"], hyb_context, "hybrid")
            hyb_ms = int((time.time() - t0) * 1000)

            t0 = time.time()
            c_answer = answer_c_global(llm, q["q"], c_context)
            c_ms = int((time.time() - t0) * 1000)

            modes = {
                "vector": (vec_answer, vec_context),
                "hybrid": (hyb_answer, hyb_context),
                "c_global": (c_answer, c_context),
            }
            scores = {}
            for mode, (ans, ctx) in modes.items():
                scores[mode] = judge_answer(llm, q["q"], q["expected"], ans, ctx)
            rows.append({
                "id": q["id"], "q": q["q"], "expected": q["expected"],
                "selected_communities": [c["id"] for c in selected],
                "latency_ms": {"vector": vec_ms, "hybrid": hyb_ms, "c_global": c_ms},
                "answers": {m: modes[m][0] for m in modes},
                "scores": scores,
            })
            print(f"{q['id']} selected={[c['id'] for c in selected]} "
                  f"C={scores['c_global']} V={scores['vector']} H={scores['hybrid']}")
    finally:
        graph.close()

    def avg(mode, key):
        return round(sum(r["scores"][mode].get(key, 0) for r in rows) / len(rows), 2)

    summary = {}
    for mode in ("vector", "hybrid", "c_global"):
        summary[mode] = {
            "coverage": avg(mode, "coverage"),
            "correctness": avg(mode, "correctness"),
            "faithfulness": avg(mode, "faithfulness"),
            "avg_ms": round(sum(r["latency_ms"][mode] for r in rows) / len(rows), 1),
        }

    payload = {
        "meta": {"questions": len(rows), "topk": args.topk, "communities_file": str(COMMUNITIES),
                 "build_stats": data.get("stats"), "community_llm": data.get("llm")},
        "summary": summary,
        "llm": llm.stats(),
        "rows": rows,
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# GraphRAG C 试点对比结果\n",
             f"- 问题数：{len(rows)}（全局主题题）；每路 top_k={args.topk}；模型 `{llm.model}`",
             f"- C 图谱：{data['stats']}",
             f"- 抽取阶段 token：约 110,816（71 calls）；社区摘要：{data['llm']['total_tokens']} tokens（20 calls）\n",
             "## 平均分（0–5，LLM judge，同模型评审，仅作相对参考）\n",
             "| 模式 | Coverage | Correctness | Faithfulness | 平均 ms |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for mode in ("vector", "hybrid", "c_global"):
        s = summary[mode]
        lines.append(f"| {mode} | {s['coverage']:.2f} | {s['correctness']:.2f} | {s['faithfulness']:.2f} | {s['avg_ms']} |")
    lines.append("\n## 逐题\n")
    lines.append("| ID | 问题 | C 选中社区 | C 分数(cov/cor/fai) | Vector 分数 | Hybrid 分数 |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for r in rows:
        def fmt(m):
            s = r["scores"][m]
            return f"{s.get('coverage',0)}/{s.get('correctness',0)}/{s.get('faithfulness',0)}"
        lines.append(f"| {r['id']} | {r['q'][:34]} | {','.join(r['selected_communities'])} | "
                     f"{fmt('c_global')} | {fmt('vector')} | {fmt('hybrid')} |")
    OUT_REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nJSON: {OUT_JSON}\nReport: {OUT_REPORT}")


if __name__ == "__main__":
    main()
