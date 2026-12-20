"""Direct OpenRouter chat-completions call. No SDK."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from logic import complete_with_fallback, parse_action

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def parse_model_json(content: str) -> dict:
    text = content.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    return json.loads(text)


def post_chat(api_key: str, model: str, messages: list[dict], *, timeout: int = 60, opener=None) -> str:
    body = json.dumps({"model": model, "messages": messages}).encode("utf-8")
    request = urllib.request.Request(
        OPENROUTER_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"OpenRouter HTTP {exc.code}: {detail}") from exc
    return payload["choices"][0]["message"]["content"]


class OpenRouterModel:
    """Model adapter DirectoryRunner.complete() expects."""

    def __init__(self, api_key: str, model: str, fallback: str, *, opener=None) -> None:
        self.api_key = api_key
        self.model = model
        self.fallback = fallback
        self.opener = opener

    def complete(self, messages: list[dict]) -> dict:
        def call(model: str, payload: list[dict]) -> dict:
            content = post_chat(self.api_key, model, payload, opener=self.opener)
            return parse_action(parse_model_json(content))

        action = complete_with_fallback(self.model, self.fallback, messages, call)
        return {
            "action": action.kind,
            "selector": action.selector,
            "value": action.value,
            "reason": action.reason,
        }
