"""查询理解包：意图识别 + 问题改写。

按 ROS 2 场景设计：
- 意图识别覆盖 ROS 2 六类意图（规则优先，可解释、可测试）
- 改写支持四种策略（direct / subquery / backtracking / hyde），默认规则优先，
  LLM 仅作为可选增强
- 不硬编码任何 API Key
"""
from .intent import IntentClassifier, IntentResult, INTENTS
from .rewriter import QueryRewriter, RewriteResult
from .pipeline import ROS2Pipeline

__all__ = [
    "IntentClassifier",
    "IntentResult",
    "INTENTS",
    "QueryRewriter",
    "RewriteResult",
    "ROS2Pipeline",
]
