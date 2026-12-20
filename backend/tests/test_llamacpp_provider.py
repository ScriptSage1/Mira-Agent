"""llama.cpp provider against a small local HTTP server that answers like llama-server."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import fitz
import pytest

from app.ai import providers
from app.ai.providers import llamacpp_provider as lp
from app.ai.providers.base import (
    ContentPart,
    ModelOutputError,
    ModelRefusalError,
    ModelRequest,
    PermanentModelError,
    TransientModelError,
)
from app.services import qpaper

SCHEMA = {"type": "object", "properties": {"score": {"type": "number"}}, "required": ["score"]}


def _request(image: bool = True) -> ModelRequest:
    parts = [ContentPart("text", text="Rubric")] + ([ContentPart("image", image_png=b"\x89PNG")] if image else [])
    return ModelRequest(task="evaluate_question", system="You grade.", parts=parts, schema=SCHEMA)


def _completion(content: str, finish: str = "stop") -> dict:
    return {"model": r"C:\Users\someone\models\Tiny-VL-Q4.gguf",
            "choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3}}


@pytest.fixture
def server():
    state = {"props": {"modalities": {"vision": True}, "model_path": "/home/someone/Tiny-VL-Q4.gguf"},
             "status": 200, "reply": _completion('{"score": 1.5}'), "delay": 0, "headers": {}, "calls": []}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, data):
            raw = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(status)
            for k, v in state["headers"].items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            state["calls"].append({"path": self.path, "auth": self.headers.get("Authorization")})
            self._send(200, state["props"])

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["calls"].append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
            time.sleep(state["delay"])
            try:
                self._send(state["status"], state["reply"])
            except OSError:
                pass  # the client timed out and left

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{httpd.server_port}"
    yield state
    httpd.shutdown()
    httpd.server_close()


def test_request_and_parsed_answer(server, monkeypatch):
    monkeypatch.setattr(lp.settings, "llamacpp_api_key", "test-value")
    resp = lp.LlamaCppProvider(url=server["url"] + "/v1/").generate(_request())
    assert resp.data == {"score": 1.5} and resp.provider == "llamacpp"
    assert resp.model == "Tiny-VL-Q4"  # never the full path, which can hold a user name
    assert resp.usage == {"input_tokens": 12, "output_tokens": 3}
    call = server["calls"][-1]
    assert call["path"] == "/v1/chat/completions" and call["auth"] == "Bearer test-value"
    body = call["body"]
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    system, user = body["messages"]
    assert system["content"].startswith("You grade.") and '"score"' in system["content"]
    assert [p["type"] for p in user["content"]] == ["text", "image_url"]
    assert user["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "chat_template_kwargs" not in body and "model" not in body


def test_model_choice_and_thinking_switch(server, monkeypatch):
    monkeypatch.setattr(lp.settings, "llamacpp_thinking", "off")
    p = lp.LlamaCppProvider(url=server["url"], model="org/Some-Model:Q4")
    assert p.supports_vision and server["calls"][-1]["path"] == "/props?model=org%2FSome-Model%3AQ4"
    body = p.body(_request())
    assert body["model"] == "org/Some-Model:Q4" and body["chat_template_kwargs"] == {"enable_thinking": False}


def test_text_only_model_never_drops_an_image_silently(server):
    server["props"] = {"modalities": {"vision": False}}
    p = lp.LlamaCppProvider(url=server["url"])
    assert p.supports_vision is False
    with pytest.raises(ModelRefusalError):
        p.generate(_request())
    assert all("body" not in c for c in server["calls"])
    assert p.generate(_request(image=False)).data == {"score": 1.5}


def test_text_only_model_is_not_asked_about_a_scanned_paper(server):
    server["props"] = {"modalities": {"vision": False}}
    doc = fitz.open()
    doc.new_page()
    out = qpaper.extract_questions(doc.tobytes(), lp.LlamaCppProvider(url=server["url"]))
    assert out["method"] == "none" and "can't read images" in out["note"]
    assert all("body" not in c for c in server["calls"])


@pytest.mark.parametrize("content,finish", [('{"score": 1', "length"), ("not json", "stop"), ("[1]", "stop"), ("", "stop")])
def test_unusable_output(server, content, finish):
    server["reply"] = _completion(content, finish)
    with pytest.raises(ModelOutputError):
        lp.LlamaCppProvider(url=server["url"]).generate(_request())


def test_leading_thinking_is_ignored(server):
    server["reply"] = _completion('<think>{"score": 9}</think>\n{"score": 2}')
    assert lp.LlamaCppProvider(url=server["url"]).generate(_request()).data == {"score": 2}


@pytest.mark.parametrize("status,error,expected,hint", [
    (503, {"type": "unavailable_error", "message": "Loading model"}, TransientModelError, "loading"),
    (500, {"message": "boom"}, TransientModelError, "500"),
    (401, {"message": "Invalid API Key"}, PermanentModelError, "LLAMACPP_API_KEY"),
    (400, {"type": "exceed_context_size_error", "message": "too long"}, PermanentModelError, "-c"),
    (400, {"message": "bad field"}, PermanentModelError, "bad field"),
])
def test_server_errors(server, status, error, expected, hint):
    server["status"], server["reply"] = status, {"error": error}
    with pytest.raises(expected, match=hint):
        lp.LlamaCppProvider(url=server["url"]).generate(_request())


def test_redirects_are_not_followed(server):
    server["status"], server["headers"] = 307, {"Location": server["url"] + "/elsewhere"}
    with pytest.raises(PermanentModelError):
        lp.LlamaCppProvider(url=server["url"]).generate(_request())
    assert [c["path"] for c in server["calls"]] == ["/props", "/v1/chat/completions"]


def test_timeout_and_unreachable_server(server, monkeypatch):
    monkeypatch.setattr(lp.settings, "llamacpp_timeout_s", 0.1)
    server["delay"] = 0.4
    with pytest.raises(TransientModelError, match="in time"):
        lp.LlamaCppProvider(url=server["url"]).generate(_request())
    down = lp.LlamaCppProvider(url="http://127.0.0.1:1")
    with pytest.raises(TransientModelError, match="Start llama-server"):
        down.supports_vision  # noqa: B018 - a scan must be retried, not treated as unreadable
    assert down.model == "local model"


def test_bad_url_and_registry(monkeypatch):
    with pytest.raises(PermanentModelError):
        lp.LlamaCppProvider(url="127.0.0.1:8080")
    monkeypatch.setattr(providers.settings, "model_provider", "llamacpp")
    monkeypatch.setattr(providers, "_instance", None)
    p = providers.get_provider()
    assert isinstance(p, lp.LlamaCppProvider) and not p.is_mock
    monkeypatch.setattr(providers, "_instance", None)
