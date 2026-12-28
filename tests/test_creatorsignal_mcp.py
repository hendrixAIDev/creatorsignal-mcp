"""Comprehensive Stage 2B tests for CreatorSignal B2A MIT client, CLI, MCP server, billing vault, skills, and wheel."""

from __future__ import annotations

import hashlib
import http.server
import inspect
import json
import os
import stat
import subprocess
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Dict

import pytest

from creatorsignal_mcp import cli as b2a_cli
from creatorsignal_mcp import mcp_server
from creatorsignal_mcp.client import CreatorSignalApiError, CreatorSignalClient

REPO_ROOT = Path(__file__).resolve().parents[1]


class _MockB2AServer:
    """Thread-safe local HTTP server faithfully mimicking CreatorSignal Cloudflare Worker routes."""

    def __init__(self) -> None:
        self.trial_key = "cs_trial_aaaaaaaaaaaaaaaa11111111"
        self.paid_key = "cs_paid_bbbbbbbbbbbbbbbb22222222"
        self.keys: Dict[str, Dict[str, Any]] = {}
        self.pending_sessions: Dict[str, Dict[str, Any]] = {}
        self.signals: Dict[str, Dict[str, Any]] = {}
        self.feedback_submissions: list[Dict[str, Any]] = []
        self.feedback_auth_headers: list[str] = []
        self.redeem_ready = True
        self.echo_secret_error = False
        self.malformed_charge_secret = False
        self.unconfirmed_brief_502 = False
        self.trial_429 = False
        self.brief_delay_sec = 0.0

        server_ref = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send(self, status: int, body: Dict[str, Any], headers: Dict[str, str] | None = None) -> None:
                raw = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

            def _read_json(self) -> Dict[str, Any]:
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0:
                    return {}
                return json.loads(self.rfile.read(length).decode("utf-8"))

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/v1/showcase/mrbeast":
                    self._send(
                        200,
                        {
                            "signal_id": "showcase_mrbeast",
                            "target": "@MrBeast",
                            "source_tier": "showcase",
                            "showcase": True,
                            "cached": True,
                            "credits_charged": 0,
                            "independent_sources_count": 5,
                            "evidence_count": 8,
                            "reputation_polarity": {"positive": 308, "neutral": 640, "negative": 213, "total_classified": 1161},
                            "top_highlights": ["Verified @MrBeast 3-model consensus showcase"],
                        },
                    )
                    return

                if self.path == "/v1/signals/showcase_mrbeast/evidence":
                    self._send(
                        200,
                        {
                            "signal_id": "showcase_mrbeast",
                            "target": "@MrBeast",
                            "showcase": True,
                            "credits_charged": 0,
                            "evidence_count": 1,
                            "evidence": [
                                {
                                    "evidence_id": "ev_mb_yt_juan_01",
                                    "platform": "youtube",
                                    "url": "https://www.youtube.com/watch?v=q6fgVVmdpgY&lc=UgxDjC3eUvzAzR7-dZ94AaABAg",
                                    "title": "Viewer Comment",
                                    "excerpt": "Juan is the example of a hard-working dad",
                                    "purity": {"explicit_target_match": True, "self_authored": False, "body_citation_verified": True},
                                }
                            ],
                        },
                    )
                    return

                if self.path == "/v1/billing/quota":
                    key = self.headers.get("X-API-Key", "")
                    rec = server_ref.keys.get(key)
                    if not rec:
                        self._send(401, {"detail": {"error": "unauthorized", "message": "Invalid key"}})
                        return
                    rem = max(0, rec["quota_limit"] - rec["used_count"])
                    self._send(
                        200,
                        {
                            "api_key_tier": rec["tier"],
                            "tier": rec["tier"],
                            "is_renewable": rec["tier"] == "creator_pro",
                            "current_period_end": None,
                            "runs_used": rec["used_count"],
                            "free_quota_limit": rec["quota_limit"],
                            "quota_limit": rec["quota_limit"],
                            "remaining": rem,
                            "credits_used": rec["used_count"],
                            "credits_limit": rec["quota_limit"],
                            "credits_remaining": rem,
                        },
                    )
                    return

                if self.path.startswith("/v1/signals/") and self.path.endswith("/evidence"):
                    sid = self.path.split("/")[3]
                    sig = server_ref.signals.get(sid)
                    if not sig:
                        self._send(404, {"detail": {"error": "signal_not_found", "message": "Not found"}})
                        return
                    self._send(
                        200,
                        {
                            "signal_id": sid,
                            "target": sig["target"],
                            "credits_charged": 0,
                            "evidence_count": 1,
                            "evidence": sig["evidence"],
                        },
                    )
                    return

                self._send(404, {"detail": {"error": "not_found"}})

            def do_POST(self) -> None:  # noqa: N802
                body = self._read_json()

                if self.path == "/v1/billing/trial":
                    if server_ref.trial_429:
                        self._send(
                            429,
                            {
                                "detail": {
                                    "error": "trial_key_already_issued",
                                    "message": "A free trial key has already been issued for this IP within the last 24 hours.",
                                }
                            },
                            headers={"Retry-After": "86300"},
                        )
                        return
                    server_ref.keys[server_ref.trial_key] = {
                        "tier": "trial",
                        "quota_limit": 60,
                        "used_count": 0,
                    }
                    self._send(
                        201,
                        {
                            "status": "activated",
                            "api_key": server_ref.trial_key,
                            "tier": "trial",
                            "quota": {
                                "api_key_tier": "trial",
                                "tier": "trial",
                                "free_quota_limit": 60,
                                "quota_limit": 60,
                                "runs_used": 0,
                                "remaining": 60,
                            },
                        },
                    )
                    return

                if self.path == "/v1/billing/agent-checkout":
                    plan = str(body.get("plan") or "")
                    nonce_sha = str(body.get("nonce_sha256") or "")
                    now = int(time.time())
                    sid = f"cs_live_mocksession_{len(server_ref.pending_sessions) + 1:04d}"
                    server_ref.pending_sessions[sid] = {
                        "plan": plan,
                        "nonce_sha256": nonce_sha,
                        "created_at": now,
                    }
                    amt_map = {"starter_pack": 900, "growth_pack": 2900, "creator_pro": 3900}
                    self._send(
                        201,
                        {
                            "session_id": sid,
                            "checkout_url": f"https://checkout.stripe.com/c/pay/{sid}",
                            "plan": plan,
                            "mode": "live",
                            "amount_cents": amt_map.get(plan, 900),
                            "currency": "usd",
                            "created_at": now,
                            "expires_at": now + 3600,
                            "redeem_expires_at": now + 5400,
                        },
                    )
                    return

                if self.path == "/v1/billing/agent-redeem":
                    sid = str(body.get("session_id") or "")
                    nonce = str(body.get("nonce") or "")
                    sess = server_ref.pending_sessions.get(sid)
                    expected_hash = hashlib.sha256(nonce.encode("utf-8")).hexdigest()
                    if not sess or sess["nonce_sha256"] != expected_hash:
                        self._send(403, {"detail": {"error": "invalid_redemption_credentials"}})
                        return
                    if not server_ref.redeem_ready:
                        self._send(202, {"status": "pending_payment"})
                        return
                    plan = sess["plan"]
                    quota_map = {"starter_pack": 400, "growth_pack": 1500, "creator_pro": 3000}
                    limit = quota_map.get(plan, 400)
                    server_ref.keys[server_ref.paid_key] = {
                        "tier": plan,
                        "quota_limit": limit,
                        "used_count": 0,
                    }
                    now = int(time.time())
                    self._send(
                        200,
                        {
                            "status": "activated",
                            "api_key": server_ref.paid_key,
                            "tier": plan,
                            "plan": plan,
                            "mode": "live",
                            "quota_limit": limit,
                            "quota_remaining": limit,
                            "livemode": True,
                            "is_sandbox": False,
                            "session_id": sid,
                            "claimed_at": now,
                            "recovery_expires_at": now + 1800,
                        },
                    )
                    return

                if self.path == "/v1/feedback":
                    server_ref.feedback_submissions.append(body)
                    server_ref.feedback_auth_headers.append(
                        str(self.headers.get("Authorization") or self.headers.get("X-API-Key") or "")
                    )
                    if not isinstance(body.get("message"), str) or not body["message"].strip():
                        self._send(400, {"error": "invalid_message", "message": "Message is required."})
                        return
                    fb_id = f"creator-signal:mock-{len(server_ref.feedback_submissions)}"
                    self._send(200, {"ok": True, "id": fb_id, "status": "received"})
                    return

                if self.path == "/v1/signals":
                    key = self.headers.get("X-API-Key", "")
                    if server_ref.malformed_charge_secret:
                        self._send(
                            502,
                            {
                                "detail": {
                                    "error": "signal_collection_failed",
                                    "message": "failed",
                                    "credits_charged": key,
                                }
                            },
                        )
                        return
                    if server_ref.echo_secret_error:
                        self._send(
                            502,
                            {
                                "detail": {
                                    "error": f"leaked_{key}",
                                    "message": f"upstream failed with {key}",
                                    "upgrade_hint": f"retry with {key}",
                                }
                            },
                        )
                        return
                    rec = server_ref.keys.get(key)
                    if not rec:
                        self._send(401, {"detail": {"error": "unauthorized", "message": "Missing key"}})
                        return
                    include_x = bool(body.get("include_x"))
                    refresh = bool(body.get("refresh"))
                    target_raw = str(body.get("target") or "")
                    if not include_x and not refresh and target_raw.strip().lstrip("@").lower() == "mrbeast":
                        self._send(
                            200,
                            {
                                "signal_id": "showcase_mrbeast",
                                "target": "@MrBeast",
                                "source_tier": "showcase",
                                "showcase": True,
                                "cached": True,
                                "credits_charged": 0,
                                "independent_sources_count": 5,
                                "evidence_count": 8,
                                "reputation_polarity": {"positive": 308, "neutral": 640, "negative": 213, "total_classified": 1161},
                                "top_highlights": ["Verified @MrBeast 3-model consensus showcase"],
                            },
                        )
                        return
                    if include_x and rec["tier"] == "trial":
                        self._send(
                            402,
                            {
                                "detail": {
                                    "error": "payment_required",
                                    "code": "trial_x_forbidden",
                                    "message": "Free trial keys cannot invoke live X calls.",
                                    "upgrade_hint": "Call create_payment_link(plan='starter_pack').",
                                    "credits_charged": 0,
                                }
                            },
                        )
                        return
                    cost = 150 if include_x else 10
                    if server_ref.brief_delay_sec > 0:
                        time.sleep(server_ref.brief_delay_sec)
                    rem_before = rec["quota_limit"] - rec["used_count"]
                    if rem_before < cost:
                        self._send(
                            402,
                            {
                                "detail": {
                                    "error": "quota_exceeded",
                                    "message": f"Insufficient credits: need {cost} credits, have {rem_before} remaining.",
                                }
                            },
                        )
                        return
                    rec["used_count"] += cost
                    sid = f"sig_test_{len(server_ref.signals) + 1:04d}"
                    server_ref.signals[sid] = {
                        "target": target_raw,
                        "evidence": [
                            {
                                "evidence_id": "ev_hn_101",
                                "platform": "hackernews",
                                "url": "https://news.ycombinator.com/item?id=101",
                                "title": f"{target_raw} deep dive",
                                "excerpt": f"Verified primary discussion about {target_raw}.",
                                "purity": {"explicit_target_match": True, "self_authored": False, "body_citation_verified": True},
                            }
                        ],
                    }
                    rem = rec["quota_limit"] - rec["used_count"]
                    self._send(
                        201,
                        {
                            "signal_id": sid,
                            "target": target_raw,
                            "source_tier": "x_enriched" if include_x else "free_multi_silo",
                            "include_x": include_x,
                            "cached": False,
                            "showcase": False,
                            "credits_charged": cost,
                            "independent_sources_count": 3,
                            "evidence_count": 1,
                            "reputation_polarity": {"positive": 1, "neutral": 0, "negative": 0, "total_classified": 1},
                            "top_highlights": [f"Verified scan for {target_raw}"],
                            "quota": {"tier": rec["tier"], "credits_used": rec["used_count"], "credits_remaining": rem},
                        },
                    )
                    return

                if self.path.startswith("/v1/signals/") and self.path.endswith("/brief"):
                    key = self.headers.get("X-API-Key", "")
                    rec = server_ref.keys.get(key)
                    if not rec:
                        self._send(401, {"detail": {"error": "unauthorized"}})
                        return
                    sid = self.path.split("/")[3]
                    if sid not in server_ref.signals:
                        self._send(404, {"detail": {"error": "signal_not_found"}})
                        return
                    if server_ref.unconfirmed_brief_502:
                        self._send(
                            502,
                            {
                                "detail": {
                                    "error": "brief_generation_failed",
                                    "message": "Stage-2 brief failed (refund unconfirmed).",
                                    "credits_charged": 40,
                                    "credits_refunded": 0,
                                }
                            },
                        )
                        return
                    if server_ref.brief_delay_sec > 0:
                        time.sleep(server_ref.brief_delay_sec)
                    rem_before = rec["quota_limit"] - rec["used_count"]
                    if rem_before < 40:
                        self._send(
                            402,
                            {
                                "detail": {
                                    "error": "quota_exceeded",
                                    "message": f"Insufficient credits: need 40 credits, have {rem_before} remaining.",
                                }
                            },
                        )
                        return
                    rec["used_count"] += 40
                    self._send(
                        200,
                        {
                            "signal_id": sid,
                            "target": server_ref.signals[sid]["target"],
                            "cached": False,
                            "credits_charged": 40,
                            "brief": {
                                "engine": "gemini-4-neon",
                                "sponsor_opportunities": [
                                    {
                                        "brand_or_category": "Sony Alpha",
                                        "fit_type": "production_fit",
                                        "confidence": "high",
                                        "rationale": "Camera gear workflow match across extended blind lens testing segments with sustained viewer retention and strong credibility.",
                                        "pitch_angle": "Sponsor blind lens test",
                                        "evidence_ids": ["ev_hn_101"],
                                        "evidence_urls": ["https://news.ycombinator.com/item?id=101"],
                                    }
                                ],
                                "peer_and_comment_gaps": [
                                    {
                                        "gap_title": "Low-light handheld lens comparison",
                                        "audience_friction": "Viewers want real street footage instead of studio charts.",
                                        "opportunity": "Shoot a night walk blind test.",
                                        "evidence_ids": ["ev_hn_101"],
                                        "evidence_urls": ["https://news.ycombinator.com/item?id=101"],
                                    }
                                ],
                                "reputation_polarity_summary": {
                                    "overall_stance": "positive",
                                    "trust_drivers": [
                                        {
                                            "theme": "Blind testing transparency",
                                            "summary": "Audiences trust repeatable blind comparison methodology.",
                                            "evidence_ids": ["ev_hn_101"],
                                            "evidence_urls": ["https://news.ycombinator.com/item?id=101"],
                                        }
                                    ],
                                    "risk_polarities": [],
                                },
                                "cited_next_video_hooks": [
                                    {
                                        "hook_title": "Night Street Blind Camera Test",
                                        "angle": "Real-world low-light comparison",
                                        "why_now": "Directly answers top comment gap",
                                        "evidence_ids": ["ev_hn_101"],
                                        "evidence_urls": ["https://news.ycombinator.com/item?id=101"],
                                    }
                                ],
                            },
                            "quota": {
                                "tier": rec["tier"],
                                "credits_used": rec["used_count"],
                                "credits_remaining": rec["quota_limit"] - rec["used_count"],
                            },
                        },
                    )
                    return

                self._send(404, {"detail": {"error": "not_found"}})

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        host, port = self.httpd.server_address
        self.base_url = f"http://{host}:{port}"
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def mock_b2a_server() -> _MockB2AServer:
    srv = _MockB2AServer()
    try:
        yield srv
    finally:
        srv.close()


def test_full_trial_cogs_firewall_30_credit_preservation_and_zero_copy_paste_activation(
    mock_b2a_server: _MockB2AServer, tmp_path: Path
) -> None:
    cred_path = tmp_path / "vault" / "credentials.json"
    opened_urls: list[str] = []

    def fake_browser(url: str) -> bool:
        opened_urls.append(url)
        return True

    client = CreatorSignalClient(
        api_url=mock_b2a_server.base_url,
        credentials_path=cred_path,
        browser_opener=fake_browser,
        allow_untrusted_issuer_auto_open=True,
    )

    # 1) Claim 60-credit free trial (0600 file permissions, no raw key returned)
    trial = client.claim_free_trial(owner="pytest-agent")
    assert trial["status"] == "activated"
    assert trial["tier"] == "trial"
    assert trial["quota_limit"] == 60
    assert mock_b2a_server.trial_key not in json.dumps(trial)
    assert stat.S_IMODE(os.stat(cred_path).st_mode) == 0o600

    # 2) P2-9: Strict Python client validation rejects non-bool include_x and out-of-range max_x_posts
    with pytest.raises(CreatorSignalApiError) as bad_x:
        client.scan_signal("@MKBHD", include_x="false")  # type: ignore[arg-type]
    assert bad_x.value.status_code == 400
    with pytest.raises(CreatorSignalApiError) as bad_max:
        client.scan_signal("@MKBHD", include_x=True, max_x_posts=250)
    assert bad_max.value.status_code == 400

    # 3) Trial key blocked on include_x=True with HTTP 402 (and NOT marked exhausted!)
    with pytest.raises(CreatorSignalApiError) as exc_info:
        client.scan_signal("@MKBHD", target_type="creator", include_x=True)
    assert exc_info.value.status_code == 402
    assert exc_info.value.error_code == "trial_x_forbidden"

    # 4) P2-13: 30 credits left -> 40-credit brief fails with insufficient_credits WITHOUT sidelining key!
    mock_b2a_server.keys[mock_b2a_server.trial_key]["used_count"] = 20  # 40 left -> scan (10) leaves 30!
    partial = client.scan_signal("@MKBHD", target_type="creator", with_brief=True)
    assert partial["signal_id"].startswith("sig_test_")
    assert partial["scan_credits_charged"] == 10
    assert partial["brief_credits_charged"] == 0
    assert partial["total_credits_charged"] == 10
    assert partial["brief_error"]["error"] == "insufficient_credits"
    # Key MUST still be usable for 0-credit evidence read AND another 10-credit scan!
    ev = client.get_evidence(partial["signal_id"])
    assert ev["evidence_count"] == 1
    second_scan = client.scan_signal("@Fireship", target_type="creator")
    assert second_scan["credits_charged"] == 10

    # 5) Zero-copy-paste Stripe Checkout (defaults to starter_pack $9 / 400 credits) -> auto-activates in same turn!
    checkout_res = client.create_payment_link(open_browser=True, wait_seconds=5)
    assert checkout_res["status"] == "activated"
    assert checkout_res["tier"] == "starter_pack"
    assert len(opened_urls) == 1
    assert opened_urls[0].startswith("https://checkout.stripe.com/c/pay/cs_live_mocksession_")
    assert mock_b2a_server.paid_key not in json.dumps(checkout_res)

    # 6) Paid starter_pack key unlocks include_x=True (150 credits, max_x_posts=100)
    paid_scan = client.scan_signal("AI coding agents", target_type="topic", include_x=True, max_x_posts=100)
    assert paid_scan["source_tier"] == "x_enriched"
    assert paid_scan["credits_charged"] == 150

    # 7) Billing status returns masked key preview and live remaining credits (400 - 150 = 250)
    status = client.get_billing_status(check_remote_quota=True)
    assert status["configured"] is True
    assert status["tier"] == "starter_pack"
    assert status["quota"]["remaining"] == 250
    assert mock_b2a_server.paid_key not in json.dumps(status)


def test_p1_6_cli_api_url_override_isolation_and_p2_14_error_scrubbing(
    mock_b2a_server: _MockB2AServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cred_path = tmp_path / "iso_vault" / "credentials.json"
    ambient_secret = "cs_paid_ambient_secret_99998888"
    monkeypatch.setenv("CREATORSIGNAL_API_KEY", ambient_secret)
    monkeypatch.setenv("CREATORSIGNAL_CREDENTIALS_PATH", str(cred_path))
    monkeypatch.delenv("CREATORSIGNAL_API_URL", raising=False)

    # P1-6: Passing --api-url to an untrusted origin MUST NOT send ambient CREATORSIGNAL_API_KEY!
    untrusted_client = CreatorSignalClient(api_url="https://fixture.invalid", credentials_path=cred_path)
    resolved_key, resolved_origin, _meta = untrusted_client._resolve_auth()
    assert resolved_key is None
    assert resolved_origin == "https://fixture.invalid"

    # P2-14: Echoed key in error, message, AND upgrade_hint is completely scrubbed on CLI stderr!
    monkeypatch.setenv("CREATORSIGNAL_API_URL", mock_b2a_server.base_url)
    mock_b2a_server.echo_secret_error = True
    rc = b2a_cli.main(["signal", "@Fireship", "--json"])
    assert rc == 1
    stderr_text = capsys.readouterr().err
    assert ambient_secret not in stderr_text
    parsed_err = json.loads(stderr_text)
    assert parsed_err["error"] == "upstream_error"
    assert "[REDACTED]" in parsed_err["message"]
    assert "[REDACTED]" in parsed_err["upgrade_hint"]


def test_mcp_tools_strict_types_no_api_url_and_headless_zero_blind_block(
    mock_b2a_server: _MockB2AServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cred_path = tmp_path / "mcp_vault" / "credentials.json"
    monkeypatch.setenv("CREATORSIGNAL_API_URL", mock_b2a_server.base_url)
    monkeypatch.setenv("CREATORSIGNAL_CREDENTIALS_PATH", str(cred_path))
    monkeypatch.delenv("CREATORSIGNAL_API_KEY", raising=False)

    # Security invariant: NONE of the 8 MCP tools expose an LLM-controlled `api_url` parameter
    all_tools = [
        mcp_server.scan_creator_signal,
        mcp_server.scan_topic_signal,
        mcp_server.get_signal_evidence,
        mcp_server.generate_signal_brief,
        mcp_server.claim_free_trial,
        mcp_server.create_payment_link,
        mcp_server.activate_paid_key,
        mcp_server.get_billing_status,
    ]
    for fn in all_tools:
        assert "api_url" not in inspect.signature(fn).parameters

    # Strict bool/int validation rejects stringified booleans before any HTTP call
    bad_bool = json.loads(mcp_server.scan_creator_signal("@MKBHD", include_x="true"))  # type: ignore[arg-type]
    assert bad_bool["status"] == "error"

    # Unauthenticated @MrBeast showcase works at 0 credits
    mb = json.loads(mcp_server.scan_creator_signal("@MrBeast"))
    assert mb["signal_id"] == "showcase_mrbeast"
    assert mb["credits_charged"] == 0

    # Claim 60-credit trial via MCP tool (masked preview only)
    tr = json.loads(mcp_server.claim_free_trial())
    assert tr["status"] == "activated"
    assert tr["quota_limit"] == 60
    assert mock_b2a_server.trial_key not in json.dumps(tr)

    # Headless / PYTEST_CURRENT_TEST zero-blind-block checkout -> returns pending_payment immediately
    mock_b2a_server.redeem_ready = False
    t0 = time.monotonic()
    link = json.loads(mcp_server.create_payment_link("growth_pack", open_browser=True, wait_seconds=30))
    elapsed = time.monotonic() - t0
    assert elapsed < 3.0
    assert link["status"] == "pending_payment"
    assert link["checkout_url"].startswith("https://checkout.stripe.com/c/pay/")

    # Once payment settles, activate_paid_key redeems cleanly
    mock_b2a_server.redeem_ready = True
    act = json.loads(mcp_server.activate_paid_key(wait_seconds=5))
    assert act["status"] == "activated"
    assert act["tier"] == "growth_pack"
    assert mock_b2a_server.paid_key not in json.dumps(act)

    # Topic scan + evidence + brief + billing status via MCP
    top = json.loads(mcp_server.scan_topic_signal("creator economy"))
    assert top["credits_charged"] == 10
    ev = json.loads(mcp_server.get_signal_evidence(top["signal_id"]))
    assert ev["evidence_count"] == 1
    br = json.loads(mcp_server.generate_signal_brief(top["signal_id"]))
    assert br["credits_charged"] == 40
    st = json.loads(mcp_server.get_billing_status())
    assert st["tier"] == "growth_pack"


def test_cli_surfaces_registry_metadata_wheel_skills_and_real_stdio_mcp(
    mock_b2a_server: _MockB2AServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cred_path = tmp_path / "cli_vault" / "credentials.json"
    monkeypatch.setenv("CREATORSIGNAL_API_URL", mock_b2a_server.base_url)
    monkeypatch.setenv("CREATORSIGNAL_CREDENTIALS_PATH", str(cred_path))
    monkeypatch.delenv("CREATORSIGNAL_API_KEY", raising=False)

    # Standalone MIT CLI: billing trial + signal + evidence + root CLI
    assert b2a_cli.main(["billing", "--json", "trial"]) == 0
    out_trial = json.loads(capsys.readouterr().out)
    assert out_trial["status"] == "activated"

    assert b2a_cli.main(["signal", "@MrBeast", "--json"]) == 0
    out_sig = json.loads(capsys.readouterr().out)
    assert out_sig["signal_id"] == "showcase_mrbeast"

    assert b2a_cli.main(["evidence", "showcase_mrbeast", "--json"]) == 0
    out_ev = json.loads(capsys.readouterr().out)
    assert out_ev["evidence_count"] == 1

    # P1-8: Official MCP Registry server.json constraints (io.github.hendrixAIDev/creatorsignal, <=100 chars)
    server_json = json.loads((REPO_ROOT / "server.json").read_text(encoding="utf-8"))
    assert server_json["$schema"] == "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
    assert server_json["name"] == "io.github.hendrixAIDev/creatorsignal"
    assert len(server_json["description"]) <= 100
    assert server_json["packages"][0]["identifier"] == "creatorsignal-mcp"

    assert (REPO_ROOT / "agent-quickstart.md").is_file()
    assert (REPO_ROOT / "glama.json").is_file()

    # P1-7, P1-8, P2-15: Build clean wheel into temp dir, assert 4 skills + ownership marker,
    # install into clean isolated venv, and run REAL bare `creatorsignal-mcp` stdio initialize + tools/list!
    with tempfile.TemporaryDirectory(prefix="cs_wheel_test_") as td:
        td_path = Path(td)
        dist_dir = td_path / "dist"
        subprocess.run(
            ["uv", "build", "--wheel", "--out-dir", str(dist_dir)],
            cwd=str(REPO_ROOT),
            check=True,
            capture_output=True,
            text=True,
        )
        wheels = list(dist_dir.glob("creatorsignal_mcp-*.whl"))
        assert len(wheels) == 1
        whl = wheels[0]

        with zipfile.ZipFile(whl, "r") as zf:
            names = set(zf.namelist())
            for skill in (
                "creator-sponsor-intel",
                "comment-gap-ideation",
                "topic-radar",
                "brand-sentiment-audit",
            ):
                assert f"creatorsignal_mcp/skills/{skill}/SKILL.md" in names
            meta_name = next(n for n in names if n.endswith(".dist-info/METADATA"))
            meta_text = zf.read(meta_name).decode("utf-8")
            assert "<!-- mcp-name: io.github.hendrixAIDev/creatorsignal -->" in meta_text

        venv_dir = td_path / "venv"
        subprocess.run(["uv", "venv", "--python", "3.11", str(venv_dir)], check=True, capture_output=True, text=True)
        subprocess.run(
            ["uv", "pip", "install", "--python", str(venv_dir / "bin" / "python"), str(whl)],
            check=True,
            capture_output=True,
            text=True,
        )
        mcp_bin = str(venv_dir / "bin" / "creatorsignal-mcp")

        # 1) Verify `creatorsignal-mcp --version`
        ver_proc = subprocess.run([mcp_bin, "--version"], check=True, capture_output=True, text=True)
        assert ver_proc.stdout.strip() == "creatorsignal-mcp 0.1.5"

        # 2) Verify BARE `creatorsignal-mcp` launches real MCP stdio server and lists all 9 tools
        #    (keep stdin open until id=2 arrives to avoid EOF race before tools/list flushes)
        init_req = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest-mcp-probe", "version": "1.0"},
                },
            }
        )
        inited_notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        list_req = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})

        proc = subprocess.Popen(
            [mcp_bin],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        try:
            proc.stdin.write(f"{init_req}\n")
            proc.stdin.flush()
            init_resp: Dict[str, Any] | None = None
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                line = proc.stdout.readline()
                if not line:
                    break
                if line.strip().startswith("{"):
                    msg = json.loads(line)
                    if msg.get("id") == 1:
                        init_resp = msg
                        break
            assert init_resp is not None, f"Missing initialize response; stderr={proc.stderr.read()!r}"
            assert init_resp["result"]["serverInfo"]["name"] == "creatorsignal-mcp"
            assert init_resp["result"]["serverInfo"]["version"] == "0.1.5"

            proc.stdin.write(f"{inited_notif}\n{list_req}\n")
            proc.stdin.flush()
            tools_resp: Dict[str, Any] | None = None
            while time.monotonic() < deadline:
                line = proc.stdout.readline()
                if not line:
                    break
                if line.strip().startswith("{"):
                    msg = json.loads(line)
                    if msg.get("id") == 2:
                        tools_resp = msg
                        break
            assert tools_resp is not None, f"Missing tools/list response; stderr={proc.stderr.read()!r}"
            proc.stdin.close()
            assert proc.wait(timeout=15) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
        tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
        assert tool_names == {
            "scan_creator_signal",
            "scan_topic_signal",
            "get_signal_evidence",
            "generate_signal_brief",
            "claim_free_trial",
            "create_payment_link",
            "activate_paid_key",
            "get_billing_status",
            "submit_feedback",
        }
        for t in tools_resp["result"]["tools"]:
            props = t.get("inputSchema", {}).get("properties", {})
            assert "api_url" not in props


def test_stage2d_p2_13_charge_uncertainty_zero_balance_reads_p2_14_malformed_charge_and_copy_alignment(
    mock_b2a_server: _MockB2AServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cred_path = tmp_path / "s2d_vault" / "credentials.json"
    monkeypatch.setenv("CREATORSIGNAL_API_URL", mock_b2a_server.base_url)
    monkeypatch.setenv("CREATORSIGNAL_CREDENTIALS_PATH", str(cred_path))
    monkeypatch.delenv("CREATORSIGNAL_API_KEY", raising=False)

    client = CreatorSignalClient(api_url=mock_b2a_server.base_url, credentials_path=cred_path)
    client.claim_free_trial(owner="s2d-tester")

    # P2-13: Brief 502 with unconfirmed refund (`credits_charged: 40, credits_refunded: 0`) propagates total=50 & refund_unconfirmed=True
    mock_b2a_server.unconfirmed_brief_502 = True
    uncertain = client.scan_signal("@Fireship", with_brief=True)
    assert uncertain["scan_credits_charged"] == 10
    assert uncertain["brief_credits_charged"] == 40
    assert uncertain["total_credits_charged"] == 50
    assert uncertain["refund_unconfirmed"] is True
    assert uncertain["signal_id"].startswith("sig_test_")
    mock_b2a_server.unconfirmed_brief_502 = False

    # P2-13: Even when key reaches 0 remaining credits (marked exhausted), 0-credit owner evidence read STILL works!
    client.billing.mark_key_exhausted(mock_b2a_server.trial_key, mock_b2a_server.base_url)
    ev_zero = client.get_evidence(uncertain["signal_id"])
    assert ev_zero["evidence_count"] == 1

    # P2-14: Malformed non-int credits_charged echoing raw key -> clean JSON error, ZERO secret or ValueError traceback on stderr!
    leaked_key = "cs_paid_echoed_in_charge_99997777"
    monkeypatch.setenv("CREATORSIGNAL_API_KEY", leaked_key)
    mock_b2a_server.malformed_charge_secret = True
    rc = b2a_cli.main(["signal", "@Fireship", "--json"])
    assert rc == 1
    err_out = capsys.readouterr().err
    assert leaked_key not in err_out
    assert "ValueError" not in err_out
    assert json.loads(err_out)["error"] == "malformed_upstream_response"
    mock_b2a_server.malformed_charge_secret = False

    # Copy alignment: assert 60 free credits + all 3 paid plans (starter_pack, growth_pack, creator_pro) & zero stale "50 free"
    parser = b2a_cli.build_parser()
    sig_help = parser._subparsers._group_actions[0].choices["signal"].format_help()  # type: ignore[union-attr]
    assert "starter_pack" in sig_help and "growth_pack" in sig_help and "creator_pro" in sig_help
    assert "10-100" in sig_help

    scan_doc = mcp_server.scan_creator_signal.__doc__ or ""
    assert "60" in scan_doc and "starter_pack" in scan_doc and "growth_pack" in scan_doc and "creator_pro" in scan_doc
    assert "100% non-expiring" not in scan_doc

    for rel in (
        "creatorsignal_mcp/client.py",
        "creatorsignal_mcp/cli.py",
        "creatorsignal_mcp/mcp_server.py",
        "skills/creator-sponsor-intel/SKILL.md",
        "skills/comment-gap-ideation/SKILL.md",
        "skills/topic-radar/SKILL.md",
        "skills/brand-sentiment-audit/SKILL.md",
    ):
        txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "50 free" not in txt.lower(), f"Stale '50 free' copy found in {rel}"
        assert "50-credit" not in txt.lower(), f"Stale '50-credit' copy found in {rel}"


def test_phase2_ux_brief_timeout_set_key_429_recovery_tty_skills_and_full_brief_rendering(
    mock_b2a_server: _MockB2AServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cred_path = tmp_path / "p2_vault" / "credentials.json"
    monkeypatch.setenv("CREATORSIGNAL_API_URL", mock_b2a_server.base_url)
    monkeypatch.setenv("CREATORSIGNAL_CREDENTIALS_PATH", str(cred_path))
    monkeypatch.delenv("CREATORSIGNAL_API_KEY", raising=False)

    # P0-1: Default timeout is 35.0s and dedicated brief timeout is 120.0s
    c_defaults = CreatorSignalClient(api_url=mock_b2a_server.base_url, credentials_path=cred_path)
    assert c_defaults.timeout == 35.0
    assert c_defaults.brief_timeout == 120.0

    # P0-4: `creatorsignal billing trial` on 429 exits 1 with recovery_hint + CLI upgrade_hint
    mock_b2a_server.trial_429 = True
    rc_429 = b2a_cli.main(["billing", "--json", "trial"])
    assert rc_429 == 1
    out_429 = json.loads(capsys.readouterr().out)
    assert out_429["status"] == "trial_already_issued"
    assert "creatorsignal billing set-key" in out_429["recovery_hint"]
    assert "creatorsignal billing checkout" in out_429["upgrade_hint"]
    mock_b2a_server.trial_429 = False

    # P0-4: `creatorsignal billing set-key <key>` validates, verifies remotely, writes 0600 vault, never echoes raw key
    mock_b2a_server.keys[mock_b2a_server.trial_key] = {"tier": "trial", "quota_limit": 60, "used_count": 0}
    assert b2a_cli.main(["billing", "--json", "set-key", mock_b2a_server.trial_key]) == 0
    saved_out = capsys.readouterr().out
    assert mock_b2a_server.trial_key not in saved_out
    saved_json = json.loads(saved_out)
    assert saved_json["status"] == "saved"
    assert saved_json["stored"] is True
    assert saved_json["credits_remaining"] == 60
    assert stat.S_IMODE(os.stat(cred_path).st_mode) == 0o600

    # P2-3: `billing status` and MCP `get_billing_status` include credits_used / credits_limit / credits_remaining
    st_mcp = json.loads(mcp_server.get_billing_status())
    assert st_mcp["credits_used"] == 0
    assert st_mcp["credits_limit"] == 60
    assert st_mcp["credits_remaining"] == 60
    assert st_mcp["quota"]["credits_remaining"] == 60

    # P1-6: CLI 402 rewrites MCP upgrade_hint to CLI-native `creatorsignal billing checkout`
    rc_x = b2a_cli.main(["signal", "@MKBHD", "--include-x", "--json"])
    assert rc_x == 1
    err_x = json.loads(capsys.readouterr().err)
    assert "creatorsignal billing checkout" in err_x["upgrade_hint"]
    assert "create_payment_link" not in err_x["upgrade_hint"]

    # P1-6: `signal --help` states 0/10/150/+40 credit costs; MCP 4 zero-credit tools state `(0 credits)`
    parser = b2a_cli.build_parser()
    sig_help = " ".join(parser._subparsers._group_actions[0].choices["signal"].format_help().split())  # type: ignore[union-attr]
    assert "0 credits @MrBeast showcase / 10 credits standard / 150 credits --include-x / +40 credits --brief" in sig_help
    for fn in (
        mcp_server.claim_free_trial,
        mcp_server.create_payment_link,
        mcp_server.activate_paid_key,
        mcp_server.get_billing_status,
    ):
        assert "(0 credits)" in (fn.__doc__ or "")

    # P1-6: Non-JSON `creatorsignal brief` prints stderr progress notice & renders ALL 4 sections + clickable URLs without 120-char slice
    assert b2a_cli.main(["signal", "@MKBHD", "--json"]) == 0
    sig_id = json.loads(capsys.readouterr().out)["signal_id"]
    assert b2a_cli.main(["brief", sig_id]) == 0
    captured = capsys.readouterr()
    assert "Generating Stage-2 AI Deep Brief" in captured.err
    assert "## Reputation & Polarity Summary" in captured.out
    assert "## Sponsor Opportunities" in captured.out
    assert "sustained viewer retention and strong credibility." in captured.out  # no 120-char truncation!
    assert "## Peer & Comment Gaps" in captured.out
    assert "## Cited Next-Video Hooks" in captured.out
    assert "https://news.ycombinator.com/item?id=101" in captured.out

    # P0-1: Simulated client read timeout on `generate_brief` reports credit_settlement_unknown=True & credits_charged=None
    c_short = CreatorSignalClient(api_url=mock_b2a_server.base_url, credentials_path=cred_path, brief_timeout=0.05)
    mock_b2a_server.brief_delay_sec = 0.25
    try:
        with pytest.raises(CreatorSignalApiError) as to_exc:
            c_short.generate_brief(sig_id)
        to_dict = to_exc.value.to_dict()
        assert to_dict["credit_settlement_unknown"] is True
        assert to_dict["credits_charged"] is None
        assert f"creatorsignal brief {sig_id}" in to_dict["message"]
    finally:
        mock_b2a_server.brief_delay_sec = 0.0

    # P1-7: `creatorsignal skills install --target <tmp>` installs all 4 SKILL.md packs
    skills_dst = tmp_path / "installed_skills"
    assert b2a_cli.main(["skills", "install", "--target", str(skills_dst), "--json"]) == 0
    skills_res = json.loads(capsys.readouterr().out)
    assert skills_res["skills_installed"] == 4
    for skill in ("creator-sponsor-intel", "comment-gap-ideation", "topic-radar", "brand-sentiment-audit"):
        assert (skills_dst / skill / "SKILL.md").is_file()

    # P1-4: TTY launch prints friendly stderr hint before mcp.run()
    ran_mcp: list[bool] = []
    monkeypatch.setattr(mcp_server.mcp, "run", lambda: ran_mcp.append(True))
    monkeypatch.setattr(mcp_server.sys.stdin, "isatty", lambda: True)
    mcp_server.run_mcp_server()
    tty_err = capsys.readouterr().err
    assert ran_mcp == [True]
    assert "creatorsignal-mcp is a stdio MCP server" in tty_err
    assert "creatorsignal --help" in tty_err

    # R1 P2-c: Mid-flight non-timeout connection drop (e.g. RemoteDisconnected / ConnectionResetError)
    # on credit-charging POST marks credit_settlement_unknown=True & credits_charged=None!
    import http.client
    import io
    import urllib.request

    class _DroppingOpener:
        def open(self, req: Any, timeout: float = 0.0) -> Any:
            raise http.client.RemoteDisconnected("Remote end closed connection without response")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **kw: _DroppingOpener())
    with pytest.raises(CreatorSignalApiError) as drop_exc:
        c_defaults.generate_brief(sig_id)
    drop_dict = drop_exc.value.to_dict()
    assert drop_dict["credit_settlement_unknown"] is True
    assert drop_dict["credits_charged"] is None
    assert drop_dict["refund_unconfirmed"] is True
    assert f"creatorsignal brief {sig_id}" in drop_dict["message"]

    with pytest.raises(CreatorSignalApiError) as scan_drop_exc:
        c_defaults.scan_signal("@Fireship")
    scan_drop_dict = scan_drop_exc.value.to_dict()
    assert scan_drop_dict["credit_settlement_unknown"] is True
    assert scan_drop_dict["credits_charged"] is None
    monkeypatch.undo()

    # Re-bind env vars after undo for R1 P2-g stdin/prompt `billing set-key` checks
    monkeypatch.setenv("CREATORSIGNAL_API_URL", mock_b2a_server.base_url)
    monkeypatch.setenv("CREATORSIGNAL_CREDENTIALS_PATH", str(cred_path))
    monkeypatch.delenv("CREATORSIGNAL_API_KEY", raising=False)

    # R1 P2-g: `billing set-key --stdin` reads from stdin without exposing key in argv
    monkeypatch.setattr(b2a_cli.sys, "stdin", io.StringIO(f"{mock_b2a_server.trial_key}\n"))
    assert b2a_cli.main(["billing", "--json", "set-key", "--stdin"]) == 0
    stdin_out = capsys.readouterr().out
    assert mock_b2a_server.trial_key not in stdin_out
    assert json.loads(stdin_out)["status"] == "saved"

    # R1 P2-g: omitting positional key on interactive TTY falls back to getpass.getpass()
    class _FakeTty(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(b2a_cli.sys, "stdin", _FakeTty(""))
    monkeypatch.setattr(b2a_cli.getpass, "getpass", lambda _prompt="": mock_b2a_server.trial_key)
    assert b2a_cli.main(["billing", "--json", "set-key"]) == 0
    prompt_out = capsys.readouterr().out
    assert mock_b2a_server.trial_key not in prompt_out
    assert json.loads(prompt_out)["status"] == "saved"




def test_claude_plugin_manifest_and_mcp_json() -> None:
    plugin = json.loads((REPO_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert plugin["name"] == "creatorsignal"
    assert plugin["version"] == "0.1.5"
    assert plugin["license"] == "MIT"
    mcp_cfg = json.loads((REPO_ROOT / ".mcp.json").read_text(encoding="utf-8"))
    assert mcp_cfg["mcpServers"]["creatorsignal"]["type"] == "http"
    assert mcp_cfg["mcpServers"]["creatorsignal"]["url"] == "https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev/mcp"


def test_feedback_cli_mcp_and_local_scrubbing(
    mock_b2a_server: _MockB2AServer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cred_path = tmp_path / "fb_vault" / "credentials.json"
    monkeypatch.setenv("CREATORSIGNAL_API_URL", mock_b2a_server.base_url)
    monkeypatch.setenv("CREATORSIGNAL_CREDENTIALS_PATH", str(cred_path))
    monkeypatch.delenv("CREATORSIGNAL_API_KEY", raising=False)

    rc = b2a_cli.main(
        [
            "feedback",
            "Podcast fallback note at /Users/hendrix/dev with cs_trial_secret1234567890, alice@example.com, 415-555-1234",
            "--kind",
            "bug",
            "--command",
            "creatorsignal signal @MKBHD",
            "--error-code",
            "podcast_empty",
            "--alias",
            "bob@example.com",
        ]
    )
    assert rc == 0
    assert capsys.readouterr().out.strip().startswith("Feedback submitted to CreatorSignal inbox (id: ")
    sub1 = mock_b2a_server.feedback_submissions[0]
    assert mock_b2a_server.feedback_auth_headers[0] == ""
    assert sub1["surface"] == "cli"
    assert sub1["version"] == "0.1.5"
    assert "cs_trial_secret1234567890" not in sub1["message"]
    assert "alice@example.com" not in sub1["message"]
    assert "/Users/hendrix" not in sub1["message"]

    mcp_res = json.loads(
        mcp_server.submit_feedback(
            message="Error via /sse/k/cs_paid_topsecret12345 and C:\\Users\\alice\\repo",
            kind="error_report",
            context={"user@example.com": "v1", "__proto__": {"bad": 1}, "user_token": "raw"},
            idempotency_key="cs_live_secret1234567890",
        )
    )
    assert mcp_res["ok"] is True
    sub2 = mock_b2a_server.feedback_submissions[-1]
    assert sub2["idempotency_key"].startswith("h_")
    assert "cs_live_secret1234567890" not in json.dumps(sub2)
    assert "__proto__" not in sub2["context"]
    assert sub2["context"]["user_token"] == "[REDACTED]"
