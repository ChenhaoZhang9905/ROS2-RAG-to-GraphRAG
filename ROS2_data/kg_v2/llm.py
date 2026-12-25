"""kg_v2 LLM 客户端：从 EduAgent_Pro/.env.local 读取 Key，不落盘。"""
import json
import os
from pathlib import Path

DEFAULT_ENV_PATH = Path(
    os.getenv("EDUAGENT_ENV_LOCAL", r"C:/HeiMaCode/RAG/teacher's/EduAgent_Pro/.env.local")
)


def load_env(path=None):
    p = Path(path or DEFAULT_ENV_PATH)
    env = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


class LLM:
    def __init__(self, model=None, timeout=120):
        from openai import OpenAI

        env = load_env()
        self.api_key = env.get("DEEPSEEK_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
        self.base_url = env.get("DEEPSEEK_BASE_URL") or os.getenv("DEEPSEEK_BASE_URL")
        self.model = model or env.get("KG_V2_MODEL") or "deepseek-chat"
        if not self.api_key or not self.base_url:
            raise RuntimeError("未找到 DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL")
        self.client = OpenAI(api_key=self.api_key, base_url=self.base_url, timeout=timeout)
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def chat_json(self, prompt, system=None, max_tokens=2500, temperature=0):
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        resp = self.client.chat.completions.create(
            model=self.model, messages=messages, max_tokens=max_tokens,
            temperature=temperature, response_format={"type": "json_object"},
        )
        self.calls += 1
        if resp.usage:
            self.prompt_tokens += resp.usage.prompt_tokens or 0
            self.completion_tokens += resp.usage.completion_tokens or 0
        text = (resp.choices[0].message.content or "").strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            start, end = text.find("{"), text.rfind("}")
            if start >= 0 and end > start:
                return json.loads(text[start:end + 1])
            raise

    def stats(self):
        return {
            "model": self.model, "calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.prompt_tokens + self.completion_tokens,
        }
