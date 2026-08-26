"""Core primitives: ids, JSONL store, settings."""

from __future__ import annotations

import pytest

from veriforge.core.ids import content_id, new_id
from veriforge.core.store import JsonlStore


def test_new_id_prefix_and_uniqueness():
    a, b = new_id("inv"), new_id("inv")
    assert a.startswith("inv_")
    assert a != b


def test_new_id_rejects_unknown_prefix():
    with pytest.raises(ValueError):
        new_id("bogus")


def test_content_id_deterministic_and_salted():
    assert content_id("doc", "same content") == content_id("doc", "same content")
    assert content_id("doc", "same content", salt="a") != content_id("doc", "same content", salt="b")


def test_store_roundtrip_and_reload(tmp_path):
    store = JsonlStore(tmp_path / "t.jsonl")
    store.put({"id": "row1", "value": 1})
    assert store.get("row1")["value"] == 1

    reloaded = JsonlStore(tmp_path / "t.jsonl")
    assert reloaded.get("row1")["value"] == 1

    reloaded.delete("row1")
    assert JsonlStore(tmp_path / "t.jsonl").count() == 0


def test_store_find_and_clear(tmp_path):
    store = JsonlStore(tmp_path / "t.jsonl")
    store.put({"id": "a", "kind": "x"})
    store.put({"id": "b", "kind": "y"})
    assert [r["id"] for r in store.find(lambda r: r["kind"] == "x")] == ["a"]
    store.clear()
    assert store.count() == 0


def test_settings_env_override(tmp_path, monkeypatch):
    from veriforge.core.config import get_settings, reset_settings

    monkeypatch.setenv("VF_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("VF_RETRIEVAL_TOP_K", "3")
    reset_settings()
    try:
        settings = get_settings()
        assert settings.home == tmp_path / "home"
        assert settings.retrieval.top_k == 3
        assert settings.documents_path.parent == settings.home
    finally:
        reset_settings()
