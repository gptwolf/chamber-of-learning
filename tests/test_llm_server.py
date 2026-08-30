"""LLM endpoint probing and server control.

The null-`data` case has its own tests because it is what a freshly installed Ollama returns
before anything is pulled, and getting it wrong makes the tutor impossible to bootstrap.
"""

from __future__ import annotations

import json
import re

import httpx
import pytest

from certdojo.tune.detect import Hardware, probe_llm_endpoint
from certdojo.tune.profiles import ProfileSelector
from certdojo.tutor import server
from certdojo.tutor.client import ChatClient

BASE = "http://llm.test/v1"


def _mock(monkeypatch, payload, *, status: int = 200) -> None:
    def fake_get(url, *args, **kwargs):
        request = httpx.Request("GET", url)
        return httpx.Response(
            status,
            content=json.dumps(payload).encode(),
            request=request,
            headers={"content-type": "application/json"},
        )

    monkeypatch.setattr(httpx, "get", fake_get)


def test_running_server_with_no_models_is_up_not_down(monkeypatch):
    """A fresh ollama answers 200 with "data": null. Regression: this used to raise."""
    _mock(monkeypatch, {"object": "list", "data": None})
    endpoint, models = probe_llm_endpoint(BASE)
    assert endpoint == BASE, "the server is running — it just has nothing pulled"
    assert models == []


def test_client_models_handles_null_data(monkeypatch):
    _mock(monkeypatch, {"object": "list", "data": None})
    client = ChatClient(base_url=BASE)
    assert client.available()[0] is True
    assert client.models() == []


def test_client_models_skips_malformed_entries(monkeypatch):
    _mock(monkeypatch, {"data": [{"id": "qwen3:8b"}, "junk", {}, {"id": ""}]})
    assert ChatClient(base_url=BASE).models() == ["qwen3:8b"]


def test_models_are_listed_when_present(monkeypatch):
    _mock(monkeypatch, {"data": [{"id": "b:1"}, {"id": "a:1"}]})
    endpoint, models = probe_llm_endpoint(BASE)
    assert (endpoint, models) == (BASE, ["a:1", "b:1"])


def test_unreachable_server_is_down(monkeypatch):
    def boom(*args, **kwargs):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "get", boom)
    assert probe_llm_endpoint(BASE) == ("", [])


def _hw(**kw) -> Hardware:
    base = {
        "physical_cores": 16,
        "logical_cores": 32,
        "total_ram_gb": 64.0,
        "free_ram_gb": 40.0,
        "onnx_providers": ["CPUExecutionProvider"],
    }
    base.update(kw)
    return Hardware(**base)


def test_tutor_stays_off_when_the_server_has_no_models():
    """A reachable server with nothing pulled is as useless as no server at all."""
    reachable_but_empty = _hw(llm_endpoint=BASE, llm_models=[])
    assert ProfileSelector().profile(reachable_but_empty).tutor_enabled is False


def test_tutor_turns_on_once_a_model_exists():
    ready = _hw(llm_endpoint=BASE, llm_models=["qwen3:14b"])
    assert ProfileSelector().profile(ready).tutor_enabled is True


# ------------------------------------------------------------------ server control
def test_status_reports_not_installed(monkeypatch):
    monkeypatch.setattr(server, "binary", lambda: None)
    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: ("", []))
    state = server.status(BASE)
    assert state.running is False
    assert state.describe() == "not installed"


def test_status_distinguishes_stopped_from_missing(monkeypatch):
    monkeypatch.setattr(server, "binary", lambda: "/usr/bin/ollama")
    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: ("", []))
    assert "stopped" in server.status(BASE).describe()


def test_status_says_when_a_running_server_has_no_models(monkeypatch):
    monkeypatch.setattr(server, "binary", lambda: "/usr/bin/ollama")
    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: (BASE, []))
    state = server.status(BASE)
    assert state.running is True
    assert "no models pulled" in state.describe()


def test_start_is_a_no_op_when_already_running(monkeypatch):
    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: (BASE, ["m:1"]))

    def explode(*args, **kwargs):
        raise AssertionError("must not spawn a second daemon")

    monkeypatch.setattr(server.subprocess, "Popen", explode)
    assert server.start(BASE).running is True


def test_start_waits_instead_of_fighting_for_a_bound_port(monkeypatch):
    """A service manager mid-start owns the port; spawning again would just fail."""
    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: ("", []))
    monkeypatch.setattr(server, "_port_busy", lambda base: True)
    monkeypatch.setattr(server.subprocess, "Popen", lambda *a, **k: pytest.fail("spawned anyway"))
    with pytest.raises(server.ServerError, match="already listening"):
        server.start(BASE, timeout_s=0.5)


def test_start_without_ollama_explains_how_to_get_it(monkeypatch):
    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: ("", []))
    monkeypatch.setattr(server, "_port_busy", lambda base: False)
    monkeypatch.setattr(server, "binary", lambda: None)
    with pytest.raises(server.ServerError, match=re.escape("ollama.com")):
        server.start(BASE)


def test_stop_refuses_to_kill_a_server_it_did_not_start(monkeypatch):
    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: (BASE, ["m:1"]))
    monkeypatch.setattr(server, "_read_pid", lambda: None)
    message = server.stop(BASE)
    assert "not started by certdojo" in message


def test_stop_with_nothing_running(monkeypatch):
    monkeypatch.setattr(server, "probe_llm_endpoint", lambda base: ("", []))
    monkeypatch.setattr(server, "_read_pid", lambda: None)
    assert server.stop(BASE) == "no server running"


def test_unload_requires_ollama(monkeypatch):
    monkeypatch.setattr(server, "binary", lambda: None)
    with pytest.raises(server.ServerError, match="not installed"):
        server.unload("qwen3:8b")
