"""问题改写：规则优先，LLM 可选。

策略沿用 edu_rag/strategy_selector.py 的四种：
    direct / hyde / subquery / backtracking

与旧实现的区别：
1. 默认不调用 LLM，避免每条查询都付出一次 LLM 调用的延迟和成本；
2. 报错、版本类查询强制 direct，避免改写破坏 TF_OLD_DATA、版本号等符号；
3. LLM 只在显式开启且配置了环境变量时启用，失败自动回退规则；
4. 不硬编码 API Key。
"""
from dataclasses import dataclass, field
import os
import re
from typing import List, Optional

from .prompts import BACKTRACK_PROMPT, HYDE_PROMPT, STRATEGY_PROMPT, SUBQUERY_PROMPT


@dataclass
class RewriteResult:
    strategy: str
    queries: List[str]
    notes: List[str] = field(default_factory=list)
    used_llm: bool = False

    def to_dict(self) -> dict:
        return {
            "strategy": self.strategy,
            "queries": self.queries,
            "notes": self.notes,
            "used_llm": self.used_llm,
        }


class LLMClient:
    """OpenAI 兼容接口的最小客户端；无 Key 时不初始化。"""

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None,
                 model: Optional[str] = None, timeout: float = 20.0):
        self.api_key = api_key or os.getenv("LLM_API_KEY") or os.getenv("DASHSCOPE_API_KEY")
        self.base_url = base_url or os.getenv("LLM_BASE_URL") or "https://dashscope.aliyuncs.com/compatible-mode/v1"
        self.model = model or os.getenv("LLM_MODEL") or "qwen-plus"
        self.timeout = timeout
        if not self.api_key:
            raise RuntimeError("未配置 LLM_API_KEY / DASHSCOPE_API_KEY")
        try:
            from openai import OpenAI
        except ImportError as e:
            raise RuntimeError("未安装 openai 依赖") from e
        self._client = OpenAI(api_key=self.api_key, base_url=self.base_url, timeout=timeout)

    def chat(self, prompt: str, temperature: float = 0.0) -> str:
        resp = self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": "你是一个严谨的 ROS 2 技术文档助手，只按用户要求输出结果。"},
                {"role": "user", "content": prompt},
            ],
            temperature=temperature,
        )
        if not resp.choices:
            return ""
        return (resp.choices[0].message.content or "").strip()


class QueryRewriter:
    def __init__(self, enable_llm: bool = False, llm_client: Optional[LLMClient] = None):
        self.enable_llm = enable_llm
        self.llm = llm_client
        self.llm_error: Optional[str] = None
        if enable_llm and self.llm is None:
            try:
                self.llm = LLMClient()
            except Exception as e:  # 无 Key / 无依赖时静默回退规则
                self.llm_error = str(e)
                self.llm = None

    def rewrite(self, query: str, intent) -> RewriteResult:
        q = (query or "").strip()
        intent_name = getattr(intent, "intent", str(intent))

        if intent_name in ("error_diagnosis", "version_change"):
            return RewriteResult(
                "direct", [q],
                ["报错/版本查询保持原查询，避免改写破坏错误码或版本号"],
                False,
            )

        if self.enable_llm and self.llm is not None:
            try:
                res = self._llm_rewrite(q, intent_name)
                if res is not None:
                    return res
            except Exception as e:
                self.llm_error = str(e)

        subqueries = self._rule_subqueries(q)
        if len(subqueries) >= 2:
            return RewriteResult("subquery", subqueries, ["规则拆分为子查询"], False)

        simplified = self._rule_backtrack(q)
        if simplified and simplified != q and len(q) >= 16:
            return RewriteResult("backtracking", [simplified], ["规则回溯简化"], False)

        return RewriteResult("direct", [q], [], False)

    def _llm_rewrite(self, query: str, intent_name: str) -> Optional[RewriteResult]:
        raw = self.llm.chat(STRATEGY_PROMPT.format(query=query)).strip().lower()
        if "subquery" in raw or "子查询" in raw:
            strategy = "subquery"
        elif "hyde" in raw or "假设" in raw:
            strategy = "hyde"
        elif "backtrack" in raw or "回溯" in raw:
            strategy = "backtracking"
        else:
            strategy = "direct"

        if strategy == "direct":
            return RewriteResult("direct", [query], ["LLM 选择直接检索"], True)

        if strategy == "hyde":
            hypo = self._clean_llm_output(self.llm.chat(HYDE_PROMPT.format(query=query)))
            if len(hypo) >= 10:
                return RewriteResult("hyde", [hypo], ["LLM 生成假设答案用于检索"], True)
            return None

        if strategy == "subquery":
            text = self.llm.chat(SUBQUERY_PROMPT.format(query=query))
            subs = []
            for line in text.splitlines():
                line = re.sub(r"^\s*(?:[-*•]|\d+[.、)])\s*", "", line).strip()
                if line and len(line) >= 2:
                    subs.append(line)
            subs = subs[:4]
            if len(subs) >= 2:
                return RewriteResult("subquery", subs, ["LLM 拆分为子查询"], True)
            return None

        simple = self._clean_llm_output(self.llm.chat(BACKTRACK_PROMPT.format(query=query)))
        if simple and simple != query:
            return RewriteResult("backtracking", [simple], ["LLM 回溯简化"], True)
        return None

    @staticmethod
    def _clean_llm_output(text: str) -> str:
        s = (text or "").strip().strip('"').strip("“”").strip()
        s = re.sub(r"^(?:假设回答|简化问题|回答)\s*[:：]\s*", "", s)
        return s.strip()

    @staticmethod
    def _rule_subqueries(query: str) -> List[str]:
        q = re.sub(r"[？?。.!！]+$", "", query.strip()).strip()
        cues = ["区别", "差异", "对比", "比较", "分别", "vs", "versus", "compare", "difference"]
        if not any(c in q.lower() for c in cues):
            return []

        body = q
        for prefix in ["对比一下", "对比", "比较一下", "比较", "compare", "difference between", "differences between"]:
            if body.lower().startswith(prefix.lower()):
                body = body[len(prefix):].strip()
                break
        for suffix in ["有什么区别", "有何区别", "的区别是什么", "的差异是什么", "的区别", "的差异",
                       "的区别对比", "区别", "差异", "对比", "比较", "分别"]:
            if body.endswith(suffix):
                body = body[: -len(suffix)].strip()
                break

        parts = [p.strip() for p in re.split(r"\s*(?:和|与|以及)\s*", body) if p.strip()]
        if len(parts) == 2 and all(len(p) >= 2 for p in parts):
            return parts

        parts = [p.strip() for p in re.split(r"\s+(?:and|vs\.?|versus)\s+", body, flags=re.I) if p.strip()]
        if len(parts) == 2 and all(len(p) >= 2 for p in parts):
            return parts
        return []

    @staticmethod
    def _rule_backtrack(query: str) -> str:
        original = query.strip()
        s = original
        prefixes = [
            "请问", "我想知道", "我想问", "帮我看看", "帮我查一下", "帮我", "麻烦", "能否",
            "能不能", "可以", "请", "解释一下", "介绍一下", "说明一下", "please",
            "tell me", "i want to know",
        ]
        prefix_removed = False
        for _ in range(4):
            changed = False
            for prefix in prefixes:
                if s.lower().startswith(prefix.lower()):
                    s = s[len(prefix):].strip(" ，,：:")
                    changed = True
                    prefix_removed = True
                    break
            if not changed:
                break
        particle_removed = bool(re.search(r"(吗|呢)[？?]?$", s))
        s = re.sub(r"[？?。.!！]+$", "", s).strip()
        s = re.sub(r"(吗|呢)$", "", s).strip()
        if not prefix_removed and not particle_removed:
            return original
        return s if len(s) >= 4 else original
