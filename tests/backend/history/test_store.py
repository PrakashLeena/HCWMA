"""Chat history store (Part B): titles, search, context bounds, export, delete, retention."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.history.store import (
    CONTEXT_TOTAL_CHARS,
    CONTEXT_TURN_CHARS,
    NEW_TITLE,
    TITLE_CHARS,
    HistoryStore,
    make_title,
)


@pytest.fixture
def store(tmp_path: Path) -> HistoryStore:
    return HistoryStore(tmp_path / "data")


def test_database_lives_in_the_data_folder(store: HistoryStore, tmp_path: Path) -> None:
    store.create()
    assert store.path == tmp_path / "data" / "history.sqlite3" and store.path.exists()


def test_title_is_the_first_message_shortened(store: HistoryStore) -> None:
    c = store.create()
    assert c.title == NEW_TITLE
    long = "please find the quarterly   report " + "and more words " * 10
    after = store.add_turn(c.id, long, "ok")
    assert after.title == make_title(long) and len(after.title) <= TITLE_CHARS + 1
    assert "  " not in after.title and after.title.endswith("…")
    # later messages never change the title
    assert store.add_turn(c.id, "second", "ok").title == after.title


def test_messages_are_kept_in_order_with_meta(store: HistoryStore) -> None:
    c = store.create()
    store.add_turn(c.id, "hello", "hi there", reply_meta={"agents": ["echo"], "pending": None})
    msgs = store.messages(c.id)
    assert [(m.role, m.content) for m in msgs] == [("user", "hello"), ("assistant", "hi there")]
    assert msgs[1].meta["agents"] == ["echo"]
    assert store.get(c.id).messages == 2  # type: ignore[union-attr]


def test_unknown_conversation_is_refused(store: HistoryStore) -> None:
    with pytest.raises(KeyError):
        store.add_turn("nope", "a", "b")
    assert store.get("nope") is None and store.messages("nope") == []


def test_list_newest_first_and_search(store: HistoryStore) -> None:
    a, b = store.create(), store.create()
    store.add_turn(a.id, "tax return for 2025", "found it")
    store.add_turn(b.id, "play some music", "no music tool")
    assert [c.id for c in store.list()][0] == b.id
    assert [c.id for c in store.list("music")] == [b.id]
    assert [c.id for c in store.list("tax ret")] == [a.id]  # prefix, any word
    assert [c.id for c in store.list("found")] == [a.id]  # reply text is searched too
    assert store.list("zebra") == []
    # owner text is never FTS syntax
    assert store.list('" OR 1=1 --') == []
    assert store.list("***") == []


def test_context_is_bounded_in_turns_and_characters(store: HistoryStore) -> None:
    c = store.create()
    for i in range(10):
        store.add_turn(c.id, f"question {i} " + "x" * 2000, f"answer {i} " + "y" * 2000)
    turns = store.recent_turns(c.id)
    assert 1 <= len(turns) <= 6
    assert all(len(t.content) <= CONTEXT_TURN_CHARS + 1 for t in turns)
    assert sum(len(t.content) for t in turns) <= CONTEXT_TOTAL_CHARS + CONTEXT_TURN_CHARS
    assert turns[-1].content.startswith("answer 9")  # newest kept, in order


def test_export_is_markdown(store: HistoryStore) -> None:
    c = store.create()
    store.add_turn(c.id, "what is 2+2", "4")
    text = store.export_markdown(c.id) or ""
    assert text.startswith("# what is 2+2") and "**You**" in text and "**HCWMA**" in text
    assert store.export_markdown("nope") is None


def test_rename_ignores_blank(store: HistoryStore) -> None:
    c = store.create()
    assert store.rename(c.id, "  My trip  ").title == "My trip"  # type: ignore[union-attr]
    assert store.rename(c.id, "   ").title == "My trip"  # type: ignore[union-attr]


def test_delete_removes_rows_and_search_index(store: HistoryStore) -> None:
    c = store.create()
    store.add_turn(c.id, "secret plan alpha", "noted")
    assert store.list("alpha")
    assert store.delete(c.id) is True and store.delete(c.id) is False
    assert store.get(c.id) is None and store.messages(c.id) == [] and store.list("alpha") == []
    import sqlite3

    with sqlite3.connect(store.path) as raw:
        assert raw.execute("SELECT COUNT(*) FROM messages_fts").fetchone()[0] == 0
        assert raw.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0


def test_retention_default_forever_and_choices(store: HistoryStore) -> None:
    assert store.retention_days() is None
    store.set_retention_days(90)
    assert store.retention_days() == 90
    with pytest.raises(ValueError):
        store.set_retention_days(7)
    store.set_retention_days(None)
    assert store.retention_days() is None


def test_purge_expired_removes_only_old_conversations(store: HistoryStore) -> None:
    old, new = store.create(), store.create()
    store.add_turn(old.id, "old chat", "ok")
    store.add_turn(new.id, "new chat", "ok")
    assert store.purge_expired() == []  # forever: nothing goes
    store.set_retention_days(30)
    later = datetime.now(timezone.utc) + timedelta(days=45)
    # only `old` is touched in the future-shifted view: touch `new` then purge at +45d
    assert set(store.purge_expired(now=later)) == {old.id, new.id}
    a, b = store.create(), store.create()
    store.add_turn(a.id, "x", "y")
    store.add_turn(b.id, "x", "y")
    assert store.purge_expired() == []
