"""LLM endpoint probing and server control.

The null-`data` case has its own tests because it is what a freshly installed Ollama returns
before anything is pulled, and getting it wrong makes the tutor impossible to bootstrap.
"""

from __future__ import annotations

import json
import re
import sys
from types import SimpleNamespace

import httpx
import pytest

from certdojo.tune.detect import Hardware, probe_llm_endpoint
from certdojo.tune.profiles import ProfileSelector
from certdojo.tutor import server
from certdojo.tutor.client import ChatClient

BASE = "http://llm.test/v1"

#: This module's subject *is* the client and the server lifecycle, so it opts out of the
#: conftest guard that stubs both out everywhere else. Every request here is still faked.
pytestmark = pytest.mark.llm_internals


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


def _spawn_env(monkeypatch, **start_kwargs) -> dict[str, str]:
    """Run start() far enough to capture the environment it hands the daemon."""
    captured: dict[str, str] = {}
    calls = {"n": 0}

    def probe(base):
        # Down on the first look so start() spawns; up afterwards so it stops waiting.
        calls["n"] += 1
        return (BASE, ["m:1"]) if calls["n"] > 1 else ("", [])

    class FakeProcess:
        pid = 4242

        def poll(self):
            return None

    def fake_popen(argv, **kwargs):
        captured.update(kwargs["env"])
        return FakeProcess()

    monkeypatch.setattr(server, "probe_llm_endpoint", probe)
    monkeypatch.setattr(server, "_port_busy", lambda base: False)
    monkeypatch.setattr(server, "binary", lambda: "/usr/bin/ollama")
    monkeypatch.setattr(server.subprocess, "Popen", fake_popen)
    server.start(BASE, **start_kwargs)
    return captured


def test_cpu_only_sets_the_variable_ollama_actually_honours(monkeypatch):
    """OLLAMA_LLM_LIBRARY is the lever that works.

    Verified against ollama 0.33.2 with a real 14B model: with this set the server reports
    ``inference compute id=cpu library=cpu`` and ``ollama ps`` shows 100% CPU. The two
    obvious alternatives do not work — OLLAMA_NUM_GPU is not a server variable (it is not in
    ``ollama serve --help``), and ollama's own GPU discovery finds the card regardless of
    CUDA_VISIBLE_DEVICES. With only those two set the model loaded 78% onto the GPU, so
    ``--nogpu`` silently did nothing.
    """
    env = _spawn_env(monkeypatch, cpu_only=True)
    assert env["OLLAMA_LLM_LIBRARY"] == "cpu"
    assert "OLLAMA_NUM_GPU" not in env, "not a real ollama variable; it never worked"
    # An empty string is not a reliable 'hide everything' for CUDA.
    assert env["CUDA_VISIBLE_DEVICES"] == "-1"


def test_a_gpu_run_leaves_the_library_alone(monkeypatch):
    env = _spawn_env(monkeypatch, cpu_only=False)
    assert "OLLAMA_LLM_LIBRARY" not in env
    assert env.get("CUDA_VISIBLE_DEVICES", "") != "-1"


def test_the_voice_device_does_not_decide_the_model_device(monkeypatch):
    """A CPU voice said nothing about the GPU, but it used to exile the model to the CPU.

    ``tts_device`` is parked at "cpu" by the tuner even when voice is switched off, so this
    heuristic put a 14B model on the CPU on a machine with 13 GB of idle VRAM — measured at
    4.5 tok/s against 36-62 on the GPU, which is 80 seconds of silence for a 250-word lesson.
    """
    # `from certdojo.tune import detect` yields the re-exported *function*, and
    # `import certdojo.tune.detect as x` binds it too, since the package attribute shadows
    # the submodule. sys.modules is the only handle on the module itself.
    detect_mod = sys.modules["certdojo.tune.detect"]

    monkeypatch.setattr(detect_mod, "detect", lambda **kw: Hardware(gpu_vram_gb=16.0))

    settings = SimpleNamespace(mode="full", tts_device="cpu")
    assert server.preferred_cpu_only(settings) is False


def test_no_gpu_still_runs_the_model_on_the_cpu(monkeypatch):
    """Slower is the right answer; tutor-less is not."""
    # `from certdojo.tune import detect` yields the re-exported *function*, and
    # `import certdojo.tune.detect as x` binds it too, since the package attribute shadows
    # the submodule. sys.modules is the only handle on the module itself.
    detect_mod = sys.modules["certdojo.tune.detect"]

    monkeypatch.setattr(detect_mod, "detect", lambda **kw: Hardware(gpu_vram_gb=0.0))
    assert server.preferred_cpu_only(SimpleNamespace(mode="full", tts_device="auto")) is True


def test_gaming_mode_still_reserves_the_card(monkeypatch):
    assert server.preferred_cpu_only(SimpleNamespace(mode="gaming", tts_device="auto")) is True


def test_the_context_window_is_set_on_the_daemon(monkeypatch):
    """Ollama defaults to 4096 and drops the oldest messages past it — that is the grounding.

    The `/v1` shim ignores a per-request ``options.num_ctx`` (verified on 0.33.2: ``ollama ps``
    still reported CONTEXT 4096), so the daemon variable is the only lever for /v1 traffic.
    """
    env = _spawn_env(monkeypatch, num_ctx=8192)
    assert env["OLLAMA_CONTEXT_LENGTH"] == "8192"
    assert "OLLAMA_CONTEXT_LENGTH" not in _spawn_env(monkeypatch, num_ctx=0)


def test_a_server_we_started_is_stopped_on_exit(monkeypatch):
    """Otherwise the next `--nogpu` run silently reuses a GPU daemon and looks broken."""
    stopped = []
    monkeypatch.setattr(server, "_STARTED_HERE", True)
    monkeypatch.setattr(server, "stop", lambda base, **kw: stopped.append(base) or "stopped")
    assert server.stop_if_ours(BASE) == "stopped"
    assert stopped == [BASE]
    # Exactly once: a second call has nothing left to release.
    assert server.stop_if_ours(BASE) is None
    assert stopped == [BASE]


def test_a_server_we_did_not_start_is_left_alone_on_exit(monkeypatch):
    """`certdojo tutor serve` in another terminal is the user's, not ours to reap."""
    monkeypatch.setattr(server, "_STARTED_HERE", False)
    monkeypatch.delenv(server.OWNED_ENV, raising=False)

    def explode(*args, **kwargs):
        raise AssertionError("must not stop a server certdojo did not start")

    monkeypatch.setattr(server, "stop", explode)
    assert server.stop_if_ours(BASE) is None


def test_the_launcher_can_hand_ownership_to_the_app(monkeypatch):
    """./start brings the LLM up in a separate short-lived `tutor serve` process."""
    monkeypatch.setattr(server, "_STARTED_HERE", False)
    monkeypatch.setenv(server.OWNED_ENV, "1")
    assert server.started_here() is True
    monkeypatch.setattr(server, "stop", lambda base, **kw: "stopped")
    assert server.stop_if_ours(BASE) == "stopped"
    assert server.started_here() is False, "ownership must not survive being acted on"


def test_a_failing_stop_never_breaks_the_exit_path(monkeypatch):
    monkeypatch.setattr(server, "_STARTED_HERE", True)

    def boom(*args, **kwargs):
        raise OSError("no such process")

    monkeypatch.setattr(server, "stop", boom)
    assert server.stop_if_ours(BASE) is None  # swallowed, not raised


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


# ------------------------------------------------------------- reasoning models
def _sse(*deltas: dict) -> list[str]:
    return [f"data: {json.dumps({'choices': [{'delta': d}]})}" for d in deltas] + ["data: [DONE]"]


def _stream_client(monkeypatch, lines: list[str]) -> ChatClient:
    class FakeStream:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            return iter(lines)

    monkeypatch.setattr(httpx, "stream", lambda *a, **kw: FakeStream())
    return ChatClient(base_url=BASE)


def test_reasoning_is_reported_but_never_becomes_the_answer(monkeypatch):
    """Ollama streams a reasoning model's scratchpad in a sibling field.

    We only read `content`, so the whole thinking phase arrived as zero chunks and the pane
    sat motionless — measured at 1,528-2,078 chars of reasoning on a real qwen3:14b before
    the first word of the answer.
    """
    client = _stream_client(
        monkeypatch,
        _sse({"reasoning_content": "let me think"}, {"reasoning_content": "..."}, {"content": "IAM is"}),
    )
    seen: list[str] = []
    assert "".join(client.stream([], on_reasoning=seen.append)) == "IAM is"
    assert seen == ["let me think", "..."], "the UI needs a liveness signal"


def test_inline_think_tags_are_split_out_across_chunk_boundaries(monkeypatch):
    """llama.cpp and vLLM inline the scratchpad instead, and tags straddle chunks."""
    client = _stream_client(
        monkeypatch,
        _sse({"content": "<th"}, {"content": "ink>secret</thi"}, {"content": "nk>real answer"}),
    )
    seen: list[str] = []
    assert "".join(client.stream([], on_reasoning=seen.append)) == "real answer"
    assert "".join(seen) == "secret"


def test_a_lone_angle_bracket_is_not_swallowed(monkeypatch):
    """Held-back text that never became a tag must still reach the learner."""
    client = _stream_client(monkeypatch, _sse({"content": "use 1 < 2 and"}, {"content": " x"}))
    assert "".join(client.stream([])) == "use 1 < 2 and x"


def test_complete_strips_a_thinking_block(monkeypatch):
    payload = {"choices": [{"message": {"content": "<think>hmm</think>The answer is B."}}]}

    def fake_post(url, *a, **kw):
        request = httpx.Request("POST", url)
        return httpx.Response(
            200,
            content=json.dumps(payload).encode(),
            request=request,
            headers={"content-type": "application/json"},
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    assert ChatClient(base_url=BASE).complete([]) == "The answer is B."
