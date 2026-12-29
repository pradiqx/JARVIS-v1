"""Unit tests for SQLite ProfileStore CRUD, case-insensitivity, and history revert."""

from __future__ import annotations

from pathlib import Path

from jarvis.memory.db import MemoryDatabase
from jarvis.memory.profile_store import ProfileStore


def test_profile_store_case_insensitive_upsert_history_and_revert(tmp_path: Path) -> None:
    db = MemoryDatabase(tmp_path / "memory.db")
    changes: list[int] = []
    store = ProfileStore(db, on_change=lambda: changes.append(1))

    created = store.upsert_fact(
        key="Favorite_Drink",
        value="Filter coffee",
        category="Preference",
        confidence=0.9,
        source="user",
    )
    assert created.category == "preference"
    assert created.key == "Favorite_Drink"
    assert len(changes) == 1

    # Case-insensitive lookup and update creates a history entry without duplicating row
    fetched = store.get_fact("favorite_drink")
    assert fetched is not None
    assert fetched.id == created.id

    updated = store.upsert_fact(
        key="favorite_drink",
        value="Masala chai",
        category="preference",
        confidence=1.0,
        source="cli",
    )
    assert updated.id == created.id
    assert updated.value == "Masala chai"

    store.upsert_fact(key="timezone", value="Asia/Kolkata", category="system")

    pref_facts = store.list_facts(category="PREFERENCE")
    assert [f.key for f in pref_facts] == ["Favorite_Drink"]
    assert len(store.list_facts()) == 2

    filtered_hist = store.list_history(key="FAVORITE_DRINK")
    assert len(filtered_hist) == 1
    assert filtered_hist[0].old_value == "Filter coffee"
    assert filtered_hist[0].new_value == "Masala chai"
    assert len(store.list_history()) == 1

    reverted = store.revert_history(filtered_hist[0].id)
    assert reverted is not None
    assert reverted.value == "Filter coffee"
    assert reverted.source == f"revert:#{filtered_hist[0].id}"
    assert store.revert_history(99999) is None

    assert store.delete_by_id(created.id) is True
    assert store.get_fact("Favorite_Drink") is None
    assert store.delete_by_id(created.id) is False
