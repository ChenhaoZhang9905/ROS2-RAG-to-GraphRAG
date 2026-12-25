"""GraphRAG C 试点：DeepSeek OpenAI-compatible 客户端，从环境变量读取配置，不落盘。

实验性试点，不参与在线检索链路。
需要环境变量 DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL；模型名可选 GRAPHRAG_MODEL。
"""
import json
import os


class LLM:
    def __init__(self, model=None, timeout=120):
        from openai import OpenAI

        self.api_key = os.getenv("DEEPSEEK_API_KEY")
        self.base_url = os.getenv("DEEPSEEK_BASE_URL")
        # deepseek-v4-flash 在该接口会把 token 全耗在 reasoning 上；C 试点用 deepseek-chat
        self.model = model or os.getenv("GRAPHRAG_MODEL") or "deepseek-chat"
        if not self.api_key or not self.base_url:
            raise RuntimeError("未设置环境变量 DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL")
        self.client = OpenAI(api_key=self.api_key, base_url=self.base_url, timeout=timeout)
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def chat(self, prompt, system=None, json_mode=False, max_tokens=2000, temperature=0):
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        kwargs = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        resp = self.client.chat.completions.create(**kwargs)
        self.calls += 1
        if resp.usage:
            self.prompt_tokens += resp.usage.prompt_tokens or 0
            self.completion_tokens += resp.usage.completion_tokens or 0
        return (resp.choices[0].message.content or "").strip()

    def chat_json(self, prompt, system=None, max_tokens=2000, temperature=0):
        text = self.chat(prompt, system=system, json_mode=True,
                         max_tokens=max_tokens, temperature=temperature)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            start, end = text.find("{"), text.rfind("}")
            if start >= 0 and end > start:
                return json.loads(text[start:end + 1])
            raise

    def stats(self):
        return {
            "model": self.model,
            "calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.prompt_tokens + self.completion_tokens,
        }
