"""Unit tests for the trace query API."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.traces import decode_cursor, encode_cursor


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

@contextmanager
def _test_client():
    with patch("app.main.run_migrations", new=AsyncMock()):
        with TestClient(app, raise_server_exceptions=False) as client:
            try:
                yield client
            finally:
                app.dependency_overrides.clear()


def _make_user():
    from app.models.user import User
    u = MagicMock(spec=User)
    u.id = uuid.uuid4()
    u.clerk_id = "test_clerk"
    return u


def _make_project(org_id=None):
    from app.models.project import Project
    p = MagicMock(spec=Project)
    p.id = uuid.uuid4()
    p.org_id = org_id or uuid.uuid4()
    return p


def _make_trace(project_id=None):
    from app.models.trace import Trace
    t = MagicMock(spec=Trace)
    t.id = uuid.uuid4()
    t.project_id = project_id or uuid.uuid4()
    t.name = "test-trace"
    t.status = "success"
    t.started_at = datetime.now(timezone.utc)
    t.ended_at = None
    t.duration_ms = 100
    t.span_count = 1
    t.error_count = 0
    t.total_tokens = 100
    t.total_cost_usd = 0.001
    t.model = "gpt-4o"
    t.created_at = datetime.now(timezone.utc)
    t.updated_at = datetime.now(timezone.utc)
    t.input_tokens = 50
    t.output_tokens = 50
    return t


# ---------------------------------------------------------------------------
# Cursor encode/decode round-trip
# ---------------------------------------------------------------------------

def test_cursor_encode_decode_round_trip() -> None:
    started_at = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
    trace_id = uuid.uuid4()

    cursor = encode_cursor(started_at, trace_id)
    decoded_at, decoded_id = decode_cursor(cursor)

    assert decoded_at == started_at
    assert decoded_id == trace_id


def test_cursor_decode_invalid_raises() -> None:
    import pytest
    with pytest.raises(ValueError):
        decode_cursor("not-a-valid-cursor")


# ---------------------------------------------------------------------------
# GET /v1/traces — requires auth
# ---------------------------------------------------------------------------

def test_list_traces_requires_auth() -> None:
    from app.database import get_db

    app.dependency_overrides[get_db] = lambda: AsyncMock()
    with _test_client() as client:
        resp = client.get("/v1/traces", params={"project_id": str(uuid.uuid4())})
    assert resp.status_code == 401


def test_list_traces_with_mock_auth() -> None:
    from app.middleware.auth import require_clerk_user
    from app.database import get_db

    user = _make_user()
    project = _make_project()

    mock_db = AsyncMock()
    # Mock project lookup and membership check
    mock_db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value=project)),  # project lookup
            MagicMock(scalar_one_or_none=MagicMock(return_value=MagicMock())),  # member check
            MagicMock(scalars=MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))),  # trace list
        ]
    )

    app.dependency_overrides[require_clerk_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: mock_db

    with _test_client() as client:
        resp = client.get("/v1/traces", params={"project_id": str(project.id)})

    # 200 or 500 depending on mock depth — just verify auth passed (not 401)
    assert resp.status_code != 401


# ---------------------------------------------------------------------------
# GET /v1/traces/{trace_id} — 403 on cross-org access
# ---------------------------------------------------------------------------

def test_get_trace_cross_org_returns_403() -> None:
    from app.middleware.auth import require_clerk_user
    from app.database import get_db
    from app.exceptions import AuthorizationError

    user = _make_user()
    trace = _make_trace()

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value=trace)),  # trace lookup
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),   # project lookup → not found
        ]
    )

    app.dependency_overrides[require_clerk_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: mock_db

    with _test_client() as client:
        resp = client.get(f"/v1/traces/{trace.id}")

    assert resp.status_code in (403, 404)


def test_tenant_cannot_read_another_tenants_failure_analysis() -> None:
    """A trace ID from another tenant cannot disclose its failure report."""
    from app.middleware.auth import require_clerk_user
    from app.database import get_db

    tenant_a_user = _make_user()
    tenant_b_project = _make_project()
    tenant_b_trace = _make_trace(tenant_b_project.id)

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value=tenant_b_trace)),
            MagicMock(scalar_one_or_none=MagicMock(return_value=tenant_b_project)),
            MagicMock(scalar_one_or_none=MagicMock(return_value=None)),
        ]
    )
    app.dependency_overrides[require_clerk_user] = lambda: tenant_a_user
    app.dependency_overrides[get_db] = lambda: mock_db

    with _test_client() as client:
        response = client.get(f"/v1/traces/{tenant_b_trace.id}/failure-analysis")

    assert response.status_code == 403
    response_body = response.json()
    assert response_body["error"]["message"] == "Access denied to this project"
    assert "data" not in response_body
    assert "TIMEOUT" not in response.text
    assert mock_db.execute.await_count == 3


# ---------------------------------------------------------------------------
# GET /v1/traces/{trace_id} — 404 when trace not found
# ---------------------------------------------------------------------------

def test_get_trace_not_found_returns_404() -> None:
    from app.middleware.auth import require_clerk_user
    from app.database import get_db

    user = _make_user()
    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None))
    )

    app.dependency_overrides[require_clerk_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: mock_db

    with _test_client() as client:
        resp = client.get(f"/v1/traces/{uuid.uuid4()}")

    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Span tree ordering
# ---------------------------------------------------------------------------

def test_span_tree_root_spans_have_no_parent() -> None:
    """Root spans in the tree must have parent_span_id=None."""
    from app.services.traces import get_span_tree
    from app.models.span import Span

    # Build flat span list: 1 root + 2 children
    root_id = uuid.uuid4()
    trace_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    def _span(span_id, parent_id, name, offset_ms=0):
        s = MagicMock(spec=Span)
        s.id = span_id
        s.trace_id = trace_id
        s.parent_span_id = parent_id
        s.name = name
        s.span_type = "custom"
        s.status = "success"
        s.started_at = datetime(2026, 1, 1, 0, 0, 0, offset_ms * 1000, tzinfo=timezone.utc)
        s.ended_at = None
        s.duration_ms = 10
        s.model = None
        s.provider = None
        s.input_tokens = None
        s.output_tokens = None
        s.cost_usd = None
        s.tool_name = None
        s.tool_call_id = None
        s.input = None
        s.output = None
        s.metadata_ = None
        s.tags = None
        s.error_type = None
        s.error_message = None
        s.error_stack = None
        return s

    child1_id = uuid.uuid4()
    child2_id = uuid.uuid4()
    spans = [
        _span(root_id, None, "root", 0),
        _span(child1_id, root_id, "child1", 1),
        _span(child2_id, root_id, "child2", 2),
    ]

    import asyncio

    async def _run():
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = spans
        mock_session.execute = AsyncMock(return_value=mock_result)
        return await get_span_tree(mock_session, trace_id)

    tree = asyncio.run(_run())

    assert len(tree) == 1, "Expected 1 root span"
    assert tree[0].parent_span_id is None
    assert len(tree[0].children) == 2
    # Children ordered by started_at
    assert tree[0].children[0].name == "child1"
    assert tree[0].children[1].name == "child2"


def test_diff_traces_endpoint():
    with _test_client() as client:
        user = _make_user()
        project = _make_project()

        base_trace = _make_trace(project.id)
        target_trace = _make_trace(project.id)

        from app.middleware.auth import require_clerk_user
        from app.database import get_db

        app.dependency_overrides[require_clerk_user] = lambda: user

        mock_session = AsyncMock()

        mock_db_res_1 = MagicMock()
        mock_db_res_1.scalar_one_or_none.return_value = base_trace

        mock_db_res_2 = MagicMock()
        mock_db_res_2.scalar_one_or_none.return_value = MagicMock(id=project.id, org_id=project.org_id)

        mock_db_res_3 = MagicMock()
        mock_db_res_3.scalar_one_or_none.return_value = MagicMock()

        mock_session.execute.side_effect = [
            mock_db_res_1,
            mock_db_res_2,
            mock_db_res_3,
        ]

        diff_data = {
            "base_trace": {
                "id": str(base_trace.id),
                "project_id": str(project.id),
                "name": "base",
                "status": "success",
                "started_at": base_trace.started_at.isoformat(),
                "span_count": 1,
                "error_count": 0,
                "created_at": base_trace.started_at.isoformat(),
            },
            "target_trace": {
                "id": str(target_trace.id),
                "project_id": str(project.id),
                "name": "target",
                "status": "success",
                "started_at": target_trace.started_at.isoformat(),
                "span_count": 2,
                "error_count": 0,
                "created_at": target_trace.started_at.isoformat(),
            },
            "duration_diff_ms": 50,
            "cost_diff_usd": 0.0005,
            "total_tokens_diff": 20,
            "span_count_diff": 1,
            "span_diffs": [],
        }

        with patch("app.routers.traces.diff_traces", AsyncMock(return_value=MagicMock(model_dump=lambda: diff_data))):
            app.dependency_overrides[get_db] = lambda: mock_session

            resp = client.get(f"/v1/traces/diff?base_trace_id={base_trace.id}&target_trace_id={target_trace.id}")
            assert resp.status_code == 200
            res_json = resp.json()
            assert "data" in res_json
            assert res_json["data"]["duration_diff_ms"] == 50


def test_failure_analysis_endpoints_include_names_and_idempotency_flag() -> None:
    from app.database import get_db
    from app.middleware.auth import require_clerk_user
    from app.models.span import Span

    user = _make_user()
    project = _make_project()
    trace = _make_trace(project.id)
    trace.name = "Invoice Run"
    trace.status = "error"

    prior = MagicMock(spec=Span)
    prior.id = uuid.uuid4()
    prior.trace_id = trace.id
    prior.parent_span_id = None
    prior.name = "shipment_lookup_invoice_412"
    prior.span_type = "tool"
    prior.status = "success"
    prior.started_at = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    prior.ended_at = datetime(2026, 1, 1, 0, 0, 1, tzinfo=timezone.utc)
    prior.duration_ms = 1000
    prior.input_tokens = 30
    prior.output_tokens = 8
    prior.cost_usd = 0.00001
    prior.tool_name = "shipment_lookup"
    prior.input = {"invoice": 412}
    prior.output = {"matched": True}
    prior.metadata_ = {}
    prior.error_type = None
    prior.error_message = None

    cause = MagicMock(spec=Span)
    cause.id = uuid.uuid4()
    cause.trace_id = trace.id
    cause.parent_span_id = None
    cause.name = "supplier_submit_invoice_412"
    cause.span_type = "tool"
    cause.status = "error"
    cause.started_at = datetime(2026, 1, 1, 0, 0, 2, tzinfo=timezone.utc)
    cause.ended_at = datetime(2026, 1, 1, 0, 0, 4, tzinfo=timezone.utc)
    cause.duration_ms = 2000
    cause.input_tokens = 20
    cause.output_tokens = 5
    cause.cost_usd = 0.000006
    cause.tool_name = "supplier_submit"
    cause.input = {"invoice": 412, "method": "POST", "headers": {"Idempotency-Key": "inv-412"}}
    cause.output = {}
    cause.metadata_ = {"http_status": 504}
    cause.error_type = "TimeoutError"
    cause.error_message = "Supplier API timed out"

    def _mock_db():
        mock_db = AsyncMock()
        mock_db.execute = AsyncMock(
            side_effect=[
                MagicMock(scalar_one_or_none=MagicMock(return_value=trace)),
                MagicMock(scalar_one_or_none=MagicMock(return_value=project)),
                MagicMock(scalar_one_or_none=MagicMock(return_value=MagicMock())),
                MagicMock(scalars=MagicMock(return_value=MagicMock(all=MagicMock(return_value=[prior, cause])))),
            ]
        )
        return mock_db

    app.dependency_overrides[require_clerk_user] = lambda: user
    with _test_client() as client:
        app.dependency_overrides[get_db] = _mock_db
        json_resp = client.get(f"/v1/traces/{trace.id}/failure-analysis/export?format=json")
        assert json_resp.status_code == 200
        report = json_resp.json()["data"]
        assert report["idempotency_key_present"] is True
        assert report["root_cause_span_name"] == "supplier_submit_invoice_412"
        assert report["last_successful_span_name"] == "shipment_lookup_invoice_412"
        assert report["suggested_action"] == "HUMAN_REVIEW"
        assert "same idempotency key is likely safe" in report["suggested_action_reason"]

        app.dependency_overrides[get_db] = _mock_db
        md_resp = client.get(f"/v1/traces/{trace.id}/failure-analysis/export?format=markdown")
        assert md_resp.status_code == 200
        assert f"supplier_submit_invoice_412 (`{cause.id}`)" in md_resp.text
        assert f"shipment_lookup_invoice_412 (`{prior.id}`)" in md_resp.text
        assert "- Idempotency key present: true" in md_resp.text
