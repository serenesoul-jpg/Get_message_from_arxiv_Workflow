#!/usr/bin/env python3
"""Small OpenAI-compatible Chat Completions client.

The project uses an internal proxy endpoint. Keep real API keys in environment
variables or a local .env file, never in source control.
"""

from __future__ import annotations

import json
import os
import ssl
import time
from dataclasses import dataclass
from http.client import RemoteDisconnected
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = "https://openai-proxy.miracleplus.com"

def build_ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def load_dotenv(path: Path = Path(".env")) -> None:
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass
class ChatModelConfig:
    api_key: str
    model: str
    base_url: str = DEFAULT_BASE_URL
    timeout: int = 60
    retries: int = 2
    sleep_seconds: float = 1.5

    @classmethod
    def from_env(cls, key_env: str, model_env: str, default_model: str = "") -> "ChatModelConfig":
        load_dotenv()
        api_key = os.environ.get(key_env, "").strip()
        model = os.environ.get(model_env, default_model).strip()
        base_url = os.environ.get("OPENAI_PROXY_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/")
        if not api_key:
            raise RuntimeError(f"Missing required environment variable: {key_env}")
        if not model:
            raise RuntimeError(f"Missing required environment variable: {model_env}")
        retries = int(os.environ.get("OPENAI_PROXY_RETRIES", "2"))
        sleep_seconds = float(os.environ.get("OPENAI_PROXY_RETRY_SLEEP_SECONDS", "1.5"))
        timeout = int(os.environ.get("OPENAI_PROXY_TIMEOUT_SECONDS", "60"))
        return cls(api_key=api_key, model=model, base_url=base_url, timeout=timeout, retries=retries, sleep_seconds=sleep_seconds)


class ChatCompletionClient:
    def __init__(self, config: ChatModelConfig) -> None:
        self.config = config

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.4,
        max_tokens: int = 1600,
        response_format: dict[str, str] | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format:
            payload["response_format"] = response_format

        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            f"{self.config.base_url}/v1/chat/completions",
            data=data,
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        last_error: Exception | None = None
        for attempt in range(1, self.config.retries + 1):
            try:
                with urlopen(request, timeout=self.config.timeout, context=build_ssl_context()) as response:
                    body = response.read().decode("utf-8", errors="replace")
                parsed = json.loads(body)
                return parsed["choices"][0]["message"]["content"].strip()
            except HTTPError as exc:
                try:
                    error_body = exc.read().decode("utf-8", errors="replace")[:1000]
                    last_error = RuntimeError(f"HTTP {exc.code}: {error_body}")
                except Exception:
                    last_error = exc
                if attempt < self.config.retries:
                    time.sleep(self.config.sleep_seconds)
            except (URLError, TimeoutError, RemoteDisconnected, ConnectionResetError, ssl.SSLError, KeyError, json.JSONDecodeError) as exc:
                last_error = exc
                if attempt < self.config.retries:
                    time.sleep(self.config.sleep_seconds)

        raise RuntimeError(f"Chat completion request failed: {last_error}") from last_error


