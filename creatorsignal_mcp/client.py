"""Core Python client for the CreatorSignal B2A Cloud API & Zero-Copy-Paste Billing Vault."""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from . import __version__
from .agent_billing_client import (
    DEFAULT_ALLOWED_CHECKOUT_HOSTS,
    AgentBillingError,
    AgentBillingVaultClient,
    _SameOriginRedirectHandler,
    _get_in_flight_secrets,
    normalize_issuer_origin,
)

DEFAULT_CREATORSIGNAL_API_URL = "https://creatorsignal-b2a-api.hendrix-ai-dev.workers.dev"
DEFAULT_PLAN = "starter_pack"
VALID_PLANS = ("starter_pack", "growth_pack", "creator_pro")
SUBSCRIPTION_PLANS: tuple[str, ...] = ("creator_pro",)
_SIGNAL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_API_KEY_RE = re.compile(r"^cs_[a-z]+_[A-Za-z0-9_-]{8,}$")
DEFAULT_TIMEOUT_SEC = 35.0
DEFAULT_BRIEF_TIMEOUT_SEC = 120.0

VALID_FEEDBACK_KINDS = ("bug", "ux", "feature", "praise", "error_report")
VALID_FEEDBACK_SURFACES = ("web", "cli", "mcp", "connector")
MAX_FEEDBACK_MESSAGE_CHARS = 2000
MAX_FEEDBACK_CONTEXT_CHARS = 2000
MAX_FEEDBACK_CONTEXT_DEPTH = 3
MAX_FEEDBACK_CONTEXT_KEYS = 20
MAX_FEEDBACK_ALIAS_CHARS = 64
_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_:-]{1,80}$")
_SENSITIVE_FEEDBACK_KEY_RE = re.compile(
    r"token|secret|api_?key|password|authorization|cookie|session|email|phone|mobile|bearer",
    re.IGNORECASE,
)
_FORBIDDEN_FEEDBACK_CONTEXT_KEYS = frozenset({"__proto__", "constructor", "prototype"})
_FB_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]+=*", re.IGNORECASE)
_FB_MCP_KEY_PATH_RE = re.compile(r"/(mcp|sse)/k/[^/\s\"'?#]+", re.IGNORECASE)
_FB_QUERY_SECRET_RE = re.compile(r"([?&](?:api_?key|token|secret|password|code|sig)=)[^&\s\"']+", re.IGNORECASE)
_FB_PREFIX_KEY_RE = re.compile(r"\b(?:cs|cso|csr|rg|lr|sk|pk|rk|whsec)_(?:live|test|[A-Za-z0-9])[A-Za-z0-9_-]{10,}\b")
_FB_SK_DASH_KEY_RE = re.compile(r"\bsk-(?:proj|ant)-[A-Za-z0-9_-]{10,}\b")
_FB_GOOGLE_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")
_FB_GITHUB_KEY_RE = re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b")
_FB_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_FB_US_PHONE_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:\+?1[\s.-]?)?(?:\(\d{3}\)[\s.-]?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?![A-Za-z0-9_-])"
)
_FB_CN_PHONE_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:\+?86[\s.-]?)?1[3-9]\d[\s.-]?\d{4}[\s.-]?\d{4}(?![A-Za-z0-9_-])"
)
_FB_E164_PHONE_RE = re.compile(
    r"(?<![A-Za-z0-9_-])\+[1-9]\d{0,3}(?:[\s.-]?\(?\d{1,4}\)?){2,5}(?![A-Za-z0-9_-])"
)
_FB_HOME_PATH_RE = re.compile(r"/(?:Users|home)/[^/\s\"'\\]+(?=/|$|\s|[\"'])")
_FB_WIN_HOME_PATH_RE = re.compile(r"[A-Za-z]:\\Users\\[^\\\s\"']+(?=\\|$|\s|[\"'])")


def scrub_feedback_text(raw: str) -> str:
    """Scrub secrets, emails, phone numbers, and local home paths before sending feedback."""
    text = str(raw or "")
    text = _FB_BEARER_RE.sub("Bearer [REDACTED]", text)
    text = _FB_MCP_KEY_PATH_RE.sub(r"/\1/k/[REDACTED]", text)
    text = _FB_QUERY_SECRET_RE.sub(r"\1[REDACTED]", text)
    text = _FB_PREFIX_KEY_RE.sub("[REDACTED_KEY]", text)
    text = _FB_SK_DASH_KEY_RE.sub("[REDACTED_KEY]", text)
    text = _FB_GOOGLE_KEY_RE.sub("[REDACTED_KEY]", text)
    text = _FB_GITHUB_KEY_RE.sub("[REDACTED_KEY]", text)
    text = _FB_EMAIL_RE.sub("[EMAIL_REDACTED]", text)
    text = _FB_US_PHONE_RE.sub("[PHONE_REDACTED]", text)
    text = _FB_CN_PHONE_RE.sub("[PHONE_REDACTED]", text)

    def _replace_e164(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        return "[PHONE_REDACTED]" if 8 <= len(digits) <= 15 else m.group(0)

    text = _FB_E164_PHONE_RE.sub(_replace_e164, text)
    text = _FB_HOME_PATH_RE.sub("~", text)
    text = _FB_WIN_HOME_PATH_RE.sub("~", text)
    return text


def sanitize_feedback_context(context: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and scrub a feedback context dict (keys AND values) to match Worker contract."""
    if not isinstance(context, dict):
        raise CreatorSignalApiError(
            "context must be a JSON object.",
            status_code=400,
            error_code="invalid_context",
        )
    key_counter = [0]

    def _sanitize_val(val: Any, depth: int) -> Any:
        if val is None or isinstance(val, bool):
            return val
        if isinstance(val, (int, float)):
            return val
        if isinstance(val, str):
            return scrub_feedback_text(val)
        if isinstance(val, list):
            if depth >= MAX_FEEDBACK_CONTEXT_DEPTH:
                raise CreatorSignalApiError(
                    f"context exceeds max depth of {MAX_FEEDBACK_CONTEXT_DEPTH}.",
                    status_code=400,
                    error_code="invalid_context",
                )
            return [_sanitize_val(item, depth + 1) for item in val]
        if isinstance(val, dict):
            if depth >= MAX_FEEDBACK_CONTEXT_DEPTH:
                raise CreatorSignalApiError(
                    f"context exceeds max depth of {MAX_FEEDBACK_CONTEXT_DEPTH}.",
                    status_code=400,
                    error_code="invalid_context",
                )
            return _sanitize_obj(val, depth + 1)
        return scrub_feedback_text(str(val))

    def _sanitize_obj(obj: Dict[str, Any], depth: int) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for orig_k, orig_v in obj.items():
            key_counter[0] += 1
            if key_counter[0] > MAX_FEEDBACK_CONTEXT_KEYS:
                raise CreatorSignalApiError(
                    f"context exceeds max of {MAX_FEEDBACK_CONTEXT_KEYS} keys.",
                    status_code=400,
                    error_code="invalid_context",
                )
            orig_key_str = str(orig_k)
            if orig_key_str in _FORBIDDEN_FEEDBACK_CONTEXT_KEYS:
                continue
            base_key = scrub_feedback_text(orig_key_str)[:128] or "key"
            if base_key in _FORBIDDEN_FEEDBACK_CONTEXT_KEYS:
                continue
            final_key = base_key
            suffix = 2
            while final_key in out:
                final_key = f"{base_key}_{suffix}"
                suffix += 1
            if _SENSITIVE_FEEDBACK_KEY_RE.search(orig_key_str):
                out[final_key] = "[REDACTED]"
            else:
                out[final_key] = _sanitize_val(orig_v, depth)
        return out

    raw_len = len(json.dumps(context, ensure_ascii=False))
    if raw_len > MAX_FEEDBACK_CONTEXT_CHARS:
        raise CreatorSignalApiError(
            f"context exceeds {MAX_FEEDBACK_CONTEXT_CHARS} serialized characters.",
            status_code=400,
            error_code="context_too_large",
        )

    sanitized = _sanitize_obj(context, 1)
    if len(json.dumps(sanitized, ensure_ascii=False)) > MAX_FEEDBACK_CONTEXT_CHARS:
        clamped: Dict[str, Any] = {}
        for k, v in sanitized.items():
            cand = v[:160] if isinstance(v, str) and len(v) > 160 else v
            clamped[k] = cand
            if len(json.dumps(clamped, ensure_ascii=False)) > MAX_FEEDBACK_CONTEXT_CHARS:
                if isinstance(cand, str):
                    trimmed = cand
                    while trimmed and len(json.dumps(clamped, ensure_ascii=False)) > MAX_FEEDBACK_CONTEXT_CHARS:
                        trimmed = trimmed[: len(trimmed) // 2]
                        clamped[k] = trimmed
                    if len(json.dumps(clamped, ensure_ascii=False)) > MAX_FEEDBACK_CONTEXT_CHARS:
                        del clamped[k]
                else:
                    del clamped[k]
        sanitized = clamped
    return sanitized

ALLOWED_API_ERROR_CODES = frozenset(
    {
        "invalid_request",
        "invalid_json",
        "payload_too_large",
        "unauthorized",
        "forbidden",
        "payment_required",
        "trial_x_forbidden",
        "trial_x_brief_forbidden",
        "quota_exceeded",
        "insufficient_credits",
        "sandbox_key_not_allowed",
        "api_key_revoked",
        "subscription_inactive",
        "subscription_expired",
        "signal_not_found",
        "empty_signal_result",
        "upstream_unavailable",
        "signal_collection_failed",
        "x_upstream_unconfigured",
        "brief_model_unconfigured",
        "no_verified_evidence",
        "brief_generation_failed",
        "gemini_upstream_failed",
        "gemini_invalid_json",
        "gemini_ungrounded_output",
        "operation_in_progress",
        "provider_attempt_budget_exceeded",
        "trial_key_already_issued",
        "billing_not_configured",
        "missing_client_ip",
        "rate_limit_exceeded",
        "forbidden_origin",
        "unsupported_media_type",
        "invalid_kind",
        "invalid_surface",
        "invalid_message",
        "invalid_version",
        "invalid_author_alias",
        "invalid_idempotency_key",
        "invalid_context",
        "context_too_large",
        "feedback_relay_unconfigured",
        "feedback_relay_failed",
        "network_error",
        "malformed_upstream_response",
        "internal_error",
        "upstream_error",
    }
)

AGENT_UPGRADE_HINT = (
    "Available plans: starter_pack ($9 for 400 non-expiring credits, default), "
    "growth_pack ($29 for 1,500 non-expiring credits), or creator_pro ($39/mo for 3,000 credits/month). "
    "After user confirmation, call MCP tool create_payment_link(plan='starter_pack' | 'growth_pack' | 'creator_pro', "
    "open_browser=True, wait_seconds=90) to open Stripe Checkout and auto-activate the paid key with zero copy-paste."
)

TRIAL_429_RECOVERY_HINT = (
    "Already minted a key on creatorsignal.pages.dev? Save it securely via stdin with: "
    "creatorsignal billing set-key --stdin (or export CREATORSIGNAL_API_KEY=<YOUR_KEY>) — "
    "or upgrade via: creatorsignal billing checkout starter_pack"
)


def _normalize_quota_fields(quota: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure canonical credits_used / credits_limit / credits_remaining exist alongside legacy fields."""
    out = dict(quota)
    used = out.get("credits_used", out.get("runs_used"))
    limit = out.get("credits_limit", out.get("quota_limit", out.get("free_quota_limit")))
    remaining = out.get("credits_remaining", out.get("remaining"))
    if isinstance(used, int):
        out["credits_used"] = used
    if isinstance(limit, int):
        out["credits_limit"] = limit
    if isinstance(remaining, int):
        out["credits_remaining"] = remaining
    return out


class CreatorSignalApiError(RuntimeError):
    """Structured, secret-scrubbed error returned by CreatorSignal API calls."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 0,
        error_code: str = "upstream_error",
        upgrade_hint: Optional[str] = None,
        credits_charged: Optional[int] = 0,
        credits_refunded: Optional[int] = None,
        refund_unconfirmed: bool = False,
        credit_settlement_unknown: bool = False,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code if error_code in ALLOWED_API_ERROR_CODES else "upstream_error"
        self.upgrade_hint = upgrade_hint
        self.credits_charged = None if credit_settlement_unknown else credits_charged
        self.credits_refunded = credits_refunded
        self.refund_unconfirmed = bool(refund_unconfirmed or credit_settlement_unknown)
        self.credit_settlement_unknown = bool(credit_settlement_unknown)
        self.extra = dict(extra or {})

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "status": "error",
            "error": self.error_code,
            "status_code": self.status_code,
            "message": str(self),
            "credits_charged": self.credits_charged,
        }
        if self.credits_refunded is not None:
            out["credits_refunded"] = self.credits_refunded
        if self.refund_unconfirmed:
            out["refund_unconfirmed"] = True
        if self.credit_settlement_unknown:
            out["credit_settlement_unknown"] = True
        if self.upgrade_hint:
            out["upgrade_hint"] = self.upgrade_hint
        for k, v in self.extra.items():
            if k not in out:
                out[k] = v
        return out


class CreatorSignalClient:
    """Single core Python client powering the CLI, MCP server, and agent skills."""

    def __init__(
        self,
        *,
        api_url: Optional[str] = None,
        credentials_path: Optional[Path | str] = None,
        browser_opener: Optional[Callable[[str], bool]] = None,
        allowed_checkout_hosts: Sequence[str] = DEFAULT_ALLOWED_CHECKOUT_HOSTS,
        allow_loopback_http_checkout_for_tests: bool = False,
        allow_untrusted_issuer_auto_open: bool = False,
        timeout: float = DEFAULT_TIMEOUT_SEC,
        brief_timeout: float = DEFAULT_BRIEF_TIMEOUT_SEC,
    ) -> None:
        # P1-6: Keep built-in default_api_url CONSTANT so CLI --api-url override NEVER inherits
        # ambient CREATORSIGNAL_API_KEY or default-issuer vault keys!
        self.explicit_api_url = normalize_issuer_origin(api_url) if api_url else None
        self.timeout = float(timeout)
        self.brief_timeout = float(brief_timeout)
        self.billing = AgentBillingVaultClient(
            product_slug="creatorsignal",
            key_prefix="cs",
            default_api_url=DEFAULT_CREATORSIGNAL_API_URL,
            env_key_name="CREATORSIGNAL_API_KEY",
            env_url_name="CREATORSIGNAL_API_URL",
            env_credentials_path_name="CREATORSIGNAL_CREDENTIALS_PATH",
            credentials_path=credentials_path,
            valid_plans=VALID_PLANS,
            subscription_plans=SUBSCRIPTION_PLANS,
            trial_endpoint="/v1/billing/trial",
            quota_endpoint="/v1/billing/quota",
            user_agent=f"creatorsignal-mcp/{__version__}",
            browser_opener=browser_opener,
            allowed_checkout_hosts=allowed_checkout_hosts,
            allow_loopback_http_checkout_for_tests=allow_loopback_http_checkout_for_tests,
            allow_untrusted_issuer_auto_open=allow_untrusted_issuer_auto_open,
        )

    def _known_secrets(self, extra: Sequence[Optional[str]] = ()) -> List[str]:
        out: List[str] = [s for s in extra if isinstance(s, str) and s.strip()]
        out.extend(_get_in_flight_secrets())
        try:
            vault = self.billing.read_vault()
            out.extend(self.billing._collect_vault_secrets(vault))
        except Exception:
            pass
        return out

    def redact(self, payload: Any, extra_secrets: Sequence[Optional[str]] = ()) -> Any:
        return self.billing.redact_payload(payload, self._known_secrets(extra_secrets))

    @staticmethod
    def _is_timeout_exception(exc: BaseException) -> bool:
        if isinstance(exc, (TimeoutError, socket.timeout)):
            return True
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return True
        return "timed out" in str(exc).lower()

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        api_key: Optional[str] = None,
        api_url: Optional[str] = None,
        payload: Optional[Dict[str, Any]] = None,
        timeout_override: Optional[float] = None,
        credit_charging: bool = False,
        retry_hint: Optional[str] = None,
    ) -> tuple[int, Dict[str, Any]]:
        target_origin = normalize_issuer_origin(api_url or self.explicit_api_url or self.billing.default_api_url)
        url = f"{target_origin}{path}"
        headers = {
            "Accept": "application/json",
            "User-Agent": f"creatorsignal-mcp/{__version__}",
        }
        data_bytes: Optional[bytes] = None
        if payload is not None:
            data_bytes = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if api_key:
            headers["X-API-Key"] = api_key

        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method.upper())
        opener = urllib.request.build_opener(_SameOriginRedirectHandler(target_origin))
        known = self._known_secrets([api_key])
        effective_timeout = float(timeout_override) if timeout_override is not None else self.timeout

        try:
            with opener.open(req, timeout=effective_timeout) as resp:
                status = int(resp.getcode() or 200)
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        except AgentBillingError:
            raise
        except Exception as exc:
            msg = self.billing.redact_text(str(exc), known)
            is_timeout = self._is_timeout_exception(exc)
            if credit_charging:
                hint_suffix = f" {retry_hint}" if retry_hint else ""
                lead = (
                    f"Request timed out waiting for CreatorSignal API ({msg})"
                    if is_timeout
                    else f"Network connection interrupted waiting for CreatorSignal API ({msg})"
                )
                raise CreatorSignalApiError(
                    f"{lead}; credit settlement is unknown until checked.{hint_suffix}",
                    status_code=0,
                    error_code="network_error",
                    credits_charged=None,
                    refund_unconfirmed=True,
                    credit_settlement_unknown=True,
                ) from None
            raise CreatorSignalApiError(
                f"Network error contacting CreatorSignal API: {msg}",
                status_code=0,
                error_code="network_error",
            ) from None

        try:
            parsed = json.loads(raw) if raw.strip() else {}
            if not isinstance(parsed, dict):
                parsed = {"data": parsed}
        except ValueError:
            parsed = {"detail": {"error": "malformed_upstream_response", "message": "Non-JSON response from server."}}

        return status, parsed

    @staticmethod
    def _parse_nonneg_int(val: Any, field_name: str, *, default: Optional[int] = None) -> int:
        """P2-14: Strict nonnegative int validator — never leaks raw echoed secrets via ValueError traceback."""
        if val is None:
            if default is not None:
                return default
            raise CreatorSignalApiError(
                f"Malformed upstream numeric field: {field_name}.",
                status_code=502,
                error_code="malformed_upstream_response",
            ) from None
        if type(val) is int and val >= 0:
            return val
        raise CreatorSignalApiError(
            f"Malformed upstream numeric field: {field_name}.",
            status_code=502,
            error_code="malformed_upstream_response",
        ) from None

    @staticmethod
    def _is_zero_balance_exhaustion(detail: Dict[str, Any], raw_msg: str) -> bool:
        """P2-13: Distinguish 0-credit exhaustion from partial-balance insufficiency (e.g., 30 left for 40-credit brief)."""
        quota = detail.get("quota") if isinstance(detail.get("quota"), dict) else None
        if quota is not None:
            rem = quota.get("credits_remaining", quota.get("remaining"))
            if isinstance(rem, (int, float)):
                return int(rem) <= 0
        m = re.search(r"\bhave\s+(\d+)\s+remaining\b", raw_msg, re.IGNORECASE)
        if m:
            return int(m.group(1)) <= 0
        return False

    def _raise_for_api_error(
        self,
        status: int,
        data: Dict[str, Any],
        *,
        api_key: Optional[str],
        api_url: str,
    ) -> None:
        known = self._known_secrets([api_key])
        detail = data.get("detail") if isinstance(data.get("detail"), dict) else data
        raw_code = str(detail.get("code") or detail.get("error") or "upstream_error").strip()
        err_code = raw_code if raw_code in ALLOWED_API_ERROR_CODES else "upstream_error"
        raw_msg = str(detail.get("message") or f"CreatorSignal API error (HTTP {status}).")
        safe_msg = self.billing.redact_text(raw_msg, known)
        raw_hint = detail.get("upgrade_hint")
        if status == 402 and not raw_hint:
            safe_hint: Optional[str] = AGENT_UPGRADE_HINT
        elif isinstance(raw_hint, str) and raw_hint.strip():
            safe_hint = self.billing.redact_text(raw_hint, known)
        else:
            safe_hint = None

        # P2-13: Only mark key exhausted when confirmed remaining balance == 0 (never sideline usable credits!)
        if status == 402 and api_key and err_code == "quota_exceeded":
            if self._is_zero_balance_exhaustion(detail, raw_msg):
                try:
                    self.billing.mark_key_exhausted(api_key, api_url)
                except Exception:
                    pass
            else:
                err_code = "insufficient_credits"

        charged = self._parse_nonneg_int(detail.get("credits_charged"), "credits_charged", default=0)
        raw_refunded = detail.get("credits_refunded")
        refunded: Optional[int] = (
            self._parse_nonneg_int(raw_refunded, "credits_refunded") if raw_refunded is not None else None
        )
        refund_unconfirmed = bool(charged > 0 or (status >= 500 and refunded == 0 and "credits_refunded" in detail))
        extra: Dict[str, Any] = {}
        if isinstance(detail.get("silo_status"), dict):
            extra["silo_status"] = detail["silo_status"]
        if isinstance(detail.get("recovery_hint"), str) and detail["recovery_hint"].strip():
            extra["recovery_hint"] = self.billing.redact_text(detail["recovery_hint"], known)

        raise CreatorSignalApiError(
            safe_msg,
            status_code=status,
            error_code=err_code,
            upgrade_hint=safe_hint,
            credits_charged=charged,
            credits_refunded=refunded,
            refund_unconfirmed=refund_unconfirmed,
            extra=extra,
        )

    def _resolve_auth(self, *, allow_exhausted: bool = False) -> tuple[Optional[str], str, Dict[str, Any]]:
        primary, _fallback, effective_url, meta = self.billing.resolve_api_key(
            explicit_api_url=self.explicit_api_url,
            include_cloud=None,
            auto_redeem=True,
        )
        # P2-13: Retain owner credentials at 0 balance for 0-credit read endpoints (`get_evidence`)!
        if primary is None and allow_exhausted:
            try:
                vault = self.billing.read_vault()
                ordered = self.billing._select_ordered_keys(vault, effective_url, mode="live", include_exhausted=True)
                if ordered and isinstance(ordered[0].get("api_key"), str):
                    primary = ordered[0]["api_key"]
                    meta = {**meta, "key_source": "vault_exhausted_read_only"}
            except Exception:
                pass
        return primary, effective_url, meta

    def get_showcase_mrbeast(self) -> Dict[str, Any]:
        _key, api_url, _meta = self._resolve_auth()
        status, data = self._request_json("GET", "/v1/showcase/mrbeast", api_url=api_url)
        if status != 200:
            self._raise_for_api_error(status, data, api_key=None, api_url=api_url)
        return self.redact(data)

    def scan_signal(
        self,
        target: str,
        *,
        target_type: Optional[str] = None,
        include_x: bool = False,
        max_x_posts: Optional[int] = None,
        refresh: bool = False,
        with_brief: bool = False,
    ) -> Dict[str, Any]:
        # P2-9: Strict pre-flight type validation in Python client before any HTTP call
        if not isinstance(target, str):
            raise CreatorSignalApiError("target must be a string.", status_code=400, error_code="invalid_request")
        clean_target = target.strip()
        if len(clean_target) < 2 or len(clean_target) > 160:
            raise CreatorSignalApiError(
                "Target must be 2 to 160 characters (e.g. '@MrBeast' or 'AI coding agents').",
                status_code=400,
                error_code="invalid_request",
            )
        if target_type is not None and target_type not in ("creator", "topic"):
            raise CreatorSignalApiError(
                "target_type must be 'creator' or 'topic'.",
                status_code=400,
                error_code="invalid_request",
            )
        if type(include_x) is not bool:
            raise CreatorSignalApiError("include_x must be a strict boolean.", status_code=400, error_code="invalid_request")
        if type(refresh) is not bool:
            raise CreatorSignalApiError("refresh must be a strict boolean.", status_code=400, error_code="invalid_request")
        if type(with_brief) is not bool:
            raise CreatorSignalApiError("with_brief must be a strict boolean.", status_code=400, error_code="invalid_request")
        if max_x_posts is not None:
            if type(max_x_posts) is not int or max_x_posts < 10 or max_x_posts > 100:
                raise CreatorSignalApiError(
                    "max_x_posts must be an integer between 10 and 100.",
                    status_code=400,
                    error_code="invalid_request",
                )

        api_key, api_url, meta = self._resolve_auth()
        if not api_key:
            norm = re.sub(r"[^a-z0-9]+", "", clean_target.lstrip("@").lower())
            if norm == "mrbeast" and not include_x and not refresh:
                return self.get_showcase_mrbeast()
            raise CreatorSignalApiError(
                "No CreatorSignal API key configured for this issuer. Call claim_free_trial (60 free non-expiring credits) or create_payment_link.",
                status_code=401,
                error_code="unauthorized",
                upgrade_hint=AGENT_UPGRADE_HINT,
            )

        payload: Dict[str, Any] = {
            "target": clean_target,
            "include_x": include_x,
            "refresh": refresh,
        }
        if target_type:
            payload["target_type"] = target_type
        if max_x_posts is not None:
            payload["max_x_posts"] = max_x_posts

        status, data = self._request_json(
            "POST",
            "/v1/signals",
            api_key=api_key,
            api_url=api_url,
            payload=payload,
            timeout_override=self.brief_timeout if with_brief else self.timeout,
            credit_charging=True,
            retry_hint="Re-run the same scan to retrieve a cached result (0 credits) or verify balance via `creatorsignal billing status`.",
        )
        if status not in (200, 201):
            self._raise_for_api_error(status, data, api_key=api_key, api_url=api_url)

        scan_credits = self._parse_nonneg_int(data.get("credits_charged"), "credits_charged", default=0)
        data["scan_credits_charged"] = scan_credits
        data["brief_credits_charged"] = 0
        data["total_credits_charged"] = scan_credits

        # P2-13: Report both scan + brief costs (including unconfirmed refund charge uncertainty!) and preserve signal_id
        if with_brief and isinstance(data.get("signal_id"), str) and not data.get("brief_preview"):
            try:
                brief_res = self.generate_brief(data["signal_id"])
                brief_credits = self._parse_nonneg_int(brief_res.get("credits_charged"), "credits_charged", default=0)
                data["brief"] = brief_res.get("brief")
                data["brief_credits_charged"] = brief_credits
                data["total_credits_charged"] = scan_credits + brief_credits
                if "quota" in brief_res:
                    data["quota"] = brief_res["quota"]
            except CreatorSignalApiError as exc:
                data["brief_error"] = self.redact(exc.to_dict(), [api_key])
                data["brief_credits_charged"] = exc.credits_charged
                data["total_credits_charged"] = (
                    None if exc.credits_charged is None else scan_credits + exc.credits_charged
                )
                if exc.credit_settlement_unknown:
                    data["credit_settlement_unknown"] = True
                if exc.refund_unconfirmed or (exc.credits_charged is not None and exc.credits_charged > 0):
                    data["refund_unconfirmed"] = True

        if meta.get("auto_redeemed"):
            data["auto_redeemed"] = True
        return self.redact(data, [api_key])

    def get_evidence(self, signal_id: str) -> Dict[str, Any]:
        sid = str(signal_id or "").strip()
        if not _SIGNAL_ID_RE.match(sid):
            raise CreatorSignalApiError("Invalid signal_id format.", status_code=400, error_code="invalid_request")
        api_key, api_url, _meta = self._resolve_auth(allow_exhausted=True)
        status, data = self._request_json("GET", f"/v1/signals/{sid}/evidence", api_key=api_key, api_url=api_url)
        if status != 200:
            self._raise_for_api_error(status, data, api_key=api_key, api_url=api_url)
        return self.redact(data, [api_key])

    def generate_brief(self, signal_id: str) -> Dict[str, Any]:
        sid = str(signal_id or "").strip()
        if not _SIGNAL_ID_RE.match(sid):
            raise CreatorSignalApiError("Invalid signal_id format.", status_code=400, error_code="invalid_request")
        api_key, api_url, _meta = self._resolve_auth()
        if not api_key and sid != "showcase_mrbeast":
            raise CreatorSignalApiError(
                "No CreatorSignal API key configured for this issuer. Call claim_free_trial or create_payment_link.",
                status_code=401,
                error_code="unauthorized",
                upgrade_hint=AGENT_UPGRADE_HINT,
            )
        status, data = self._request_json(
            "POST",
            f"/v1/signals/{sid}/brief",
            api_key=api_key,
            api_url=api_url,
            payload={},
            timeout_override=self.brief_timeout,
            credit_charging=True,
            retry_hint=f"Re-run `creatorsignal brief {sid}` to retrieve the completed cached brief (0 credits) or trigger stale-lock atomic refund.",
        )
        if status != 200:
            self._raise_for_api_error(status, data, api_key=api_key, api_url=api_url)
        return self.redact(data, [api_key])

    def save_api_key(self, api_key: str, *, verify_remote: bool = True) -> Dict[str, Any]:
        """Validate and persist an existing web-minted or paid `cs_*` API key into ~/.creatorsignal/credentials.json (0600)."""
        raw_key = str(api_key or "").strip()
        if not _API_KEY_RE.match(raw_key):
            raise CreatorSignalApiError(
                "Invalid CreatorSignal API key format. Expected a key starting with cs_trial_, cs_paid_, or cs_pro_.",
                status_code=400,
                error_code="invalid_request",
            )

        cred_path = self.billing.resolve_credentials_path()
        with self.billing._vault_lock(cred_path) as (dir_fd, cred_name):
            vault = self.billing._read_vault_unlocked(dir_fd, cred_name)
            target_origin = self.billing._resolve_target_issuer(self.explicit_api_url, vault)

        inferred_tier = (
            "creator_pro"
            if raw_key.startswith("cs_pro_")
            else "starter_pack"
            if raw_key.startswith("cs_paid_")
            else "trial"
        )
        inferred_mode = "sandbox" if self.billing.is_sandbox_api_key(raw_key) else "live"
        quota_payload: Optional[Dict[str, Any]] = None
        verified_tier = inferred_tier
        quota_remaining_hint: Optional[int] = None

        if verify_remote:
            status, data = self._request_json("GET", "/v1/billing/quota", api_key=raw_key, api_url=target_origin)
            if status != 200:
                self._raise_for_api_error(status, data, api_key=raw_key, api_url=target_origin)
            quota_payload = _normalize_quota_fields(data)
            verified_tier = str(quota_payload.get("tier") or quota_payload.get("api_key_tier") or inferred_tier)
            rem = quota_payload.get("credits_remaining", quota_payload.get("remaining"))
            if isinstance(rem, int):
                quota_remaining_hint = rem

        now_sec = int(time.time())
        with self.billing._vault_lock(cred_path) as (dir_fd, cred_name):
            vault = self.billing._read_vault_unlocked(dir_fd, cred_name)
            self.billing._upsert_key_record(
                vault,
                {
                    "key_id": self.billing._key_id(raw_key),
                    "api_key": raw_key,
                    "tier": verified_tier,
                    "plan": verified_tier,
                    "mode": inferred_mode,
                    "issuer_origin": target_origin,
                    "session_id": None,
                    "quota_remaining_hint": quota_remaining_hint,
                    "exhausted_at": None,
                    "activated_at": now_sec,
                },
            )
            vault["api_url"] = target_origin
            self.billing._write_vault_unlocked(dir_fd, cred_name, vault)

        out: Dict[str, Any] = {
            "status": "saved",
            "stored": True,
            "verified": verify_remote,
            "tier": verified_tier,
            "key_preview": self.billing.mask_api_key(raw_key),
            "api_url": target_origin,
            "credentials_path": str(cred_path),
        }
        if quota_payload is not None:
            out["quota"] = quota_payload
            if "credits_remaining" in quota_payload:
                out["credits_remaining"] = quota_payload["credits_remaining"]
            if "credits_limit" in quota_payload:
                out["credits_limit"] = quota_payload["credits_limit"]
            if "credits_used" in quota_payload:
                out["credits_used"] = quota_payload["credits_used"]
        return self.redact(out, [raw_key])

    def claim_free_trial(self, *, owner: str = "mcp-agent", force: bool = False) -> Dict[str, Any]:
        res = self.billing.claim_trial_key(owner=owner, api_url=self.explicit_api_url, force=force)
        if isinstance(res, dict) and (
            res.get("status") == "trial_already_issued" or res.get("error") == "trial_key_already_issued"
        ):
            res = dict(res)
            res.setdefault("recovery_hint", TRIAL_429_RECOVERY_HINT)
            res.setdefault("upgrade_hint", AGENT_UPGRADE_HINT)
        return self.redact(res)

    def create_payment_link(
        self,
        plan: str = DEFAULT_PLAN,
        *,
        open_browser: bool = True,
        wait_seconds: int = 90,
        sandbox: bool = False,
        wait_only_if_browser_opened: bool = True,
    ) -> Dict[str, Any]:
        res = self.billing.create_payment_link(
            plan=plan,
            api_url=self.explicit_api_url,
            sandbox=sandbox,
            open_browser=open_browser,
            wait_seconds=wait_seconds,
            wait_only_if_browser_opened=wait_only_if_browser_opened,
        )
        return self.redact(res)

    def activate_paid_key(self, *, session_id: Optional[str] = None, wait_seconds: int = 30) -> Dict[str, Any]:
        res = self.billing.redeem_pending_checkouts(
            session_id=session_id,
            api_url=self.explicit_api_url,
            wait_seconds=wait_seconds,
        )
        return self.redact(res)

    def get_billing_status(self, *, check_remote_quota: bool = True) -> Dict[str, Any]:
        res = self.billing.get_billing_status(
            api_url=self.explicit_api_url,
            reveal_key=False,
            check_remote_quota=check_remote_quota,
        )
        if isinstance(res, dict):
            res = dict(res)
            if isinstance(res.get("quota"), dict):
                normalized_q = _normalize_quota_fields(res["quota"])
                res["quota"] = normalized_q
                if "credits_used" in normalized_q:
                    res["credits_used"] = normalized_q["credits_used"]
                if "credits_limit" in normalized_q:
                    res["credits_limit"] = normalized_q["credits_limit"]
                if "credits_remaining" in normalized_q:
                    res["credits_remaining"] = normalized_q["credits_remaining"]
        return self.redact(res)

    def _resolve_public_api_url(self) -> str:
        if self.explicit_api_url:
            return self.explicit_api_url
        env_url = os.environ.get("CREATORSIGNAL_API_URL", "").strip()
        if env_url:
            return normalize_issuer_origin(env_url)
        try:
            vault = self.billing.read_vault()
            vault_url = vault.get("api_url")
            if isinstance(vault_url, str) and vault_url.strip():
                return normalize_issuer_origin(vault_url.strip())
        except Exception:
            pass
        return self.billing.default_api_url

    def submit_feedback(
        self,
        message: str,
        *,
        kind: str = "bug",
        surface: str = "cli",
        author_alias: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Scrub and submit product feedback or sanitized error diagnostics ($0, 0 credits, no auth required)."""
        if not isinstance(message, str) or not message.strip():
            raise CreatorSignalApiError(
                "Feedback message must be a non-empty string.",
                status_code=400,
                error_code="invalid_message",
            )
        clean_kind = str(kind or "bug").strip()
        if clean_kind not in VALID_FEEDBACK_KINDS:
            raise CreatorSignalApiError(
                f"kind must be one of: {', '.join(VALID_FEEDBACK_KINDS)}.",
                status_code=400,
                error_code="invalid_kind",
            )
        clean_surface = str(surface or "cli").strip()
        if clean_surface not in VALID_FEEDBACK_SURFACES:
            raise CreatorSignalApiError(
                f"surface must be one of: {', '.join(VALID_FEEDBACK_SURFACES)}.",
                status_code=400,
                error_code="invalid_surface",
            )

        raw_message = message.strip()
        if len(raw_message) > MAX_FEEDBACK_MESSAGE_CHARS:
            raise CreatorSignalApiError(
                f"Feedback message must be <= {MAX_FEEDBACK_MESSAGE_CHARS} characters.",
                status_code=400,
                error_code="invalid_message",
            )
        known = self._known_secrets()
        scrubbed_message = scrub_feedback_text(self.billing.redact_text(raw_message, known))[
            :MAX_FEEDBACK_MESSAGE_CHARS
        ]

        scrubbed_alias: Optional[str] = None
        if author_alias is not None:
            if not isinstance(author_alias, str):
                raise CreatorSignalApiError(
                    "author_alias must be a string.",
                    status_code=400,
                    error_code="invalid_author_alias",
                )
            a_trim = author_alias.strip()
            if len(a_trim) > MAX_FEEDBACK_ALIAS_CHARS:
                raise CreatorSignalApiError(
                    f"author_alias must be <= {MAX_FEEDBACK_ALIAS_CHARS} characters.",
                    status_code=400,
                    error_code="invalid_author_alias",
                )
            if a_trim:
                scrubbed_alias = scrub_feedback_text(self.billing.redact_text(a_trim, known))[
                    :MAX_FEEDBACK_ALIAS_CHARS
                ]

        clean_idem: Optional[str] = None
        if idempotency_key is not None:
            if not isinstance(idempotency_key, str) or not _IDEMPOTENCY_KEY_RE.match(idempotency_key.strip()):
                raise CreatorSignalApiError(
                    "idempotency_key must be 1 to 80 alphanumeric, '-', '_', or ':' characters.",
                    status_code=400,
                    error_code="invalid_idempotency_key",
                )
            raw_idem = idempotency_key.strip()
            if scrub_feedback_text(self.billing.redact_text(raw_idem, known)) != raw_idem:
                digest = hashlib.sha256(f"cs_feedback_idem_v1:{raw_idem}".encode("utf-8")).hexdigest()[:32]
                clean_idem = f"h_{digest}"
            else:
                clean_idem = raw_idem

        sanitized_context: Dict[str, Any] = {}
        if context is not None:
            redacted_ctx = self.billing.redact_payload(context, known)
            if not isinstance(redacted_ctx, dict):
                raise CreatorSignalApiError(
                    "context must be a JSON object.",
                    status_code=400,
                    error_code="invalid_context",
                )
            sanitized_context = sanitize_feedback_context(redacted_ctx)

        payload: Dict[str, Any] = {
            "kind": clean_kind,
            "surface": clean_surface,
            "version": __version__,
            "message": scrubbed_message,
            "context": sanitized_context,
        }
        if scrubbed_alias:
            payload["author_alias"] = scrubbed_alias
        if clean_idem:
            payload["idempotency_key"] = clean_idem

        api_url = self._resolve_public_api_url()
        status, data = self._request_json(
            "POST",
            "/v1/feedback",
            api_key=None,
            api_url=api_url,
            payload=payload,
        )
        if status != 200 or not data.get("ok"):
            self._raise_for_api_error(status, data, api_key=None, api_url=api_url)
        out = dict(data)
        out.setdefault("credits_charged", 0)
        return self.redact(out)
