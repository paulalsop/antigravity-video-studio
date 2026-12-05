"""Tests for dual-station routing, 0600 credentials, secret redaction, and loopback auth callback."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

from auth_store import AuthStore, BrowserAuthManager, detect_station_from_key
from redaction import RedactingFilter, mask_api_key, redact_obj, redact_text


def test_dual_station_detection_and_0600_storage(tmp_path: Path) -> None:
    assert detect_station_from_key("sk-cn-abcdef1234567890") == "cn"
    assert detect_station_from_key("sk-global9876543210") == "global"

    store = AuthStore(tmp_path / "data")
    st_cn = store.save_api_key("sk-cn-secretkey99887766")
    assert st_cn["station"] == "cn"
    assert st_cn["api_base"] == "https://cn-api.aitoken.tools/v1"
    assert st_cn["currency"] == "CNY"
    assert "sk-cn-secretkey99887766" not in str(st_cn)

    # Verify strict 0600 file permissions on credentials.json
    mode = os.stat(store.credentials_path).st_mode & 0o777
    assert mode == 0o600

    # Save global key and verify auto-switch to global station
    st_gl = store.save_api_key("sk-globalsecret11223344")
    assert st_gl["station"] == "global"
    assert st_gl["api_base"] == "https://api.aitoken.tools/v1"
    assert st_gl["currency"] == "USD"
    assert "sk-globalsecret11223344" not in str(st_gl)

    # Switch back to CN and verify key retained
    switched = store.switch_station("cn")
    assert switched["station"] == "cn"
    assert switched["authenticated"] is True
    assert store.get_api_key("cn") == "sk-cn-secretkey99887766"
    assert store.get_api_key("global") == "sk-globalsecret11223344"


def test_full_pipeline_redaction_and_log_filter() -> None:
    raw = "Authorization: Bearer sk-cn-supersecretvalue123 and api_key=sk-anothersecret987654"
    scrubbed = redact_text(raw)
    assert "supersecretvalue123" not in scrubbed
    assert "anothersecret987654" not in scrubbed
    assert "***REDACTED***" in scrubbed

    nested = {
        "api_key": "sk-cn-abcdef123456789",
        "headers": {"Authorization": "Bearer sk-xyz9876543210"},
        "message": "Failed calling with sk-cn-leaktest99999",
    }
    safe = redact_obj(nested)
    assert "abcdef123456789" not in str(safe)
    assert "xyz9876543210" not in str(safe)
    assert "leaktest99999" not in str(safe)
    assert mask_api_key("sk-cn-abcdef123456789").startswith("sk-cn-abcd")

    # Verify logging filter scrubs formatted records
    rec = logging.LogRecord(
        name="avt.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Using key %s",
        args=("sk-cn-logsecret123456",),
        exc_info=None,
    )
    flt = RedactingFilter()
    assert flt.filter(rec) is True
    assert "logsecret123456" not in (rec.msg % rec.args)


def test_loopback_browser_auth_state_verification_and_completion(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "data")
    mgr = BrowserAuthManager(store, default_ttl_seconds=30)
    try:
        sess = mgr.start_session(station="cn")
        parsed = urlparse(sess["auth_url"])
        qs = parse_qs(parsed.query)
        state = qs["state"][0]
        assert parsed.netloc == "cn.aitoken.tools"
        assert parsed.path == "/cli-auth"
        assert qs["client"][0] == "avt"

        cb_url = sess["callback_url"]

        # 1. Forged/mismatched state MUST be rejected with 403
        bad = httpx.post(
            cb_url,
            json={"state": "forged-state-token", "api_key": "sk-cn-hijacked123456"},
            timeout=5.0,
        )
        assert bad.status_code == 403
        assert store.get_api_key("cn") is None

        # 2. Valid state completes session & persists 0600 key
        ok = httpx.post(
            cb_url,
            json={"state": state, "api_key": "sk-cn-browserauthkey987654"},
            timeout=5.0,
        )
        assert ok.status_code == 200
        assert ok.json()["ok"] is True

        polled = mgr.poll_session(sess["session_id"])
        assert polled["status"] == "completed"
        assert polled["auth"]["authenticated"] is True
        assert store.get_api_key("cn") == "sk-cn-browserauthkey987654"
        assert (os.stat(store.credentials_path).st_mode & 0o777) == 0o600
    finally:
        mgr.close_all()


def test_loopback_browser_auth_expiry(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "data")
    mgr = BrowserAuthManager(store, default_ttl_seconds=5)
    try:
        sess = mgr.start_session(station="global", ttl_seconds=5)
        # Force expiry timestamp in the past to test deterministic timeout cleanup
        internal = mgr._sessions[sess["session_id"]]
        internal.expires_at = time.time() - 1.0
        polled = mgr.poll_session(sess["session_id"])
        assert polled["status"] == "expired"
    finally:
        mgr.close_all()
