"""kg_v2 LLM 客户端：从环境变量读取配置，不落盘。

实验性试点，不参与在线检索链路。
需要环境变量 DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL；模型名可选 KG_V2_MODEL。
"""
import json
import os


class LLM:
    def __init__(self, model=None, timeout=120):
        from openai import OpenAI

        self.api_key = os.getenv("DEEPSEEK_API_KEY")
        self.base_url = os.getenv("DEEPSEEK_BASE_URL")
        self.model = model or os.getenv("KG_V2_MODEL") or "deepseek-chat"
        if not self.api_key or not self.base_url:
            raise RuntimeError("未设置环境变量 DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL")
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
