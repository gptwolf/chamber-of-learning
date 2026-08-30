from __future__ import annotations

import pytest

from certdojo.tune.detect import Hardware
from certdojo.tune.envwriter import diff, env_values, read_env, write_env
from certdojo.tune.profiles import ProfileSelector, load_profiles, shift_tier, suggest_tier
from certdojo.tune.state import HardwareState, load_state, save_state


def hw(**kw) -> Hardware:
    base = {
        "os": "Linux",
        "arch": "x86_64",
        "cpu_model": "test",
        "physical_cores": 4,
        "logical_cores": 8,
        "total_ram_gb": 16.0,
        "free_ram_gb": 8.0,
        "onnx_providers": ["CPUExecutionProvider"],
    }
    base.update(kw)
    return Hardware(**base)


def test_tier_thresholds():
    assert suggest_tier(hw(physical_cores=2, total_ram_gb=4)) == "low"
    assert suggest_tier(hw(physical_cores=8, total_ram_gb=16)) == "mid"
    assert suggest_tier(hw(physical_cores=16, total_ram_gb=64)) == "high"
    # A big GPU alone is enough for the top tier.
    assert suggest_tier(hw(physical_cores=4, total_ram_gb=16, gpu_vram_gb=16)) == "high"
    assert suggest_tier(hw(physical_cores=4, total_ram_gb=8, gpu_vram_gb=8)) == "mid"


def test_gaming_mode_drops_exactly_one_tier():
    machine = hw(physical_cores=16, total_ram_gb=64, gpu_vram_gb=16)
    selector = ProfileSelector()
    assert selector.profile(machine, mode="full").tier == "high"
    assert selector.profile(machine, mode="gaming").tier == "mid"


def test_gaming_mode_never_drops_below_low():
    assert shift_tier("low", -1) == "low"


def test_gaming_mode_reserves_cpu_and_forces_cpu_tts():
    machine = hw(
        physical_cores=16,
        total_ram_gb=64,
        gpu_vram_gb=16,
        onnx_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
    )
    selector = ProfileSelector()
    full = selector.profile(machine, mode="full")
    gaming = selector.profile(machine, mode="gaming")
    assert gaming.tts_threads < full.tts_threads
    assert gaming.tts_device == "cpu"
    assert gaming.tts_prefetch <= 1


def test_auto_device_falls_back_to_cpu_without_cuda():
    machine = hw(physical_cores=16, total_ram_gb=64, gpu_vram_gb=16)  # no CUDA provider
    assert ProfileSelector().profile(machine, mode="full").tts_device == "cpu"


def test_manual_tier_overrides_detection():
    machine = hw(physical_cores=2, total_ram_gb=4)
    assert ProfileSelector().profile(machine, tier="high").tier == "high"


def test_tutor_needs_both_a_server_and_a_pulled_model():
    machine = hw(physical_cores=16, total_ram_gb=64)
    assert ProfileSelector().profile(machine).tutor_enabled is False

    # Reachable but empty is just as useless as unreachable.
    empty = hw(physical_cores=16, total_ram_gb=64, llm_endpoint="http://x/v1", llm_models=[])
    assert ProfileSelector().profile(empty).tutor_enabled is False

    ready = hw(physical_cores=16, total_ram_gb=64, llm_endpoint="http://x/v1", llm_models=["qwen3:14b"])
    assert ProfileSelector().profile(ready).tutor_enabled is True


def test_threads_never_exceed_the_core_count():
    machine = hw(physical_cores=2, total_ram_gb=64, gpu_vram_gb=16, llm_endpoint="http://x/v1")
    assert ProfileSelector().profile(machine).tts_threads <= 2


def test_model_choice_lives_in_config_not_code(tmp_path, monkeypatch):
    """Editing profiles.toml must change the model with no code change."""
    override = tmp_path / "profiles.toml"
    override.write_text(
        '[tiers.high]\ntts_model = "some-future-model"\ntutor_models = ["future-llm:9b"]\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("CERTDOJO_CONFIG_DIR", str(tmp_path))
    selector = ProfileSelector(load_profiles())
    profile = selector.profile(hw(physical_cores=16, total_ram_gb=64), tier="high")
    assert profile.tts_model == "some-future-model"
    assert profile.tutor_models == ["future-llm:9b"]
    # Untouched keys still come from the packaged defaults.
    assert profile.tts_engine == "kokoro"


def test_pick_tutor_model_matches_loosely():
    from certdojo.tune.profiles import LlmModel

    selector = ProfileSelector()
    profile = selector.profile(hw(physical_cores=16, total_ram_gb=64), tier="mid")
    profile.tutor_candidates = [LlmModel("qwen3:4b", 3.4), LlmModel("phi4-mini", 2.5)]
    assert selector.pick_tutor_model(profile, ["qwen3:4b-instruct-q4_K_M"]) == "qwen3:4b-instruct-q4_K_M"
    assert selector.pick_tutor_model(profile, ["llama3:8b"]) == "auto"


def test_models_too_big_for_the_machine_are_never_suggested():
    """A 17 GB model must not be offered on a 16 GB card."""

    machine = hw(physical_cores=16, total_ram_gb=64, gpu_vram_gb=16.0)
    profile = ProfileSelector().profile(machine, tier="high")
    assert profile.usable_gb < 16.0, "headroom must be left for the KV cache and the desktop"
    oversized = [m for m in profile.tutor_all if m.size_gb > profile.usable_gb]
    assert oversized, "the shipped high tier should list at least one aspirational model"
    for model in oversized:
        assert model not in profile.tutor_candidates
    assert all(m.size_gb <= profile.usable_gb for m in profile.tutor_candidates)


def test_a_small_card_falls_back_to_what_fits():
    machine = hw(physical_cores=16, total_ram_gb=64, gpu_vram_gb=8.0)
    profile = ProfileSelector().profile(machine, tier="high")
    assert profile.tutor_model != "auto"
    assert profile.tutor_candidates[0].size_gb <= profile.usable_gb


def test_profiles_accept_plain_string_lists_for_compatibility():
    from certdojo.tune.profiles import parse_models

    models = parse_models(["qwen3:8b", {"name": "gpt-oss", "size_gb": 14.0, "note": "big"}])
    assert [m.name for m in models] == ["qwen3:8b", "gpt-oss"]
    assert models[0].size_gb == 0.0 and models[0].fits(1.0), "unknown size must never be excluded"
    assert models[1].size_gb == 14.0 and not models[1].fits(10.0)


def test_cpu_only_machines_size_against_ram():
    from certdojo.tune.profiles import usable_model_gb

    machine = hw(physical_cores=8, total_ram_gb=32.0, free_ram_gb=20.0)
    assert usable_model_gb(machine) == pytest.approx(18.0)


def test_env_diff_and_write(tmp_path):
    profile = ProfileSelector().profile(hw(physical_cores=16, total_ram_gb=64), tier="mid")
    values = env_values(profile)
    env = tmp_path / ".env"
    assert len(diff(env, values)) == len(values)  # everything is new
    write_env(env, values)
    assert diff(env, values) == []
    assert read_env(env)["CERTDOJO_TIER"] == "mid"


def test_write_env_preserves_unmanaged_keys(tmp_path):
    env = tmp_path / ".env"
    env.write_text("MY_OWN_KEY=keep-me\nCERTDOJO_TIER=low\n", encoding="utf-8")
    profile = ProfileSelector().profile(hw(physical_cores=16, total_ram_gb=64), tier="high")
    write_env(env, env_values(profile))
    written = read_env(env)
    assert written["MY_OWN_KEY"] == "keep-me"
    assert written["CERTDOJO_TIER"] == "high"


def test_state_roundtrip(tmp_path):
    path = tmp_path / "hardware.toml"
    machine = hw(physical_cores=16, total_ram_gb=64, gpu_name="Test GPU", gpu_vram_gb=16)
    save_state(HardwareState(tier="high", mode="gaming", manual=True, hardware=machine.to_dict()), path)
    loaded = load_state(path)
    assert loaded is not None
    assert (loaded.tier, loaded.mode, loaded.manual) == ("high", "gaming", True)
    assert loaded.hw.gpu_vram_gb == 16
    assert loaded.detected_at


def test_missing_state_returns_none(tmp_path):
    assert load_state(tmp_path / "nope.toml") is None
