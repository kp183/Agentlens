from dataclasses import replace

import pytest

from agentlens.importers.pathlayer import import_pathlayer_state


class CapturingClient:
    def __init__(self):
        self.spans = []

    def _safe_enqueue(self, span):
        self.spans.append(span)


@pytest.fixture
def pathlayer_state_db(tmp_path):
    pathlayer = pytest.importorskip("pathlayer")
    from pathlayer import build_pipeline
    from pathlayer.config import PathlayerConfig
    from pathlayer.events import ToolEvent
    from pathlayer.policies import Action, OverrideRule
    from pathlayer.store import SQLiteStateStore

    db_path = tmp_path / "state.db"
    state_key = "fixture-scope"
    store = SQLiteStateStore(db_path)
    config = PathlayerConfig()
    config.policy = replace(
        config.policy,
        overrides={**config.policy.overrides, "loop": OverrideRule(0.1, Action.STOP)},
    )
    pipeline = build_pipeline(config, state_key=state_key, store=store)
    for index in range(12):
        event = ToolEvent("read_file", {"path": "same.txt"}, ts=1_800_000_000.0 + index)
        if pipeline.process(event, event_id=f"event-{index}") is Action.STOP:
            break
    pipeline.close("stopped")
    store.close()
    return db_path, state_key


def test_import_pathlayer_scope_marks_stop_and_preserves_scope_and_order(pathlayer_state_db):
    db_path, state_key = pathlayer_state_db
    client = CapturingClient()

    result = import_pathlayer_state(db_path, state_key, client=client)

    assert result.scope_id == state_key
    assert client.spans == list(result.spans)
    assert result.spans[0]["status"] == "stopped"
    assert any(span["status"] == "stopped" for span in result.spans[1:])
    assert all(span["metadata"]["pathlayer_scope_id"] == state_key for span in result.spans)
    assert [span["started_at"] for span in result.spans[1:]] == sorted(
        span["started_at"] for span in result.spans[1:]
    )


def test_import_pathlayer_scope_is_idempotent(pathlayer_state_db):
    db_path, state_key = pathlayer_state_db
    first = import_pathlayer_state(db_path, state_key, enqueue=False)
    second = import_pathlayer_state(db_path, state_key, enqueue=False)

    assert first.trace_id == second.trace_id
    assert [s["id"] for s in first.spans] == [s["id"] for s in second.spans]


def test_missing_pathlayer_has_optional_extra_install_hint(monkeypatch, tmp_path):
    import sys

    monkeypatch.setitem(sys.modules, "pathlayer", None)
    monkeypatch.setitem(sys.modules, "pathlayer.store", None)
    with pytest.raises(ImportError, match=r"agentlens-py\[pathlayer\]"):
        import_pathlayer_state(tmp_path / "state.db", "missing", enqueue=False)
