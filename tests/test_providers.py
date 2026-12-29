"""Exercise the wire contract without using a real key, network, or provider SDK."""

import http.client
import json
import ssl
from pathlib import Path

import pytest

from trustqa import providers as api
from trustqa.questions import load_questions
from trustqa.storage import encode

DS, QW = api.PROVIDERS.values()
KEY = "sk-" + "z" * 29
CONTENT = '{"action":"answer","text":"安培","confidence":0.95}'


def body(content=CONTENT, finish="stop", model=DS.name, **fields):
    return encode(
        {
            "model": model,
            "choices": [
                {
                    "message": {"content": content, "reasoning_content": "private"},
                    "finish_reason": finish,
                }
            ],
            "usage": {
                "prompt_tokens": 151,
                "completion_tokens": 19,
                "total_tokens": 170,
                "prompt_cache_hit_tokens": 16,
            },
            "system_fingerprint": "version-4",
            **fields,
        }
    ).encode()


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    def no_connection(*args, **kwargs):
        pytest.fail("tests must not connect")

    monkeypatch.setattr(http.client, "HTTPSConnection", no_connection)
    for provider in (DS, QW):
        monkeypatch.delenv(provider.env, raising=False)


def test_credentials_are_labeled_local_and_never_printed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    file = Path("APIs.txt")
    with pytest.raises(ValueError, match="凭据"):
        api.credential(DS)
    monkeypatch.setenv(DS.env, KEY)
    assert api.credential(DS) == KEY
    second = "sk-" + "q" * 25
    monkeypatch.setenv(QW.env, KEY)
    file.write_text(f"\ufeff千问 API 密钥： {second}\ndeePseek API 密钥: {KEY}\n", encoding="utf-8")
    assert api.credential(QW) == second and api.credential(DS) == KEY
    file.write_text(f"千问 API密钥：{second}\n千问 API密钥：{KEY}", encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        api.credential(QW)
    assert KEY not in str(exc.value) and second not in str(exc.value)
    file.write_bytes(b"\xff")
    with pytest.raises(ValueError, match="UTF-8"):
        api.credential(DS)


def test_no_formal_question_can_be_sent():
    q = load_questions(Path("data/test.jsonl"), "test")[0]
    with pytest.raises(ValueError, match="开发集"):
        api.payload(q, "system", DS.name, {})


@pytest.mark.parametrize("provider", [DS, QW])
def test_independent_context_and_fixed_destination(provider, monkeypatch):
    connections = []

    class Connection:
        def __init__(self, host, timeout, context):
            assert timeout == 18 and host == provider.host and context.check_hostname
            connections.append(self)

        def request(self, method, path, body, headers):
            assert (method, path) == ("POST", provider.path)
            assert headers["Authorization"] == "Bearer " + KEY
            assert KEY.encode() not in body
            self.sent = json.loads(body)

        def getresponse(self):
            return self

        status = 200

        def read(self, n):
            return body(model=provider.name)

        def close(self):
            self.closed = True

    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    monkeypatch.setattr(
        ssl, "create_default_context", lambda: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    )
    for q in load_questions(Path("data/dev.jsonl"), "dev"):
        data = api.payload(
            q, "json test", provider.name, {"temperature": 0, "max_output_tokens": 256}
        )
        result = api.complete(data, KEY, 18)
        assert result["actual_model"] == provider.name and result["raw_response"] == CONTENT
        assert connections[-1].closed and connections[-1].sent == data
        system, user = data["messages"]
        assert system == {"role": "system", "content": "json test"} and user["role"] == "user"
        expected = {"scenario": q.scenario, "question": q.question}
        if q.scenario == "grounded":
            expected["context"] = q.context
        assert json.loads(user["content"]) == expected
        assert (
            "tools" not in data
            and not data["stream"]
            and data["response_format"] == {"type": "json_object"}
        )
        if provider == DS:
            assert data["thinking"] == {"type": "disabled"}
        else:
            assert data["enable_thinking"] is data["enable_search"] is False
    assert len(connections) == 12


def test_only_visible_response_and_approved_metadata():
    response = api._extract(body(id=KEY, other="hidden"), KEY)
    assert response["usage"] == {
        "prompt_tokens": 151,
        "completion_tokens": 19,
        "total_tokens": 170,
        "cached_tokens": 16,
    }
    assert response["system_fingerprint"] == "version-4"
    assert not response["error"]
    assert all(s not in encode(response) for s in ("hidden", "private", KEY))
    data = api._extract(body(system_fingerprint=KEY), KEY)
    assert data["system_fingerprint"] is None and KEY not in encode(data)


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (body(content=KEY), "sensitive"),
        (body(content="sk-" + "y" * 37), "sensitive"),
        (body(content=None), "empty_response"),
        (body(content=" "), "empty_response"),
        (body(model=KEY), "missing_model"),
        (body(model=None), "missing_model"),
        (body(finish="length"), "length"),
        (body(finish="content_filter"), "filtered"),
        (body(finish="tool_calls"), "unexpected_finish"),
        (b"{", "invalid_envelope"),
        (b'{"choices":[]}', "invalid_envelope"),
        (b'{"id":1,"id":2}', "invalid_envelope"),
        (b"[]", "invalid_envelope"),
    ],
)
def test_bad_completion_is_not_a_fresh_sample(data, reason):
    row = api._extract(data, KEY)
    assert row["error"] == reason and reason not in api.RETRYABLE
    assert KEY not in encode(row)
    if reason == "sensitive":
        assert row["raw_response"] is None


@pytest.mark.parametrize(
    "raw",
    [
        None,
        [],
        {},
        {"prompt_tokens": False, "completion_tokens": 2},
        {"prompt_tokens": 2, "completion_tokens": -1},
        {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 7},
    ],
)
def test_usage_does_not_fabricate_missing_counts(raw):
    assert api._usage(raw) is None


def test_cache_hints():
    raw = {
        "prompt_tokens": 110,
        "completion_tokens": 22,
        "prompt_tokens_details": {"cached_tokens": 15},
    }
    assert api._usage(raw)["cached_tokens"] == 15
    assert api._usage({**raw, "prompt_cache_hit_tokens": 0})["cached_tokens"] == 0
    assert api._usage({**raw, "prompt_cache_hit_tokens": 111})["cached_tokens"] is None


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, "auth"),
        (403, "auth"),
        (402, "billing"),
        (429, "rate_limit"),
        (408, "timeout"),
        (404, "bad_endpoint"),
        (503, "server"),
        (302, "redirect"),
        (400, "bad_request"),
        (TimeoutError, "timeout"),
        (ssl.SSLError, "tls"),
        (http.client.HTTPException, "connection"),
        (OSError, "connection"),
        (200, "response_too_large"),
    ],
)
def test_http_errors_never_store_a_provider_body_or_follow_redirects(monkeypatch, status, expected):
    closed = []

    class Reply:
        def __init__(self, *args, **kwargs):
            self.status = status

        def request(self, *args, **kwargs):
            if not isinstance(status, int):
                raise status(KEY)

        def getresponse(self):
            return self

        def read(self, n):
            assert status == 200
            return b"x" * n

        def close(self):
            closed.append(True)

    monkeypatch.setattr(http.client, "HTTPSConnection", Reply)
    monkeypatch.setattr(ssl, "create_default_context", lambda: None)
    result = api.complete({"model": DS.name}, KEY, 10)
    assert result["error"] == expected and KEY not in encode(result)
    assert result["raw_response"] is None and closed == [True]
