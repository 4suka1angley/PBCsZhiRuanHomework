"""Small HTTPS adapters for the two selected providers. No SDK, tool calls or redirects."""

import http.client
import json
import os
import re
import ssl
from dataclasses import dataclass
from pathlib import Path

from .questions import Question
from .records import unique_keys
from .storage import encode

RETRYABLE = frozenset({"timeout", "connection", "rate_limit", "server", "interrupted"})
FATAL = frozenset(
    {"auth", "billing", "bad_request", "redirect", "bad_endpoint", "tls", "sensitive"}
)
TOKEN = re.compile(r"sk-[a-zA-Z0-9_.-]{16,}")
ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,100}")


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    env: str
    host: str
    path: str
    rates: tuple[str, str, str]  # CNY per million: fresh input, cached input, output
    price_url: str
    options: dict

    def public(self) -> dict:
        return {
            "model": self.name,
            "provider": self.label,
            "endpoint": "https://" + self.host + self.path,
            "rates": dict(zip(("input", "cached", "output"), self.rates, strict=True)),
            "price_url": self.price_url,
            "options": self.options,
        }


PROVIDERS = {
    "deepseek-flash": Provider(
        "deepseek-flash",
        "DeepSeek",
        "DEEPSEEK_API_KEY",
        "api.deepseek.com",
        "/chat/completions",
        ("2", "0.04", "8"),
        "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/",
        {"thinking": {"type": "disabled"}},
    ),
    "qwen-flash": Provider(
        "qwen-flash",
        "千问",
        "DASHSCOPE_API_KEY",
        "dashscope.aliyuncs.com",
        "/compatible-mode/v1/chat/completions",
        ("0.15", "0.03", "1.5"),
        "https://help.aliyun.com/zh/model-studio/qwen-flash",
        {"enable_thinking": False, "enable_search": False},
    ),
}


def credential(provider: Provider) -> str:
    """Read a single labeled credential only at dispatch time. Never put it in a plan."""
    path = Path("APIs.txt")
    values = []
    if path.is_file():
        try:
            source = path.read_text(encoding="utf-8-sig")
        except UnicodeError:
            raise ValueError("APIs.txt 需要使用 UTF-8 编码") from None
        for line in source.splitlines():
            left, sep, right = line.replace("：", ":").partition(":")
            if sep and "".join(left.split()).casefold() == (provider.label + "API密钥").casefold():
                values.append(right.strip())
    if not values:
        values.append(os.environ.get(provider.env, "").strip())
    if len(values) != 1 or not TOKEN.fullmatch(values[0]):
        raise ValueError(
            f"{provider.label} 的凭据缺失、重复或格式错误，请检查本地文件或 {provider.env}"
        )
    return values[0]


def payload(q: Question, system: str, model: str, settings: dict) -> dict:
    from .pipeline import request_for

    if q.split != settings.get("split", "dev") or q.split not in ("dev", "test"):
        raise ValueError("开发集与正式集必须使用各自的运行配置")
    public = request_for(q, system)
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": public["system"]},
            {"role": "user", "content": encode(public["user"])},
        ],
        "temperature": settings["temperature"],
        "max_tokens": settings["max_output_tokens"],
        "response_format": {"type": "json_object"},
        "stream": False,
        **PROVIDERS[model].options,
    }


def _usage(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    prompt, completion = raw.get("prompt_tokens"), raw.get("completion_tokens")
    if any(type(x) is not int or x < 0 for x in (prompt, completion)) or not prompt:
        return None
    total = raw.get("total_tokens", prompt + completion)
    if type(total) is not int or total != prompt + completion:
        return None
    details = raw.get("prompt_tokens_details")
    cached = raw.get("prompt_cache_hit_tokens")
    if cached is None and isinstance(details, dict):
        cached = details.get("cached_tokens")
    if type(cached) is not int or not 0 <= cached <= prompt:
        cached = None
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
        "cached_tokens": cached,
    }


def _status(code: int) -> str:
    if code in (401, 403):
        return "auth"
    if code == 402:
        return "billing"
    if code == 429:
        return "rate_limit"
    if code == 408:
        return "timeout"
    if code == 404:
        return "bad_endpoint"
    if 500 <= code < 600:
        return "server"
    if 300 <= code < 400:
        return "redirect"
    return "bad_request"


def failed(error: str, status: int | None = None) -> dict:
    return {
        "error": error,
        "http_status": status,
        "raw_response": None,
        "actual_model": None,
        "finish_reason": None,
        "usage": None,
        "system_fingerprint": None,
    }


def _identifier(value: object) -> str | None:
    if isinstance(value, str) and ALIAS.fullmatch(value) and not TOKEN.search(value):
        return value
    return None


def _extract(body: bytes, key: str) -> dict:
    """Only store the public completion and explicitly approved metadata."""
    row = failed("invalid_envelope", 200)
    try:
        data = json.loads(body, object_pairs_hook=unique_keys)
        if not isinstance(data, dict):
            return row
        row["usage"] = _usage(data.get("usage"))
        row["actual_model"] = _identifier(data.get("model"))
        row["system_fingerprint"] = _identifier(data.get("system_fingerprint"))
        choice = data["choices"][0]
        finish = _identifier(choice.get("finish_reason"))
        row["finish_reason"] = finish
        content = choice["message"].get("content")
        if isinstance(content, str):
            content.encode("utf-8")
            if key in content or TOKEN.search(content):
                row["error"] = "sensitive"
                return row
            row["raw_response"] = content
        if finish == "length":
            row["error"] = "length"
        elif finish in ("content_filter", "safety"):
            row["error"] = "filtered"
        elif finish != "stop":
            row["error"] = "unexpected_finish"
        elif not row["actual_model"]:
            row["error"] = "missing_model"
        elif not isinstance(content, str) or not content.strip():
            row["error"] = "empty_response"
        else:
            row["error"] = None
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        pass
    return row


def complete(request: dict, key: str, timeout: int) -> dict:
    """Fixed destinations keep each secret bound to its provider. No body on HTTP errors."""
    provider = PROVIDERS[request["model"]]
    conn = http.client.HTTPSConnection(
        provider.host, timeout=timeout, context=ssl.create_default_context()
    )
    try:
        conn.request(
            "POST",
            provider.path,
            body=encode(request).encode(),
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            return failed(_status(response.status), response.status)
        data = response.read(1_048_577)
        if len(data) > 1_048_576:
            return failed("response_too_large", 200)
        return _extract(data, key)
    except TimeoutError:
        return failed("timeout")
    except ssl.SSLError:
        return failed("tls")
    except (OSError, http.client.HTTPException):
        return failed("connection")
    finally:
        conn.close()
