from __future__ import annotations

from tycho.server.lifecycle import build_live_digest_text, parse_hitl_callback_data


def test_build_live_digest_text_contains_metrics() -> None:
    digest = build_live_digest_text(pending_approvals=2)
    assert "TYCHO Morning Digest" in digest
    assert "Pending Approvals: 2" in digest


def test_parse_hitl_callback_data() -> None:
    assert parse_hitl_callback_data("approve:abc123") == ("abc123", True)
    assert parse_hitl_callback_data("reject:xyz789") == ("xyz789", False)
    assert parse_hitl_callback_data("invalid") is None
    assert parse_hitl_callback_data("approve:") is None
