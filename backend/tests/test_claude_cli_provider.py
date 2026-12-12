"""Claude CLI provider: command line, input message, output parsing and error mapping (no real CLI runs)."""
from __future__ import annotations

import json
import subprocess

import pytest

from app.ai.providers import claude_cli_provider as cli
from app.ai.providers.base import (
    ContentPart,
    ModelOutputError,
    ModelRefusalError,
    ModelRequest,
    PermanentModelError,
    TransientModelError,
)

SCHEMA = {"type": "object", "properties": {"score": {"type": "number"}}, "required": ["score"]}


def _request() -> ModelRequest:
    return ModelRequest(task="evaluate_question", system="You grade.\nLine two with \"quotes\".",
                        parts=[ContentPart("text", text="Rubric here", cache=True),
                               ContentPart("image", image_png=b"\x89PNG-fake")], schema=SCHEMA)


def _events(*events: dict) -> str:
    return "\n".join(json.dumps(e) for e in events) + "\n"


INIT = {"type": "system", "subtype": "init", "model": "claude-sonnet-5-5", "tools": ["StructuredOutput"]}


@pytest.fixture
def run(monkeypatch, tmp_path):
    calls: list[dict] = []
    outcome: dict = {}

    def fake_run(cmd, **kw):
        calls.append({"cmd": cmd, **kw})
        if "raise" in outcome:
            raise outcome["raise"]
        return subprocess.CompletedProcess(cmd, outcome.get("rc", 0), outcome.get("stdout", ""), outcome.get("stderr", ""))

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    monkeypatch.setattr(cli.settings, "data_dir", tmp_path)
    provider = cli.ClaudeCliProvider(model="sonnet", effort="high", executable=str(tmp_path / "claude.exe"),
                                     tools="Read,Glob,Grep,Bash,PowerShell,WebSearch,WebFetch",
                                     allowed_tools="WebSearch,WebFetch")
    return provider, calls, outcome


def test_success_builds_a_locked_down_call_and_parses_structured_output(run):
    provider, calls, outcome = run
    outcome["stdout"] = _events(INIT, {"type": "result", "subtype": "success", "is_error": False,
                                       "structured_output": {"score": 4.5}, "result": "{\"score\": 4.5}",
                                       "usage": {"input_tokens": 10, "output_tokens": 20}, "total_cost_usd": 0.01})
    resp = provider.generate(_request())
    assert resp.data == {"score": 4.5}
    assert resp.model == "claude-sonnet-5-5" and resp.provider == "claude_cli"
    assert resp.usage["output_tokens"] == 20 and resp.usage["effort"] == "high"

    cmd = calls[0]["cmd"]
    flag = lambda name: cmd[cmd.index(name) + 1]  # noqa: E731
    assert flag("--model") == "sonnet" and flag("--effort") == "high"
    assert flag("--tools") == "Read,Glob,Grep,Bash,PowerShell,WebSearch,WebFetch"
    assert flag("--allowedTools") == "WebSearch,WebFetch"
    assert flag("--setting-sources") == "project"  # the user's own allow rules stay out
    assert "--strict-mcp-config" in cmd and "--no-session-persistence" in cmd
    # Passed intact (newlines and quotes included), plus the tool rules.
    assert flag("--system-prompt") == _request().system + cli.TOOL_RULES
    assert json.loads(flag("--json-schema")) == SCHEMA
    assert calls[0]["env"]["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
    assert calls[0]["cwd"].name == "claude-cli-workdir"

    msg = json.loads(calls[0]["input"])
    content = msg["message"]["content"]
    assert content[0] == {"type": "text", "text": "Rubric here"}
    assert content[1]["type"] == "image" and content[1]["source"]["media_type"] == "image/png"


def test_falls_back_to_json_in_the_result_text(run):
    provider, _, outcome = run
    outcome["stdout"] = _events(INIT, {"type": "result", "subtype": "success", "result": "{\"score\": 2}"})
    assert provider.generate(_request()).data == {"score": 2}


@pytest.mark.parametrize("result, expected", [
    ({"subtype": "success", "is_error": True, "result": "Not logged in · Please run /login"}, PermanentModelError),
    ({"subtype": "success", "is_error": True, "result": "Claude usage limit reached. Your limit will reset at 5pm"},
     TransientModelError),
    ({"subtype": "success", "is_error": True, "result": "API Error: 529 overloaded"}, TransientModelError),
    ({"subtype": "error_max_structured_output_retries", "is_error": True}, ModelOutputError),
    ({"subtype": "success", "stop_reason": "refusal", "result": ""}, ModelRefusalError),
    ({"subtype": "success", "result": "not json at all"}, ModelOutputError),
])
def test_failures_map_onto_provider_errors(run, result, expected):
    provider, _, outcome = run
    outcome["stdout"] = _events(INIT, {"type": "result", **result})
    with pytest.raises(expected):
        provider.generate(_request())


def test_usage_limit_waits_before_retrying(run):
    provider, _, outcome = run
    outcome["stdout"] = _events({"type": "result", "subtype": "success", "is_error": True,
                                 "result": "Claude usage limit reached."})
    with pytest.raises(TransientModelError) as e:
        provider.generate(_request())
    assert e.value.retry_after and e.value.retry_after >= 300


def test_no_result_event_and_timeouts(run):
    provider, _, outcome = run
    outcome.update(rc=1, stdout="", stderr="Invalid API key")
    with pytest.raises(PermanentModelError):
        provider.generate(_request())
    outcome.clear()
    outcome["raise"] = subprocess.TimeoutExpired("claude", 300)
    with pytest.raises(TransientModelError):
        provider.generate(_request())


def test_missing_cli_is_a_permanent_error(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "resolve_cli", lambda configured="": None)
    monkeypatch.setattr(cli.settings, "data_dir", tmp_path)
    with pytest.raises(PermanentModelError):
        cli.ClaudeCliProvider().generate(_request())


def test_windows_prefers_the_real_exe_behind_the_npm_shim(monkeypatch, tmp_path):
    shim = tmp_path / "claude.cmd"
    shim.write_text("@echo off")
    exe = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(cli.sys, "platform", "win32")
    assert cli.resolve_cli(str(shim)) == str(exe)
    assert cli.resolve_cli(str(exe)) == str(exe)


def test_registry_selects_the_cli_provider(monkeypatch, tmp_path):
    from app.ai import providers

    monkeypatch.setattr(providers.settings, "model_provider", "claude_cli")
    monkeypatch.setattr(providers, "_instance", None)
    p = providers.get_provider()
    assert isinstance(p, cli.ClaudeCliProvider) and not p.is_mock and p.supports_vision
    monkeypatch.setattr(providers, "_instance", None)


def test_tools_off_gives_a_bare_answer_only_call(run, tmp_path):
    provider, calls, outcome = run
    provider = cli.ClaudeCliProvider(executable=str(tmp_path / "claude.exe"), tools="none", allowed_tools="WebSearch")
    outcome["stdout"] = _events(INIT, {"type": "result", "subtype": "success", "structured_output": {"score": 1}})
    provider.generate(_request())
    cmd = calls[0]["cmd"]
    assert cmd[cmd.index("--tools") + 1] == "" and "--allowedTools" not in cmd
    assert cmd[cmd.index("--system-prompt") + 1] == _request().system


def test_tool_use_and_denials_are_recorded_by_name_only(run):
    provider, _, outcome = run
    outcome["stdout"] = _events(
        INIT,
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "WebSearch", "input": {"query": "MTTF definition"}}]}},
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "python -c 1"}}]}},
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "StructuredOutput", "input": {"score": 3}}]}},
        {"type": "result", "subtype": "success", "structured_output": {"score": 3},
         "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "python -c 1"}}]})
    resp = provider.generate(_request())
    assert resp.usage["tools_used"] == ["WebSearch", "Bash"]
    assert resp.usage["tools_denied"] == ["Bash"]
    assert "python" not in json.dumps(resp.usage)  # inputs are never kept


@pytest.mark.parametrize("value, expected", [("none", ""), ("", ""), ("default", "default"),
                                             ("Read; Bash ,WebSearch", "Read,Bash,WebSearch")])
def test_tool_setting_parsing(value, expected):
    assert cli._tool_list(value) == expected
