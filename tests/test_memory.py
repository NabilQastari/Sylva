"""Tests for short-term sliding memory eviction, TTL expiration, and app-switch reset."""

from __future__ import annotations

import time
from pathlib import Path

from sylva.brain.memory import MemoryTurn, SlidingMemory


def test_sliding_memory_eviction_and_persistence(tmp_path: Path) -> None:
    mem_file = tmp_path / "session.json"
    mem = SlidingMemory(memory_file=mem_file, max_turns=3, ttl_seconds=600)
    base_ts = time.time()

    for i in range(5):
        mem.record_turn(MemoryTurn(timestamp=base_ts + i, process_name="code.exe", summary=f"Turn {i}"))

    ctx = mem.get_context(current_process="code.exe", now=base_ts + 10.0)
    assert [item["summary"] for item in ctx] == ["Turn 2", "Turn 3", "Turn 4"]

    # Reload from disk
    mem_reloaded = SlidingMemory(memory_file=mem_file, max_turns=3, ttl_seconds=600)
    assert len(mem_reloaded.get_context(now=base_ts + 10.0)) == 3


def test_memory_ttl_and_app_switch_reset(tmp_path: Path) -> None:
    mem = SlidingMemory(
        memory_file=tmp_path / "session.json",
        max_turns=5,
        ttl_seconds=60,
        reset_on_app_switch=True,
    )
    base_ts = time.time()
    mem.record_turn(MemoryTurn(timestamp=base_ts, process_name="notepad.exe", summary="Old note"))

    # Switching process clears context
    assert mem.get_context(current_process="chrome.exe", now=base_ts + 10.0) == []

    # TTL expiration clears context
    mem.record_turn(MemoryTurn(timestamp=base_ts, process_name="chrome.exe", summary="Browser help"))
    assert mem.get_context(current_process="chrome.exe", now=base_ts + 70.0) == []
