"""Persist a Pathlayer run, then import its scope into AgentLens once."""

from __future__ import annotations

import os
import uuid
from dataclasses import replace
from pathlib import Path

import agentlens as al
from agentlens.importers import import_pathlayer_state

try:
    from pathlayer import build_pipeline
    from pathlayer.config import PathlayerConfig
    from pathlayer.events import ToolEvent
    from pathlayer.policies import Action, OverrideRule
    from pathlayer.store import SQLiteStateStore
except ImportError as exc:
    raise SystemExit("Install the demo extra with `pip install -e 'packages/python-sdk[dev]'` (or `pip install agentlens-py[pathlayer]`).") from exc


def run_loop_scenario(state_db: Path, scope_id: str) -> int:
    """Record repeated fake tool calls in Pathlayer's durable SQLite store."""
    state_db.parent.mkdir(parents=True, exist_ok=True)
    store = SQLiteStateStore(state_db)
    config = PathlayerConfig()
    config.detectors = replace(
        config.detectors,
        retry=replace(config.detectors.retry, enabled=False),
        budget=replace(config.detectors.budget, enabled=False),
    )
    config.policy = replace(
        config.policy,
        overrides={**config.policy.overrides, "loop": OverrideRule(0.1, Action.STOP)},
    )
    pipeline = build_pipeline(config, state_key=scope_id, store=store)
    count = 0
    stopped = False
    try:
        for count in range(1, 21):
            event = ToolEvent(
                tool="read_file" if count % 2 else "list_dir",
                args={"path": "src/main.py"},
                ts=1_800_000_000.0 + count,
            )
            action = pipeline.process(event, event_id=f"{scope_id}:{count}")
            if action is Action.STOP:
                stopped = True
                break
        pipeline.close("stopped" if stopped else "completed")
    finally:
        store.close()
    return count


def main() -> None:
    state_db = Path(os.environ.get("PATHLAYER_STATE_DB", ".pathlayer/state.db"))
    scope_id = os.environ.get("PATHLAYER_SCOPE_ID", f"agentlens-demo-{uuid.uuid4().hex}")
    processed = run_loop_scenario(state_db, scope_id)

    client = al.init(
        api_key=os.environ.get("AGENTLENS_API_KEY", "local-dev-key"),
        base_url=os.environ.get("AGENTLENS_BASE_URL", "http://localhost:8000"),
    )
    imported = import_pathlayer_state(state_db, scope_id, client=client)
    al.flush()
    if client is not None:
        client.stop()

    print(f"Pathlayer state DB: {state_db}")
    print(f"Imported scope:     {imported.scope_id}")
    print(f"Recorded events:    {processed}")
    print(f"AgentLens trace:    {imported.trace_id}")
    print("View the stopped trace at http://localhost:3000")


if __name__ == "__main__":
    main()
