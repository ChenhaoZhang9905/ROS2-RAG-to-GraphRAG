"""ROS 2 查询意图识别。

接口借鉴 edu_rag/rag_qa/core/query_classifier.py 的 QueryClassifier，
但默认使用规则实现，原因：
1. 旧模型是教育域二分类（通用知识 / 专业咨询），不能区分 ROS 2 的六类意图；
2. 没有 ROS 2 意图标注数据，规则可解释、可测试、零额外模型体积；
3. 后续如果积累了标注数据，可训练 ROS 2 版 BERT 并替换 classify() 后端。

意图类别：
    concept_explain    概念解释（是什么 / 原理 / 区别）
    version_change     版本变更（移除 / 弃用 / 新增 / 哪个版本）
    error_diagnosis    报错诊断（错误码 / 异常 / 失败 / 崩溃）
    config_howto       配置与用法（参数 / 插件 / 启动 / 怎么配置）
    dependency_impact  依赖与影响（依赖 / 被谁用 / 影响面）
    doc_lookup         文档定位（命令 / 章节 / 教程）
    unknown            无法判断
"""
from dataclasses import dataclass, field
import re
from typing import List, Optional

INTENTS = (
    "concept_explain",
    "version_change",
    "error_diagnosis",
    "config_howto",
    "dependency_impact",
    "doc_lookup",
    "unknown",
)

DISTRO_RE = re.compile(r"\b(rolling|jazzy|humble|iron|foxy|galactic)\b", re.I)
VERSION_RE = re.compile(r"\b\d+\.\d+(?:\.\d+)?\b")
ERROR_SYMBOL_RE = re.compile(
    r"^(?:TF_[A-Z0-9_]+|RCL[A-Z0-9_]*|[A-Z][A-Z0-9]*_[A-Z0-9_]+|[EeFf]\d{3,5})$"
)

ERROR_KEYWORDS = [
    "error", "errors", "报错", "错误", "异常", "失败", "故障", "故障码", "报警", "报什么码",
    "死锁", "超时", "崩溃", "段错误", "数据竞争", "竞争", "内存泄漏", "空指针", "卡死", "忽略",
    "cpu 占用高", "cpu占用高", "uaf", "use-after-free", "data race",
    "high cpu usage", "segfault", "segmentation fault",
    "fail", "fails", "failed", "failure", "crash", "crashes", "crashed", "exception", "traceback",
    "warning", "日志", "log", "bug", "issue", "problem", "stuck", "deadlock", "lock-order",
    "timeout", "timed out", "ignores", "ignore", "not working", "doesn't work",
    "does not work", "abort", "aborts", "slow", "recomputation", "recompute",
    "race condition", "inversion", "tf_old_data", "tf_old_timestamp",
    "rclcpp_error", "rcl_error",
]

VERSION_KEYWORDS = [
    "版本", "移除", "删除", "弃用", "新增", "引入", "变更", "改名", "迁移", "升级",
    "deprecated", "deprecate", "deprecation", "removed", "remove", "removes",
    "introduced", "introduce", "changed in", "added in", "renamed", "migration",
    "migrate", "which version", "release", "changelog", "breaking change",
]

DEPENDENCY_KEYWORDS = [
    "依赖", "被谁", "影响", "依赖关系", "depends", "depend", "dependency",
    "dependencies", "impact", "used by", "which packages use", "who uses",
]

CONFIG_STRONG_KEYWORDS = [
    "怎么配置", "如何配置", "配置", "设置", "怎么用", "如何使用", "用法", "启动",
    "configure", "configuration", "config", "how to set", "how to configure",
    "how to use", "launch", "yaml", "params file", "parameter file",
]

CONCEPT_STRONG_KEYWORDS = [
    "是什么", "什么是", "原理", "区别", "差异", "对比", "比较", "解释", "定义",
    "what is", "what are", "how are", "how does", "why", "difference", "compare",
    "concept", "overview", "meaning",
]

WEAK_CONFIG_KEYWORDS = ["parameter", "parameters", "参数", "plugin", "plugins", "插件"]

WEAK_CONCEPT_KEYWORDS = [
    "node", "nodes", "topic", "topics", "service", "services", "action", "actions",
    "lifecycle", "tf2", "qos", "dds", "costmap", "behavior tree", "executor",
    "middleware", "rmw", "rclcpp", "rclpy", "frame", "transform",
]

DOC_KEYWORDS = [
    "文档", "章节", "命令", "cli", "ros2 run", "ros2 launch", "tutorial", "tutorials",
    "guide", "documentation", "doc", "reference",
]


def _has(text: str, kw: str) -> bool:
    """英文按词边界匹配，中文按子串匹配。"""
    if re.search(r"[A-Za-z]", kw):
        pattern = r"(?<![A-Za-z0-9_])" + re.escape(kw) + r"(?![A-Za-z0-9_])"
        return re.search(pattern, text) is not None
    return kw in text


def _matches(text: str, keywords: List[str]) -> List[str]:
    return [kw for kw in keywords if _has(text, kw)]


def _is_error_symbol(symbol: str) -> bool:
    return bool(ERROR_SYMBOL_RE.match(symbol.strip()))


@dataclass
class IntentResult:
    intent: str
    confidence: float
    signals: List[str] = field(default_factory=list)
    distros: List[str] = field(default_factory=list)
    versions: List[str] = field(default_factory=list)
    entities: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "intent": self.intent,
            "confidence": self.confidence,
            "signals": self.signals,
            "distros": self.distros,
            "versions": self.versions,
            "entities": self.entities,
        }


class IntentClassifier:
    """规则优先的 ROS 2 意图分类器。"""

    def classify(self, query: str, symbols: Optional[List[str]] = None) -> IntentResult:
        text = (query or "").strip()
        lower = text.lower()
        symbols = list(symbols or [])

        distros = []
        for m in DISTRO_RE.finditer(lower):
            d = m.group(1).lower()
            if d not in distros:
                distros.append(d)

        versions = []
        for v in VERSION_RE.findall(text):
            if v not in versions:
                versions.append(v)

        error_hits = _matches(lower, ERROR_KEYWORDS)
        version_hits = _matches(lower, VERSION_KEYWORDS)
        dep_hits = _matches(lower, DEPENDENCY_KEYWORDS)
        config_hits = _matches(lower, CONFIG_STRONG_KEYWORDS)
        concept_hits = _matches(lower, CONCEPT_STRONG_KEYWORDS)
        weak_config_hits = _matches(lower, WEAK_CONFIG_KEYWORDS)
        weak_concept_hits = _matches(lower, WEAK_CONCEPT_KEYWORDS)
        doc_hits = _matches(lower, DOC_KEYWORDS)
        error_symbols = [s for s in symbols if _is_error_symbol(s)]

        if error_hits or error_symbols:
            signals = error_hits + [f"symbol:{s}" for s in error_symbols]
            score = 2 + len(error_hits) + len(error_symbols)
            return IntentResult("error_diagnosis", _confidence(score), signals, distros, versions, symbols)

        if version_hits or versions:
            signals = version_hits + ([f"version:{v}" for v in versions] if versions else [])
            score = 2 + len(version_hits) + (1 if versions else 0)
            return IntentResult("version_change", _confidence(score), signals, distros, versions, symbols)

        if dep_hits:
            return IntentResult(
                "dependency_impact", _confidence(2 + len(dep_hits)), dep_hits, distros, versions, symbols
            )

        if config_hits:
            return IntentResult(
                "config_howto", _confidence(2 + len(config_hits)), config_hits, distros, versions, symbols
            )

        if concept_hits:
            return IntentResult(
                "concept_explain", _confidence(2 + len(concept_hits)), concept_hits, distros, versions, symbols
            )

        if weak_concept_hits:
            return IntentResult(
                "concept_explain", _confidence(1 + len(weak_concept_hits)), weak_concept_hits, distros, versions, symbols
            )

        if weak_config_hits:
            return IntentResult(
                "config_howto", _confidence(1 + len(weak_config_hits)), weak_config_hits, distros, versions, symbols
            )

        if doc_hits:
            return IntentResult(
                "doc_lookup", _confidence(1 + len(doc_hits)), doc_hits, distros, versions, symbols
            )

        return IntentResult("unknown", 0.3, [], distros, versions, symbols)


def _confidence(score: int) -> float:
    return round(min(0.95, 0.5 + 0.1 * score), 2)
