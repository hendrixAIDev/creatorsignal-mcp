"""Core Python client for the CreatorSignal B2A Cloud API & Zero-Copy-Paste Billing Vault."""

from __future__ import annotations

import json
import re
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
        "network_error",
        "malformed_upstream_response",
        "internal_error",
        "upstream_error",
    }
)

AGENT_UPGRADE_HINT = (
    "Ask the user to choose starter_pack ($9 for 400 non-expiring credits, default), "
    "growth_pack ($29 for 1,500 non-expiring credits), or creator_pro ($39/mo for 3,000 credits/month), "
    "then call MCP tool create_payment_link(plan='starter_pack' | 'growth_pack' | 'creator_pro', "
    "open_browser=True, wait_seconds=90) to open Stripe Checkout directly and auto-activate the key with zero copy-paste."
)


class CreatorSignalApiError(RuntimeError):
    """Structured, secret-scrubbed error returned by CreatorSignal API calls."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 0,
        error_code: str = "upstream_error",
        upgrade_hint: Optional[str] = None,
        credits_charged: int = 0,
        credits_refunded: Optional[int] = None,
        refund_unconfirmed: bool = False,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code if error_code in ALLOWED_API_ERROR_CODES else "upstream_error"
        self.upgrade_hint = upgrade_hint
        self.credits_charged = credits_charged
        self.credits_refunded = credits_refunded
        self.refund_unconfirmed = bool(refund_unconfirmed)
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
        timeout: float = 30.0,
    ) -> None:
        # P1-6: Keep built-in default_api_url CONSTANT so CLI --api-url override NEVER inherits
        # ambient CREATORSIGNAL_API_KEY or default-issuer vault keys!
        self.explicit_api_url = normalize_issuer_origin(api_url) if api_url else None
        self.timeout = float(timeout)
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

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        api_key: Optional[str] = None,
        api_url: Optional[str] = None,
        payload: Optional[Dict[str, Any]] = None,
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

        try:
            with opener.open(req, timeout=self.timeout) as resp:
                status = int(resp.getcode() or 200)
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        except AgentBillingError:
            raise
        except Exception as exc:
            msg = self.billing.redact_text(str(exc), known)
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

        raise CreatorSignalApiError(
            safe_msg,
            status_code=status,
            error_code=err_code,
            upgrade_hint=safe_hint,
            credits_charged=charged,
            credits_refunded=refunded,
            refund_unconfirmed=refund_unconfirmed,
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

        status, data = self._request_json("POST", "/v1/signals", api_key=api_key, api_url=api_url, payload=payload)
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
                data["total_credits_charged"] = scan_credits + exc.credits_charged
                if exc.refund_unconfirmed or exc.credits_charged > 0:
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
        status, data = self._request_json("POST", f"/v1/signals/{sid}/brief", api_key=api_key, api_url=api_url, payload={})
        if status != 200:
            self._raise_for_api_error(status, data, api_key=api_key, api_url=api_url)
        return self.redact(data, [api_key])

    def claim_free_trial(self, *, owner: str = "mcp-agent", force: bool = False) -> Dict[str, Any]:
        res = self.billing.claim_trial_key(owner=owner, api_url=self.explicit_api_url, force=force)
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
        return self.redact(res)
