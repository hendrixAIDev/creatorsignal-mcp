"""Reusable Zero-Copy-Paste Agentic Stripe Checkout & Local Credential Vault Client (Python 3.11+, stdlib only).

Drop into any Python MCP server or CLI tool backed by `cloudflare-stripe-billing` (`resources/billing.ts`).
Round 2 hardened invariants:
  - Multi-key, mode-separated (`live` vs `sandbox`), issuer-origin-bound vault (`version: 2`,
    transparent `v1` upgrade) stored at `~/.<product_slug>/credentials.json` (`0600` in a `0700` dir).
  - Ancestor validation (rejects user-owned symlinks and non-sticky writable directories while
    permitting root-owned OS aliases like macOS `/var -> /private/var`, `/tmp -> /private/tmp`).
  - Stable `dir_fd`-relative opens (`O_NOFOLLOW`), exclusive `fcntl.flock(LOCK_EX)` on
    `credentials.lock`, atomic temp file + `os.fsync(tmp_fd)` + `os.replace(..., dir_fd)`
    + `os.fsync(dir_fd)` durability, and automatic temp cleanup on failure.
  - Strict HTTPS issuer origin enforcement (loopback `http://localhost` / `127.0.0.1` / `[::1]`
    only for local testing) and cross-origin redirect rejection on all credential-bearing calls.
  - Pre-network durable checkout intent (`pending_intents`) with `Idempotency-Key` retry safety,
    non-evicting pending checkout cap (`MAX_PENDING_CHECKOUTS = 5`), strict terminal error code
    pruning only, `Retry-After` backoff on `429`, and zero raw/reflected secret leakage.
"""

from __future__ import annotations

import contextlib
import email.utils
import errno
import fcntl
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

MAX_PENDING_CHECKOUTS = 5
MAX_WAIT_SECONDS = 120
DEFAULT_POLL_INTERVAL_SECONDS = 2.0
DEFAULT_HTTP_TIMEOUT = 15.0
MAX_PENDING_AGE_SECONDS = 86400
PENDING_INTENT_TTL_SECONDS = 300
RENEWABLE_RECHECK_FALLBACK_SECONDS = 60
DEFAULT_ALLOWED_CHECKOUT_HOSTS: Tuple[str, ...] = ("checkout.stripe.com", "pay.stripe.com")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_CHECKOUT_SESSION_ID_RE = re.compile(r"^cs_(?:live|test)_[A-Za-z0-9_]{8,200}$")
_SAFE_SLUG_FIELD_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_SAFE_CURRENCY_RE = re.compile(r"^[a-zA-Z]{3}$")
_MAX_IN_FLIGHT_SECRETS = 64
_in_flight_local = threading.local()
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_TRUSTED_ROOT_SYMLINKS = frozenset({"/var", "/tmp", "/etc"})

# B1 residual: ONLY permanently irreversible states are terminal!
# `async_payment_failed` is reversible until Stripe marks the Checkout Session `expired`.
TERMINAL_REDEEM_ERROR_CODES = frozenset(
    {
        "checkout_session_expired",
        "redemption_window_expired",
        "subscription_terminal_canceled",
    }
)

KNOWN_UPSTREAM_ERROR_CODES = frozenset(
    {
        "invalid_plan",
        "invalid_nonce",
        "invalid_origin",
        "invalid_idempotency_key",
        "idempotency_parameter_mismatch",
        "invalid_json",
        "invalid_session_id",
        "invalid_request",
        "sandbox_flag_required",
        "sandbox_not_available_in_live_mode",
        "mode_mismatch",
        "billing_not_configured",
        "billing_storage_error",
        "rate_limit_exceeded",
        "trial_key_already_issued",
        "invalid_redemption_credentials",
        "checkout_session_expired",
        "redemption_window_expired",
        "subscription_terminal_canceled",
        "subscription_temporarily_inactive",
        "entitlement_temporarily_inactive",
        "async_payment_failed",
        "api_key_revoked",
        "stripe_reconciliation_unavailable",
        "stripe_checkout_failed",
        "provisioning_failed",
        "key_derivation_unavailable",
        "quota_exceeded",
        "unauthorized",
        "forbidden",
        "forbidden_browser_origin",
        "network_error",
        "cross_origin_redirect",
        "too_many_pending_checkouts",
        "invalid_checkout_url",
        "malformed_upstream_response",
        "upstream_request_failed",
    }
)

SAFE_ERROR_MESSAGES: Dict[str, str] = {
    "invalid_plan": "Invalid billing plan.",
    "invalid_nonce": "Invalid checkout verification nonce.",
    "invalid_origin": "Checkout redirect origin is not allowed.",
    "invalid_idempotency_key": "Invalid checkout idempotency key.",
    "idempotency_parameter_mismatch": "Idempotency-Key was already used with different checkout parameters.",
    "sandbox_flag_required": "Billing server is in sandbox mode; pass sandbox=True for test checkout.",
    "sandbox_not_available_in_live_mode": "Sandbox checkout is not available on a live-configured server.",
    "mode_mismatch": "Billing server returned a checkout mode that does not match the requested mode.",
    "billing_not_configured": "Stripe billing is not configured on this server.",
    "billing_storage_error": "Temporary billing storage error; retry shortly.",
    "rate_limit_exceeded": "Too many billing requests from this IP; retry after the backoff interval.",
    "trial_key_already_issued": "A free trial key has already been issued for this IP.",
    "invalid_redemption_credentials": "Invalid session or redemption credentials.",
    "checkout_session_expired": "This Stripe Checkout session has expired.",
    "redemption_window_expired": "The redemption window for this checkout session has expired.",
    "subscription_terminal_canceled": "The subscription for this checkout session has been permanently canceled.",
    "subscription_temporarily_inactive": "The subscription for this checkout session is temporarily inactive; retry once billing completes.",
    "entitlement_temporarily_inactive": "The API key entitlement for this checkout session is temporarily inactive; retry shortly.",
    "async_payment_failed": "The asynchronous payment for this checkout session failed.",
    "api_key_revoked": "This API key has been deactivated due to cancellation or failed payment.",
    "stripe_reconciliation_unavailable": "Unable to verify payment status with Stripe right now; retry shortly.",
    "stripe_checkout_failed": "Unable to start Stripe Checkout session right now; retry shortly.",
    "provisioning_failed": "Unable to provision API key for this checkout session right now.",
    "key_derivation_unavailable": "Unable to re-derive API key for this checkout session.",
    "quota_exceeded": "API quota exceeded. Purchase additional credits or upgrade your plan.",
    "unauthorized": "Missing or invalid API key.",
    "network_error": "Network error contacting billing API.",
    "cross_origin_redirect": "Refused cross-origin redirect on credential-bearing request.",
    "too_many_pending_checkouts": (
        "Too many unpaid checkout links already pending (5); complete payment on an existing link or wait for it to expire."
    ),
    "forbidden_browser_origin": "Request rejected by billing origin guard.",
    "invalid_session_id": "Invalid Stripe Checkout session_id.",
    "invalid_checkout_url": "Billing server returned an untrusted or invalid Stripe Checkout URL.",
    "malformed_upstream_response": "Upstream billing service returned a malformed response.",
    "upstream_request_failed": "Billing request failed.",
}


def normalize_issuer_origin(url: str) -> str:
    """Validate and normalize an API issuer origin (`scheme://host[:port]`)."""
    raw = str(url or "").strip()
    if not raw:
        raise ValueError("API URL must be a non-empty https:// URL.")
    parsed = urllib.parse.urlsplit(raw)
    scheme = (parsed.scheme or "").lower()
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("API URL must not contain credentials or userinfo.")
    if parsed.query or parsed.fragment:
        raise ValueError("API URL must not contain query parameters or fragments.")
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ValueError("API URL must include a valid hostname.")
    if scheme == "https":
        pass
    elif scheme == "http":
        if hostname not in _LOOPBACK_HOSTS:
            raise ValueError("Non-loopback API URLs must use https:// (http:// is allowed only for loopback).")
    else:
        raise ValueError("API URL must use https:// (or loopback http:// for local testing).")

    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("API URL contains an invalid port.") from exc

    host_fmt = f"[{hostname}]" if ":" in hostname else hostname
    default_port = 443 if scheme == "https" else 80
    port_fmt = f":{port}" if (port is not None and port != default_port) else ""
    return f"{scheme}://{host_fmt}{port_fmt}"


def _record_in_flight_secret(secret: Optional[str]) -> None:
    if not isinstance(secret, str):
        return
    clean = secret.strip()
    if len(clean) < 8:
        return
    buf: List[str] = getattr(_in_flight_local, "secrets", None)
    if buf is None:
        buf = []
        _in_flight_local.secrets = buf
    if clean in buf:
        buf.remove(clean)
    buf.append(clean)
    if len(buf) > _MAX_IN_FLIGHT_SECRETS:
        del buf[: len(buf) - _MAX_IN_FLIGHT_SECRETS]


def _get_in_flight_secrets() -> List[str]:
    buf: Optional[List[str]] = getattr(_in_flight_local, "secrets", None)
    return list(buf) if buf else []


def _validate_wait_seconds(wait_seconds: Any) -> int:
    """Validate `wait_seconds` strictly as an int (rejecting bool/str/float) and clamp to `0..MAX_WAIT_SECONDS`."""
    if isinstance(wait_seconds, bool) or not isinstance(wait_seconds, int):
        raise ValueError(f"Invalid wait_seconds; expected an integer between 0 and {MAX_WAIT_SECONDS}.")
    return max(0, min(wait_seconds, MAX_WAIT_SECONDS))


def validate_checkout_session_id(session_id: Any, *, expected_mode: Optional[str] = None) -> Optional[str]:
    if not isinstance(session_id, str):
        return None
    clean = session_id.strip()
    if not clean or not _CHECKOUT_SESSION_ID_RE.fullmatch(clean):
        return None
    if expected_mode == "live" and not clean.startswith("cs_live_"):
        return None
    if expected_mode == "sandbox" and not clean.startswith("cs_test_"):
        return None
    return clean


def _compute_trusted_auto_open_origins(default_api_url: str, env_url_name: str) -> frozenset[str]:
    origins = {normalize_issuer_origin(default_api_url)}
    env_url = (os.environ.get(env_url_name) or "").strip()
    if env_url:
        try:
            origins.add(normalize_issuer_origin(env_url))
        except ValueError:
            pass
    return frozenset(origins)


def validate_checkout_url(
    checkout_url: Any,
    *,
    expected_session_id: Optional[str] = None,
    allowed_checkout_hosts: Sequence[str] = DEFAULT_ALLOWED_CHECKOUT_HOSTS,
    allow_loopback_http_checkout_for_tests: bool = False,
) -> Tuple[bool, str]:
    """Strictly validate a Stripe Checkout URL (and optional exact `session_id` path binding) before returning or opening."""
    if not isinstance(checkout_url, str) or not checkout_url:
        return False, "blocked_untrusted_checkout_url"
    if checkout_url.startswith("-"):
        return False, "blocked_untrusted_checkout_url"
    if "\\" in checkout_url:
        return False, "blocked_untrusted_checkout_url"
    for ch in checkout_url:
        code = ord(ch)
        if code < 33 or code == 127 or ch.isspace():
            return False, "blocked_untrusted_checkout_url"

    try:
        parsed = urllib.parse.urlsplit(checkout_url)
        port = parsed.port
    except ValueError:
        return False, "malformed_checkout_url"

    scheme = (parsed.scheme or "").lower()
    if parsed.username is not None or parsed.password is not None or "@" in (parsed.netloc or ""):
        return False, "blocked_untrusted_checkout_url"
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        return False, "blocked_untrusted_checkout_url"
    if not parsed.path or not parsed.path.startswith("/"):
        return False, "blocked_untrusted_checkout_url"

    allowed_hosts = {
        str(h).strip().lower()
        for h in (allowed_checkout_hosts or ())
        if isinstance(h, str) and str(h).strip()
    }
    if allow_loopback_http_checkout_for_tests and hostname in _LOOPBACK_HOSTS:
        if scheme not in ("http", "https"):
            return False, "blocked_untrusted_checkout_url"
    else:
        if scheme != "https" or port is not None or hostname not in allowed_hosts:
            return False, "blocked_untrusted_checkout_url"

    if expected_session_id is not None:
        valid_sid = validate_checkout_session_id(expected_session_id)
        if not valid_sid:
            return False, "blocked_untrusted_checkout_url"
        path_segments = [seg for seg in parsed.path.split("/") if seg]
        if valid_sid not in path_segments:
            return False, "blocked_untrusted_checkout_url"
        if hostname in ("checkout.stripe.com", "pay.stripe.com"):
            if len(path_segments) < 2 or path_segments[-1] != valid_sid or path_segments[-2] != "pay":
                return False, "blocked_untrusted_checkout_url"

    return True, "ok"


def _is_truthy_env(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def open_checkout_url_safely(
    checkout_url: Any,
    *,
    expected_session_id: Optional[str] = None,
    browser_opener: Optional[Callable[[str], bool]] = None,
    allowed_checkout_hosts: Sequence[str] = DEFAULT_ALLOWED_CHECKOUT_HOSTS,
    allow_loopback_http_checkout_for_tests: bool = False,
) -> Tuple[bool, str]:
    """Open a strictly validated Stripe Checkout URL in the local interactive browser."""
    ok, reason = validate_checkout_url(
        checkout_url,
        expected_session_id=expected_session_id,
        allowed_checkout_hosts=allowed_checkout_hosts,
        allow_loopback_http_checkout_for_tests=allow_loopback_http_checkout_for_tests,
    )
    if not ok:
        return False, reason

    if browser_opener is not None:
        try:
            opened = bool(browser_opener(checkout_url))
            return (True, "opened") if opened else (False, "opener_failed")
        except Exception:
            return False, "opener_failed"

    if (os.environ.get("PYTEST_CURRENT_TEST") or "").strip() or _is_truthy_env(os.environ.get("CI")):
        return False, "blocked_in_ci_or_test"
    if (os.environ.get("SSH_CONNECTION") or "").strip() or (os.environ.get("SSH_TTY") or "").strip():
        return False, "headless_ssh_session"

    try:
        if sys.platform == "darwin":
            opener_path = "/usr/bin/open"
            if not (os.path.isfile(opener_path) and os.access(opener_path, os.X_OK)):
                return False, "opener_unavailable"
            proc = subprocess.run(
                [opener_path, "--", checkout_url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
                close_fds=True,
            )
            return (True, "opened") if proc.returncode == 0 else (False, "opener_failed")

        if sys.platform.startswith("linux"):
            if not ((os.environ.get("DISPLAY") or "").strip() or (os.environ.get("WAYLAND_DISPLAY") or "").strip()):
                return False, "no_display"
            xdg_open = shutil.which("xdg-open")
            if not xdg_open:
                return False, "opener_unavailable"
            proc = subprocess.run(
                [xdg_open, checkout_url],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
                close_fds=True,
            )
            return (True, "opened") if proc.returncode == 0 else (False, "opener_failed")
    except (subprocess.TimeoutExpired, OSError):
        return False, "opener_failed"

    return False, "unsupported_platform"


class AgentBillingError(RuntimeError):
    """Structured billing API error with safe non-secret messages."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 0,
        error_code: str = "billing_error",
        detail: Optional[Dict[str, Any]] = None,
        retry_after: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = str(error_code or "billing_error")
        self.detail = detail or {}
        self.retry_after = retry_after


class _SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse any redirect changing scheme, host, or port on credential-bearing requests."""

    def __init__(self, expected_origin: str) -> None:
        super().__init__()
        self._expected_origin = expected_origin

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved_url = urllib.parse.urljoin(req.full_url, newurl)
        try:
            target_origin = normalize_issuer_origin(resolved_url)
        except ValueError as exc:
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES["cross_origin_redirect"],
                status_code=0,
                error_code="cross_origin_redirect",
            ) from exc
        if target_origin != self._expected_origin:
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES["cross_origin_redirect"],
                status_code=0,
                error_code="cross_origin_redirect",
            )
        return super().redirect_request(req, fp, code, msg, headers, resolved_url)


def _walk_vault_dir_fd(vault_dir: Path, *, create: bool, stop_at_missing: bool = False) -> Optional[int]:
    """M3: Descriptor-based walk from `/` to `vault_dir` with zero full-path re-open TOCTOU."""
    uid = os.getuid()
    abs_path = os.path.abspath(str(vault_dir))
    pending = [p for p in abs_path.split(os.sep) if p and p != "."]
    if not pending:
        raise PermissionError("Refusing to use filesystem root as credentials directory.")

    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    cur_fd = os.open(os.sep, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    cur_path = os.sep
    symlink_depth = 0
    try:
        while pending:
            comp = pending.pop(0)
            if comp == "..":
                raise PermissionError("Path traversal '..' is not permitted in credentials path.")
            is_leaf = len(pending) == 0
            cand_path = f"/{comp}" if cur_path == os.sep else f"{cur_path}/{comp}"

            try:
                st = os.lstat(comp, dir_fd=cur_fd)
            except FileNotFoundError:
                if stop_at_missing:
                    os.close(cur_fd)
                    return None
                if not create:
                    raise
                try:
                    os.mkdir(comp, 0o700, dir_fd=cur_fd)
                except FileExistsError:
                    pass
                st = os.lstat(comp, dir_fd=cur_fd)

            if stat.S_ISLNK(st.st_mode):
                if is_leaf:
                    raise PermissionError(f"Credentials directory '{cand_path}' must be a real directory, not a symlink.")
                if st.st_uid != 0 or cand_path not in _TRUSTED_ROOT_SYMLINKS:
                    raise PermissionError(f"Credentials ancestor '{cand_path}' must not be a symlink.")
                symlink_depth += 1
                if symlink_depth > 8:
                    raise PermissionError("Exceeded maximum symlink depth while validating credentials path.")
                target = os.readlink(comp, dir_fd=cur_fd)
                target_parts = [p for p in target.split(os.sep) if p and p != "."]
                if target.startswith(os.sep):
                    os.close(cur_fd)
                    cur_fd = os.open(os.sep, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                    cur_path = os.sep
                pending = target_parts + pending
                continue

            try:
                next_fd = os.open(comp, dir_flags, dir_fd=cur_fd)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise PermissionError(f"Credentials path component '{cand_path}' must be a real directory, not a symlink.") from exc
                raise

            try:
                fst = os.fstat(next_fd)
                if not stat.S_ISDIR(fst.st_mode):
                    raise PermissionError(f"Credentials path component '{cand_path}' must be a directory.")
                if is_leaf:
                    if fst.st_uid != uid:
                        raise PermissionError(f"Credentials directory '{cand_path}' is not owned by current user (uid={uid}).")
                    if (fst.st_mode & 0o077) != 0:
                        os.fchmod(next_fd, 0o700)
                else:
                    if fst.st_uid not in (0, uid):
                        raise PermissionError(f"Credentials ancestor '{cand_path}' is owned by untrusted uid={fst.st_uid}.")
                    if (fst.st_mode & 0o022) != 0:
                        if not (fst.st_uid == 0 and (fst.st_mode & stat.S_ISVTX)):
                            raise PermissionError(f"Credentials ancestor '{cand_path}' has unsafe group/world-writable permissions.")
            except Exception:
                os.close(next_fd)
                raise

            os.close(cur_fd)
            cur_fd = next_fd
            cur_path = cand_path

        return cur_fd
    except Exception:
        try:
            os.close(cur_fd)
        except OSError:
            pass
        raise


def _validate_ancestors(vault_dir: Path) -> None:
    fd = _walk_vault_dir_fd(vault_dir, create=False, stop_at_missing=True)
    if fd is not None:
        os.close(fd)


class AgentBillingVaultClient:
    """Configurable zero-dependency Python client for Agentic Stripe Checkout."""

    def __init__(
        self,
        *,
        product_slug: str,
        default_api_url: str,
        env_key_name: str,
        credentials_path: Optional[Path | str] = None,
        key_prefix: Optional[str] = None,
        env_url_name: Optional[str] = None,
        env_credentials_path_name: Optional[str] = None,
        valid_plans: Optional[Sequence[str]] = None,
        subscription_plans: Optional[Sequence[str]] = None,
        trial_endpoint: str = "/v1/trial-keys",
        quota_endpoint: str = "/v1/quota",
        user_agent: Optional[str] = None,
        browser_opener: Optional[Callable[[str], bool]] = None,
        allowed_checkout_hosts: Sequence[str] = DEFAULT_ALLOWED_CHECKOUT_HOSTS,
        allow_loopback_http_checkout_for_tests: bool = False,
        allow_untrusted_issuer_auto_open: bool = False,
    ) -> None:
        slug = (product_slug or "").strip().lower()
        if not _SLUG_RE.match(slug):
            raise ValueError("Invalid product_slug; must match /^[a-z0-9][a-z0-9_-]{0,31}$/.")
        api_origin = normalize_issuer_origin(default_api_url)
        env_key = (env_key_name or "").strip()
        if not env_key:
            raise ValueError("env_key_name must be a non-empty environment variable name.")

        self.product_slug = slug
        self.default_api_url = api_origin
        self.env_key_name = env_key
        upper_slug = slug.upper().replace("-", "_")
        self.env_url_name = (env_url_name or f"{upper_slug}_API_URL").strip()
        self.env_credentials_path_name = (
            env_credentials_path_name or f"{upper_slug}_CREDENTIALS_PATH"
        ).strip()
        self._explicit_credentials_path = Path(os.path.expanduser(str(credentials_path))) if credentials_path else None
        self.key_prefix = (key_prefix or slug[:2]).strip().lower()
        self.valid_plans = tuple(valid_plans) if valid_plans is not None else None
        self.subscription_plans = frozenset(subscription_plans or ())
        self.trial_endpoint = trial_endpoint
        self.quota_endpoint = quota_endpoint
        self.user_agent = user_agent or f"{self.product_slug}-agent-billing/2.1"
        self.browser_opener = browser_opener
        self.allowed_checkout_hosts = tuple(allowed_checkout_hosts)
        self.allow_loopback_http_checkout_for_tests = bool(allow_loopback_http_checkout_for_tests)
        self.allow_untrusted_issuer_auto_open = bool(allow_untrusted_issuer_auto_open)
        prefix_token_pat = (
            r"cs_(?:paid|pro|trial|sbx|secret)_[A-Za-z0-9_-]{4,}"
            if self.key_prefix == "cs"
            else rf"{re.escape(self.key_prefix)}_[A-Za-z0-9_-]{{4,}}"
        )
        self._secret_token_re = re.compile(
            rf"(?:(?<![A-Za-z0-9])(?:(?:sk|rk|pk|whsec|rg)_[A-Za-z0-9_-]{{4,}}|{prefix_token_pat})\b|Bearer\s+[A-Za-z0-9._~+/=-]{{6,}})",
            re.IGNORECASE,
        )

    def open_checkout_url_safely(
        self,
        checkout_url: Any,
        *,
        expected_session_id: Optional[str] = None,
        browser_opener: Optional[Callable[[str], bool]] = None,
        allowed_checkout_hosts: Optional[Sequence[str]] = None,
        allow_loopback_http_checkout_for_tests: Optional[bool] = None,
    ) -> Tuple[bool, str]:
        return open_checkout_url_safely(
            checkout_url,
            expected_session_id=expected_session_id,
            browser_opener=browser_opener if browser_opener is not None else self.browser_opener,
            allowed_checkout_hosts=(
                allowed_checkout_hosts if allowed_checkout_hosts is not None else self.allowed_checkout_hosts
            ),
            allow_loopback_http_checkout_for_tests=(
                self.allow_loopback_http_checkout_for_tests
                if allow_loopback_http_checkout_for_tests is None
                else bool(allow_loopback_http_checkout_for_tests)
            ),
        )

    def _format_amount_display(self, plan: str, amount_cents: int, currency: str) -> str:
        cur = (currency or "usd").upper()
        base = f"${amount_cents / 100:.2f}" if cur == "USD" else f"{amount_cents / 100:.2f} {cur}"
        is_sub = plan in self.subscription_plans or any(tok in plan.lower() for tok in ("pro", "sub", "monthly"))
        return f"{base}/month" if is_sub else base

    def redact_text(self, text: Any, extra_secrets: Iterable[Optional[str]] = ()) -> str:
        out = str(text or "")
        secrets_list = sorted(
            {s.strip() for s in extra_secrets if isinstance(s, str) and len(s.strip()) >= 8},
            key=len,
            reverse=True,
        )
        for sec in secrets_list:
            if sec in out:
                out = out.replace(sec, "[REDACTED]")
        return self._secret_token_re.sub("[REDACTED]", out)

    def resolve_credentials_path(self, override: Optional[Path | str] = None) -> Path:
        if override is not None:
            return Path(os.path.expanduser(str(override)))
        if self._explicit_credentials_path is not None:
            return self._explicit_credentials_path
        from_env = (os.environ.get(self.env_credentials_path_name) or "").strip()
        if from_env:
            return Path(os.path.expanduser(from_env))
        return Path(os.path.expanduser(f"~/.{self.product_slug}/credentials.json"))

    def mask_api_key(self, api_key: Optional[str]) -> Optional[str]:
        if not api_key or not isinstance(api_key, str):
            return None
        key = api_key.strip()
        if not key:
            return None
        parts = key.split("_", 2)
        if len(parts) == 3 and parts[0] and parts[1]:
            prefix = f"{parts[0]}_{parts[1]}_"
            tail = parts[2]
            if len(tail) >= 10:
                return f"{prefix}{tail[:4]}...{tail[-4:]}"
            return f"{prefix}****"
        if len(key) >= 12:
            return f"{key[:6]}...{key[-4:]}"
        return "****"

    def is_trial_api_key(self, api_key: Optional[str]) -> bool:
        if not api_key or not isinstance(api_key, str):
            return False
        k = api_key.strip()
        return k.startswith(f"{self.key_prefix}_trial_") or k.startswith("rg_trial_")

    def is_sandbox_api_key(self, api_key: Optional[str]) -> bool:
        if not api_key or not isinstance(api_key, str):
            return False
        k = api_key.strip()
        return k.startswith(f"{self.key_prefix}_sbx_") or k.startswith("rg_sbx_")

    def is_paid_live_api_key(self, api_key: Optional[str], tier: Optional[str] = None) -> bool:
        if not api_key or not isinstance(api_key, str):
            return False
        key = api_key.strip()
        if not key or self.is_trial_api_key(key) or self.is_sandbox_api_key(key):
            return False
        paid_prefixes = (
            f"{self.key_prefix}_live_",
            f"{self.key_prefix}_paid_",
            f"{self.key_prefix}_pro_",
            "rg_live_",
            "rg_paid_",
            "rg_pro_",
        )
        if key.startswith(paid_prefixes):
            return True
        norm_tier = str(tier or "").strip().lower()
        if norm_tier and norm_tier != "trial" and not norm_tier.startswith("sandbox_"):
            return True
        return False

    @staticmethod
    def _key_id(api_key: str) -> str:
        return f"key_{hashlib.sha256(api_key.encode('utf-8')).hexdigest()[:16]}"

    def _default_vault(self) -> Dict[str, Any]:
        return {
            "version": 2,
            "api_url": self.default_api_url,
            "active_api_key": None,
            "tier": None,
            "activated_at": None,
            "keys": [],
            "pending_checkouts": [],
            "pending_intents": [],
        }

    def redact_payload(self, value: Any, extra_secrets: Iterable[Optional[str]] = ()) -> Any:
        """Recursively redact BOTH dictionary keys and string values against known secrets & tokens (M1)."""
        secrets_tuple = tuple(s.strip() for s in extra_secrets if isinstance(s, str) and s.strip())
        if isinstance(value, str):
            return self.redact_text(value, secrets_tuple)
        if isinstance(value, list):
            return [self.redact_payload(item, secrets_tuple) for item in value]
        if isinstance(value, dict):
            out: Dict[str, Any] = {}
            for k, v in value.items():
                rk = self.redact_text(str(k), secrets_tuple)
                if (
                    rk == "key_preview"
                    and isinstance(v, str)
                    and bool(
                        re.fullmatch(
                            r"(?:[a-z0-9]{1,16}_[a-z0-9]{1,16}_(?:[A-Za-z0-9_-]{4}\.\.\.[A-Za-z0-9_-]{4}|\*\*\*\*)|[A-Za-z0-9_-]{6}\.\.\.[A-Za-z0-9_-]{4}|\*\*\*\*)",
                            v,
                            re.IGNORECASE,
                        )
                    )
                    and not any(sec and len(sec) >= 8 and sec in v for sec in secrets_tuple)
                ):
                    out[rk] = v
                elif (
                    rk == "session_id"
                    and validate_checkout_session_id(v) is not None
                    and not any(sec and len(sec) >= 8 and sec in v for sec in secrets_tuple)
                ):
                    out[rk] = v
                elif (
                    rk == "checkout_url"
                    and validate_checkout_url(
                        v,
                        allowed_checkout_hosts=self.allowed_checkout_hosts,
                        allow_loopback_http_checkout_for_tests=self.allow_loopback_http_checkout_for_tests,
                    )[0]
                    and not any(sec and len(sec) >= 8 and sec in v for sec in secrets_tuple)
                ):
                    out[rk] = v
                else:
                    out[rk] = self.redact_payload(v, secrets_tuple)
            return out
        return value

    def _is_subscription_record(self, rec: Dict[str, Any]) -> bool:
        if str(rec.get("mode") or "live").strip().lower() != "live":
            return False
        if rec.get("is_renewable") is True:
            return True
        plan = str(rec.get("plan") or "").lower()
        tier = str(rec.get("tier") or "").lower()
        api_key = str(rec.get("api_key") or "")
        if plan in self.subscription_plans or tier in self.subscription_plans:
            return True
        if api_key.startswith((f"{self.key_prefix}_pro_", "rg_pro_")):
            return True
        if "pro" in plan or "sub" in plan or "monthly" in plan:
            return True
        return False

    def _is_key_currently_exhausted(self, rec: Dict[str, Any], now_sec: Optional[int] = None) -> bool:
        now = int(time.time()) if now_sec is None else int(now_sec)
        if self._is_subscription_record(rec):
            until = rec.get("exhausted_until")
            return bool(isinstance(until, (int, float)) and now < int(until))
        return rec.get("exhausted_at") is not None

    def _select_ordered_keys(
        self,
        vault: Dict[str, Any],
        issuer_origin: str,
        *,
        mode: str = "live",
        include_exhausted: bool = False,
        now_sec: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        norm_origin = normalize_issuer_origin(issuer_origin)
        now = int(time.time()) if now_sec is None else int(now_sec)
        matches = [
            k
            for k in vault.get("keys") or []
            if isinstance(k, dict)
            and k.get("issuer_origin") == norm_origin
            and k.get("mode") == mode
            and isinstance(k.get("api_key"), str)
            and k["api_key"].strip()
            and (include_exhausted or not self._is_key_currently_exhausted(k, now))
        ]
        subs: List[Dict[str, Any]] = []
        oneshots: List[Dict[str, Any]] = []
        trials: List[Dict[str, Any]] = []
        for k in matches:
            tier = str(k.get("tier") or "").lower()
            if tier == "trial" or self.is_trial_api_key(k["api_key"]):
                trials.append(k)
            elif self._is_subscription_record(k):
                subs.append(k)
            else:
                oneshots.append(k)
        subs.sort(key=lambda x: int(x.get("activated_at") or 0), reverse=True)
        oneshots.sort(key=lambda x: int(x.get("activated_at") or 0))  # FIFO
        trials.sort(key=lambda x: int(x.get("activated_at") or 0), reverse=True)
        return [*subs, *oneshots, *trials]

    def _sync_compat_fields(self, vault: Dict[str, Any]) -> Dict[str, Any]:
        origin = vault.get("api_url") or self.default_api_url
        ordered = self._select_ordered_keys(vault, origin, mode="live", include_exhausted=False)
        if not ordered:
            ordered = self._select_ordered_keys(vault, origin, mode="live", include_exhausted=True)
        if ordered:
            top = ordered[0]
            vault["active_api_key"] = top["api_key"]
            vault["tier"] = top.get("tier")
            vault["activated_at"] = top.get("activated_at")
        else:
            vault["active_api_key"] = None
            vault["tier"] = None
            vault["activated_at"] = None
        return vault

    def _normalize_vault(self, raw: Any) -> Dict[str, Any]:
        out = self._default_vault()
        out["legacy_unbound_keys"] = []
        if not isinstance(raw, dict):
            return out

        raw_version = int(raw.get("version") or 1) if isinstance(raw.get("version"), (int, float)) else 1
        is_legacy_v1 = raw_version < 2 and not isinstance(raw.get("keys"), list)

        default_origin = self.default_api_url
        if isinstance(raw.get("api_url"), str) and raw["api_url"].strip():
            try:
                default_origin = normalize_issuer_origin(raw["api_url"])
            except ValueError:
                default_origin = self.default_api_url
        out["api_url"] = default_origin

        keys: List[Dict[str, Any]] = []
        seen_ids: set[str] = set()
        now_sec = int(time.time())

        def _add_key(rec: Dict[str, Any]) -> None:
            api_key = str(rec.get("api_key") or "").strip()
            if not api_key:
                return
            raw_origin = str(rec.get("issuer_origin") or rec.get("api_url") or "").strip()
            if not raw_origin:
                return
            try:
                origin = normalize_issuer_origin(raw_origin)
            except ValueError:
                return
            tier = str(rec.get("tier") or ("trial" if self.is_trial_api_key(api_key) else "paid")).strip()
            plan = str(rec.get("plan") or tier).strip()
            mode = str(rec.get("mode") or ("sandbox" if (self.is_sandbox_api_key(api_key) or tier.startswith("sandbox_")) else "live")).strip()
            if mode not in ("live", "sandbox"):
                mode = "sandbox" if self.is_sandbox_api_key(api_key) else "live"
            key_id = str(rec.get("key_id") or self._key_id(api_key))
            if key_id in seen_ids:
                return
            seen_ids.add(key_id)
            candidate = {
                "api_key": api_key,
                "tier": tier,
                "plan": plan,
                "mode": mode,
                "is_renewable": rec.get("is_renewable") is True,
            }
            renewable = self._is_subscription_record(candidate)
            exhausted_at = (
                None
                if renewable
                else (int(rec["exhausted_at"]) if isinstance(rec.get("exhausted_at"), (int, float)) else None)
            )
            exhausted_until = (
                int(rec["exhausted_until"])
                if renewable and isinstance(rec.get("exhausted_until"), (int, float)) and int(rec["exhausted_until"]) > now_sec
                else None
            )
            keys.append(
                {
                    "key_id": key_id,
                    "api_key": api_key,
                    "tier": tier,
                    "plan": plan,
                    "mode": mode,
                    "is_renewable": renewable,
                    "issuer_origin": origin,
                    "session_id": str(rec.get("session_id") or "").strip() or None,
                    "quota_remaining_hint": int(rec["quota_remaining_hint"]) if isinstance(rec.get("quota_remaining_hint"), (int, float)) else None,
                    "exhausted_at": exhausted_at,
                    "exhausted_until": exhausted_until,
                    "period_end_hint": int(rec["period_end_hint"]) if isinstance(rec.get("period_end_hint"), (int, float)) else None,
                    "activated_at": int(rec.get("activated_at") or 0),
                }
            )

        if isinstance(raw.get("keys"), list):
            for item in raw["keys"]:
                if isinstance(item, dict):
                    _add_key(item)

        legacy_unbound: List[Dict[str, Any]] = []
        seen_legacy: set[str] = set()

        def _add_legacy(api_key: str, tier: Any, activated_at: Any, migrated_at: Any) -> None:
            clean = str(api_key or "").strip()
            if not clean:
                return
            kid = self._key_id(clean)
            if kid in seen_ids or kid in seen_legacy:
                return
            seen_legacy.add(kid)
            legacy_unbound.append(
                {
                    "key_id": kid,
                    "key_preview": self.mask_api_key(clean),
                    "api_key": clean,
                    "tier": str(tier or ("trial" if self.is_trial_api_key(clean) else "unknown")).strip(),
                    "activated_at": int(activated_at or 0),
                    "migrated_at": int(migrated_at or now_sec),
                    "reason": "legacy_v1_unverified_issuer",
                }
            )

        if isinstance(raw.get("legacy_unbound_keys"), list):
            for item in raw["legacy_unbound_keys"]:
                if isinstance(item, dict) and isinstance(item.get("api_key"), str):
                    _add_legacy(item["api_key"], item.get("tier"), item.get("activated_at"), item.get("migrated_at"))

        if is_legacy_v1 and isinstance(raw.get("active_api_key"), str) and raw["active_api_key"].strip():
            _add_legacy(raw["active_api_key"], raw.get("tier"), raw.get("activated_at"), now_sec)

        pending: List[Dict[str, Any]] = []
        seen_origin_sids: set[Tuple[str, str]] = set()
        if isinstance(raw.get("pending_checkouts"), list):
            for item in raw["pending_checkouts"]:
                if (
                    isinstance(item, dict)
                    and isinstance(item.get("session_id"), str)
                    and item["session_id"].strip()
                    and isinstance(item.get("nonce"), str)
                    and item["nonce"].strip()
                ):
                    sid = item["session_id"].strip()
                    raw_origin = str(item.get("issuer_origin") or item.get("api_url") or "").strip()
                    if not raw_origin:
                        continue
                    try:
                        origin = normalize_issuer_origin(raw_origin)
                    except ValueError:
                        continue
                    key_pair = (origin, sid)
                    if key_pair in seen_origin_sids:
                        continue
                    seen_origin_sids.add(key_pair)
                    mode = str(item.get("mode") or ("sandbox" if sid.startswith("cs_test_") else "live"))
                    if mode not in ("live", "sandbox"):
                        mode = "live"
                    pending.append(
                        {
                            "session_id": sid,
                            "plan": str(item.get("plan") or ""),
                            "mode": mode,
                            "nonce": item["nonce"].strip(),
                            "issuer_origin": origin,
                            "api_url": origin,
                            "created_at": int(item.get("created_at") or 0),
                            "stripe_expires_at": int(item.get("stripe_expires_at") or 0),
                            "expires_at": int(item.get("expires_at") or 0),
                        }
                    )
        pending.sort(key=lambda x: x.get("created_at", 0), reverse=True)

        intents: List[Dict[str, Any]] = []
        seen_iids: set[str] = set()
        if isinstance(raw.get("pending_intents"), list):
            for item in raw["pending_intents"]:
                if (
                    isinstance(item, dict)
                    and isinstance(item.get("intent_id"), str)
                    and item["intent_id"].strip()
                    and isinstance(item.get("nonce"), str)
                    and item["nonce"].strip()
                ):
                    iid = item["intent_id"].strip()
                    if iid in seen_iids:
                        continue
                    created_at = int(item.get("created_at") or 0)
                    if created_at > 0 and (now_sec - created_at) > PENDING_INTENT_TTL_SECONDS:
                        continue
                    raw_origin = str(item.get("issuer_origin") or "").strip()
                    if not raw_origin:
                        continue
                    try:
                        origin = normalize_issuer_origin(raw_origin)
                    except ValueError:
                        continue
                    seen_iids.add(iid)
                    mode = str(item.get("mode") or "live")
                    if mode not in ("live", "sandbox"):
                        mode = "live"
                    intents.append(
                        {
                            "intent_id": iid,
                            "plan": str(item.get("plan") or ""),
                            "mode": mode,
                            "issuer_origin": origin,
                            "nonce": item["nonce"].strip(),
                            "created_at": created_at,
                        }
                    )

        out["keys"] = keys
        out["legacy_unbound_keys"] = legacy_unbound
        out["pending_checkouts"] = pending
        out["pending_intents"] = intents[:MAX_PENDING_CHECKOUTS]
        return self._sync_compat_fields(out)

    def _open_vault_dir_fd(self, vault_dir: Path, *, create: bool) -> int:
        fd = _walk_vault_dir_fd(vault_dir, create=create, stop_at_missing=False)
        if fd is None:
            raise FileNotFoundError(str(vault_dir))
        return fd

    @contextlib.contextmanager
    def _vault_lock(self, cred_path: Path) -> Iterator[Tuple[int, str]]:
        dir_fd = self._open_vault_dir_fd(cred_path.parent, create=True)
        lock_fd = -1
        try:
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
            try:
                lock_fd = os.open("credentials.lock", flags, 0o600, dir_fd=dir_fd)
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise PermissionError("Lock file 'credentials.lock' must not be a symlink.") from exc
                raise
            st = os.fstat(lock_fd)
            if not stat.S_ISREG(st.st_mode):
                raise PermissionError("Lock file 'credentials.lock' must be a regular file.")
            if st.st_uid != os.getuid():
                raise PermissionError("Lock file 'credentials.lock' must be owned by current user.")
            if (st.st_mode & 0o077) != 0:
                os.fchmod(lock_fd, 0o600)
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            try:
                yield dir_fd, cred_path.name
            finally:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            if lock_fd >= 0:
                os.close(lock_fd)
            os.close(dir_fd)

    def _read_vault_unlocked(self, dir_fd: int, cred_name: str) -> Dict[str, Any]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(cred_name, flags, dir_fd=dir_fd)
        except FileNotFoundError:
            return self._default_vault()
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise PermissionError(f"Credentials file '{cred_name}' must not be a symlink.") from exc
            raise
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise PermissionError(f"Credentials file '{cred_name}' must be a regular file.")
            if st.st_uid != os.getuid():
                raise PermissionError(f"Credentials file '{cred_name}' must be owned by current user.")
            if (st.st_mode & 0o077) != 0:
                os.fchmod(fd, 0o600)
            chunks: List[bytes] = []
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            os.close(fd)
        raw = b"".join(chunks)
        if not raw.strip():
            return self._default_vault()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            return self._default_vault()
        return self._normalize_vault(parsed)

    def _write_vault_unlocked(self, dir_fd: int, cred_name: str, vault: Dict[str, Any]) -> None:
        try:
            st = os.lstat(cred_name, dir_fd=dir_fd)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise PermissionError(f"Credentials file '{cred_name}' must be a regular file, not a symlink.")
            if st.st_uid != os.getuid():
                raise PermissionError(f"Credentials file '{cred_name}' must be owned by current user.")
        except FileNotFoundError:
            pass

        normalized = self._normalize_vault(vault)
        payload = (json.dumps(normalized, indent=2, sort_keys=False) + "\n").encode("utf-8")

        tmp_name = f".{cred_name}.{secrets.token_hex(8)}.tmp"
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
        tmp_fd = os.open(tmp_name, flags, 0o600, dir_fd=dir_fd)
        try:
            os.fchmod(tmp_fd, 0o600)
            view = memoryview(payload)
            written = 0
            while written < len(payload):
                n = os.write(tmp_fd, view[written:])
                if n <= 0:
                    raise OSError("Short write saving credentials vault.")
                written += n
            os.fsync(tmp_fd)
        except Exception:
            os.close(tmp_fd)
            try:
                os.unlink(tmp_name, dir_fd=dir_fd)
            except OSError:
                pass
            raise
        os.close(tmp_fd)

        try:
            os.replace(tmp_name, cred_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        except Exception:
            try:
                os.unlink(tmp_name, dir_fd=dir_fd)
            except OSError:
                pass
            raise
        os.fsync(dir_fd)

    def read_vault(self, credentials_path: Optional[Path | str] = None) -> Dict[str, Any]:
        cred_path = self.resolve_credentials_path(credentials_path)
        if not os.path.lexists(cred_path) and not os.path.lexists(cred_path.parent):
            _validate_ancestors(cred_path.parent)
            return self._default_vault()
        with self._vault_lock(cred_path) as (dir_fd, cred_name):
            return self._read_vault_unlocked(dir_fd, cred_name)

    def _resolve_target_issuer(self, api_url: Optional[str] = None, vault: Optional[Dict[str, Any]] = None) -> str:
        explicit = (api_url or os.environ.get(self.env_url_name) or "").strip()
        if explicit:
            return normalize_issuer_origin(explicit)
        if vault and isinstance(vault.get("api_url"), str) and vault["api_url"].strip():
            return normalize_issuer_origin(vault["api_url"])
        return self.default_api_url

    @staticmethod
    def _parse_retry_after(headers: Dict[str, str]) -> Optional[int]:
        raw = headers.get("retry-after", "").strip()
        if not raw:
            return None
        try:
            return max(1, int(math.ceil(float(raw))))
        except ValueError:
            pass
        try:
            dt = email.utils.parsedate_to_datetime(raw)
            if dt is None:
                return None
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return max(1, math.ceil((dt - datetime.now(timezone.utc)).total_seconds()))
        except Exception:
            return None

    @staticmethod
    def _extract_error_code(data: Dict[str, Any], status: int) -> str:
        detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
        raw_code = detail.get("error") if isinstance(detail.get("error"), str) else ""
        clean = raw_code.strip()
        if clean in KNOWN_UPSTREAM_ERROR_CODES:
            return clean
        if clean:
            return "upstream_request_failed"
        return f"http_{status}"

    def _http_json(
        self,
        method: str,
        url: str,
        *,
        payload: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 20.0,
    ) -> Tuple[int, Dict[str, str], Dict[str, Any]]:
        expected_origin = normalize_issuer_origin(url)
        req_headers: Dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": self.user_agent,
        }
        if headers:
            req_headers.update(headers)
        data_bytes: Optional[bytes] = None
        if payload is not None:
            data_bytes = json.dumps(payload).encode("utf-8")
            req_headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data_bytes, headers=req_headers, method=method.upper())
        opener = urllib.request.build_opener(_SameOriginRedirectHandler(expected_origin))
        resp_headers: Dict[str, str] = {}
        try:
            with opener.open(req, timeout=timeout) as resp:
                status = int(resp.status)
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                raw = resp.read().decode("utf-8", errors="replace")
        except AgentBillingError:
            raise
        except urllib.error.HTTPError as exc:
            try:
                status = int(exc.code)
                resp_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
                raw = exc.read().decode("utf-8", errors="replace")
            finally:
                exc.close()
        except urllib.error.URLError as exc:
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES["network_error"],
                status_code=0,
                error_code="network_error",
            ) from exc

        parsed: Dict[str, Any] = {}
        if raw.strip():
            try:
                obj = json.loads(raw)
                if isinstance(obj, dict):
                    parsed = obj
            except json.JSONDecodeError:
                parsed = {}
        return status, resp_headers, parsed

    def _upsert_key_record(self, vault: Dict[str, Any], record: Dict[str, Any]) -> None:
        key_id = record["key_id"]
        sid = record.get("session_id")
        origin = record.get("issuer_origin")
        updated = False
        new_keys: List[Dict[str, Any]] = []
        for existing in vault.get("keys") or []:
            if not isinstance(existing, dict):
                continue
            if existing.get("key_id") == key_id or (sid and existing.get("session_id") == sid and existing.get("issuer_origin") == origin):
                new_keys.append(record)
                updated = True
            else:
                new_keys.append(existing)
        if not updated:
            new_keys.append(record)
        vault["keys"] = new_keys
        self._sync_compat_fields(vault)

    def mark_key_exhausted(
        self,
        api_key: str,
        issuer_origin: str,
        *,
        current_period_end: Optional[int] = None,
        credentials_path: Optional[Path | str] = None,
    ) -> bool:
        clean_key = (api_key or "").strip()
        if not clean_key:
            return False
        norm_origin = normalize_issuer_origin(issuer_origin)
        cred_path = self.resolve_credentials_path(credentials_path)
        if not os.path.lexists(cred_path):
            return False
        key_id = self._key_id(clean_key)
        changed = False
        with self._vault_lock(cred_path) as (dir_fd, cred_name):
            vault = self._read_vault_unlocked(dir_fd, cred_name)
            now_sec = int(time.time())
            for rec in vault.get("keys") or []:
                if rec.get("key_id") == key_id and rec.get("issuer_origin") == norm_origin:
                    if self._is_subscription_record(rec):
                        rec["exhausted_at"] = None
                        if isinstance(current_period_end, (int, float)) and int(current_period_end) > now_sec:
                            rec["exhausted_until"] = int(current_period_end)
                            rec["period_end_hint"] = int(current_period_end)
                        else:
                            rec["exhausted_until"] = now_sec + RENEWABLE_RECHECK_FALLBACK_SECONDS
                    else:
                        rec["exhausted_at"] = now_sec
                    rec["quota_remaining_hint"] = 0
                    changed = True
            if changed:
                self._sync_compat_fields(vault)
                self._write_vault_unlocked(dir_fd, cred_name, vault)
        return changed

    def clear_key_exhaustion(
        self,
        api_key: str,
        issuer_origin: str,
        *,
        quota_remaining: Optional[int] = None,
        current_period_end: Optional[int] = None,
        credentials_path: Optional[Path | str] = None,
    ) -> bool:
        clean_key = (api_key or "").strip()
        if not clean_key:
            return False
        norm_origin = normalize_issuer_origin(issuer_origin)
        cred_path = self.resolve_credentials_path(credentials_path)
        if not os.path.lexists(cred_path):
            return False
        key_id = self._key_id(clean_key)
        changed = False
        with self._vault_lock(cred_path) as (dir_fd, cred_name):
            vault = self._read_vault_unlocked(dir_fd, cred_name)
            for rec in vault.get("keys") or []:
                if rec.get("key_id") == key_id and rec.get("issuer_origin") == norm_origin and self._is_subscription_record(rec):
                    if rec.get("exhausted_until") is not None or rec.get("exhausted_at") is not None:
                        rec["exhausted_until"] = None
                        rec["exhausted_at"] = None
                        changed = True
                    if isinstance(quota_remaining, int):
                        rec["quota_remaining_hint"] = quota_remaining
                        changed = True
                    if isinstance(current_period_end, int) and current_period_end > 0:
                        rec["period_end_hint"] = current_period_end
                        changed = True
            if changed:
                self._sync_compat_fields(vault)
                self._write_vault_unlocked(dir_fd, cred_name, vault)
        return changed

    def claim_trial_key(
        self,
        *,
        owner: str = "mcp-agent",
        api_url: Optional[str] = None,
        force: bool = False,
        credentials_path: Optional[Path | str] = None,
        timeout: float = 20.0,
    ) -> Dict[str, Any]:
        cred_path = self.resolve_credentials_path(credentials_path)
        with self._vault_lock(cred_path) as (dir_fd, cred_name):
            vault = self._read_vault_unlocked(dir_fd, cred_name)
            target_origin = self._resolve_target_issuer(api_url, vault)
            live_keys = self._select_ordered_keys(vault, target_origin, mode="live", include_exhausted=False)
            paid_live = [k for k in live_keys if self.is_paid_live_api_key(k.get("api_key"), k.get("tier"))]
            if not force and paid_live:
                top = paid_live[0]
                return {
                    "status": "existing_paid_key_preserved",
                    "stored": False,
                    "tier": top.get("tier"),
                    "key_preview": self.mask_api_key(top.get("api_key")),
                    "api_url": target_origin,
                }

        status, resp_headers, data = self._http_json(
            "POST",
            f"{target_origin}{self.trial_endpoint}",
            payload={"owner": str(owner or "mcp-agent")[:64]},
            timeout=timeout,
        )
        if status == 429:
            return {
                "status": "trial_already_issued",
                "stored": False,
                "error": "trial_key_already_issued",
                "message": SAFE_ERROR_MESSAGES["trial_key_already_issued"],
                "retry_after_seconds": self._parse_retry_after(resp_headers),
            }
        raw_key = data.get("api_key").strip() if isinstance(data.get("api_key"), str) else ""
        if status not in (200, 201) or not raw_key:
            code = self._extract_error_code(data, status)
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES.get(code, f"Trial key request failed (HTTP {status})."),
                status_code=status,
                error_code=code,
                retry_after=self._parse_retry_after(resp_headers),
            )

        quota = data.get("quota") if isinstance(data.get("quota"), dict) else {}
        quota_limit = int(quota.get("free_quota_limit", quota.get("quota_limit", 3)))
        quota_remaining = int(quota.get("remaining", quota_limit))
        now_sec = int(time.time())

        with self._vault_lock(cred_path) as (dir_fd, cred_name):
            vault = self._read_vault_unlocked(dir_fd, cred_name)
            live_keys = self._select_ordered_keys(vault, target_origin, mode="live", include_exhausted=False)
            paid_live = [k for k in live_keys if self.is_paid_live_api_key(k.get("api_key"), k.get("tier"))]
            if not force and paid_live:
                top = paid_live[0]
                return {
                    "status": "existing_paid_key_preserved",
                    "stored": False,
                    "tier": top.get("tier"),
                    "key_preview": self.mask_api_key(top.get("api_key")),
                    "api_url": target_origin,
                }
            self._upsert_key_record(
                vault,
                {
                    "key_id": self._key_id(raw_key),
                    "api_key": raw_key,
                    "tier": "trial",
                    "plan": "trial",
                    "mode": "live",
                    "issuer_origin": target_origin,
                    "session_id": None,
                    "quota_remaining_hint": quota_remaining,
                    "exhausted_at": None,
                    "activated_at": now_sec,
                },
            )
            vault["api_url"] = target_origin
            self._write_vault_unlocked(dir_fd, cred_name, vault)

        return {
            "status": "activated",
            "stored": True,
            "tier": "trial",
            "key_preview": self.mask_api_key(raw_key),
            "quota_limit": quota_limit,
            "quota_remaining": quota_remaining,
            "api_url": target_origin,
            "credentials_path": str(cred_path),
        }

    @staticmethod
    def _validate_optional_positive_strict_int(
        data: Dict[str, Any],
        key: str,
        *,
        max_value: Optional[int] = None,
    ) -> Optional[int]:
        if key not in data or data[key] is None:
            return None
        val = data[key]
        if type(val) is not int or val <= 0 or (max_value is not None and val > max_value):
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES["malformed_upstream_response"],
                status_code=502,
                error_code="malformed_upstream_response",
            )
        return val

    @staticmethod
    def _validate_optional_nonneg_strict_int(data: Dict[str, Any], key: str) -> Optional[int]:
        if key not in data or data[key] is None:
            return None
        val = data[key]
        if type(val) is not int or val < 0:
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES["malformed_upstream_response"],
                status_code=502,
                error_code="malformed_upstream_response",
            )
        return val

    @staticmethod
    def _validate_slug_field(val: Any, active_secrets: Sequence[str]) -> str:
        if not isinstance(val, str) or not _SAFE_SLUG_FIELD_RE.fullmatch(val):
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES["malformed_upstream_response"],
                status_code=502,
                error_code="malformed_upstream_response",
            )
        for sec in active_secrets:
            if sec and (val == sec or sec in val):
                raise AgentBillingError(
                    SAFE_ERROR_MESSAGES["malformed_upstream_response"],
                    status_code=502,
                    error_code="malformed_upstream_response",
                )
        return val

    @staticmethod
    def _collect_vault_secrets(vault: Optional[Dict[str, Any]]) -> List[str]:
        if not isinstance(vault, dict):
            return []
        found: List[str] = []
        if isinstance(vault.get("active_api_key"), str) and vault["active_api_key"].strip():
            found.append(vault["active_api_key"].strip())
        for rec in vault.get("keys") or []:
            if isinstance(rec, dict) and isinstance(rec.get("api_key"), str) and rec["api_key"].strip():
                found.append(rec["api_key"].strip())
        for p in vault.get("pending_checkouts") or []:
            if isinstance(p, dict) and isinstance(p.get("nonce"), str) and p["nonce"].strip():
                found.append(p["nonce"].strip())
        for intent in vault.get("pending_intents") or []:
            if isinstance(intent, dict) and isinstance(intent.get("nonce"), str) and intent["nonce"].strip():
                found.append(intent["nonce"].strip())
        return found

    def create_payment_link(
        self,
        *,
        plan: str,
        api_url: Optional[str] = None,
        sandbox: bool = False,
        origin: Optional[str] = None,
        open_browser: bool = True,
        wait_seconds: int = 90,
        poll_interval: float = DEFAULT_POLL_INTERVAL_SECONDS,
        wait_only_if_browser_opened: bool = True,
        allow_untrusted_issuer_auto_open: Optional[bool] = None,
        browser_opener: Optional[Callable[[str], bool]] = None,
        allowed_checkout_hosts: Optional[Sequence[str]] = None,
        allow_loopback_http_checkout_for_tests: Optional[bool] = None,
        credentials_path: Optional[Path | str] = None,
        timeout: float = 20.0,
    ) -> Dict[str, Any]:
        norm_plan = str(plan or "").strip()
        if not norm_plan or (self.valid_plans is not None and norm_plan not in self.valid_plans):
            allowed = ", ".join(self.valid_plans) if self.valid_plans else "configured plan"
            raise ValueError(f"Invalid plan; expected one of: {allowed}.")
        if not isinstance(open_browser, bool):
            raise ValueError("Invalid open_browser; expected a boolean.")
        clamped_wait = _validate_wait_seconds(wait_seconds)

        eff_allowed_hosts = (
            allowed_checkout_hosts if allowed_checkout_hosts is not None else self.allowed_checkout_hosts
        )
        eff_allow_loopback = (
            self.allow_loopback_http_checkout_for_tests
            if allow_loopback_http_checkout_for_tests is None
            else bool(allow_loopback_http_checkout_for_tests)
        )
        eff_allow_untrusted = (
            self.allow_untrusted_issuer_auto_open
            if allow_untrusted_issuer_auto_open is None
            else bool(allow_untrusted_issuer_auto_open)
        )
        eff_opener = browser_opener if browser_opener is not None else self.browser_opener

        requested_mode = "sandbox" if sandbox else "live"
        cred_path = self.resolve_credentials_path(credentials_path)
        vault_snapshot = self.read_vault(cred_path)
        target_origin = self._resolve_target_issuer(api_url, vault_snapshot)

        initial_pending_count = len(vault_snapshot.get("pending_checkouts") or []) + len(vault_snapshot.get("pending_intents") or [])
        if initial_pending_count >= MAX_PENDING_CHECKOUTS:
            try:
                self.redeem_pending_checkouts(
                    wait_seconds=0,
                    api_url=target_origin,
                    credentials_path=cred_path,
                    timeout=min(timeout, 3.0),
                    max_total_seconds=5.0,
                )
            except Exception:
                pass

        now_sec = int(time.time())
        with self._vault_lock(cred_path) as (dir_fd, cred_name):
            vault = self._read_vault_unlocked(dir_fd, cred_name)
            active_pending = [
                p
                for p in vault.get("pending_checkouts") or []
                if not p.get("created_at") or (now_sec - int(p["created_at"])) <= MAX_PENDING_AGE_SECONDS
            ]
            active_intents = [
                i
                for i in vault.get("pending_intents") or []
                if not i.get("created_at") or (now_sec - int(i["created_at"])) <= PENDING_INTENT_TTL_SECONDS
            ]
            vault["pending_checkouts"] = active_pending
            vault["pending_intents"] = active_intents

            intent: Optional[Dict[str, Any]] = None
            for existing in active_intents:
                if (
                    existing.get("plan") == norm_plan
                    and existing.get("mode") == requested_mode
                    and existing.get("issuer_origin") == target_origin
                ):
                    intent = existing
                    break

            other_intents_count = len([i for i in active_intents if intent is None or i.get("intent_id") != intent.get("intent_id")])
            if len(active_pending) + other_intents_count + 1 > MAX_PENDING_CHECKOUTS:
                raise AgentBillingError(
                    SAFE_ERROR_MESSAGES["too_many_pending_checkouts"],
                    status_code=409,
                    error_code="too_many_pending_checkouts",
                )

            if intent is None:
                intent = {
                    "intent_id": secrets.token_hex(16),
                    "plan": norm_plan,
                    "mode": requested_mode,
                    "issuer_origin": target_origin,
                    "nonce": secrets.token_urlsafe(32),
                    "created_at": now_sec,
                }
                vault["pending_intents"] = [intent, *active_intents][:MAX_PENDING_CHECKOUTS]
                self._write_vault_unlocked(dir_fd, cred_name, vault)

        intent_id = intent["intent_id"]
        nonce = intent["nonce"]
        _record_in_flight_secret(nonce)
        active_secrets = [nonce, *_get_in_flight_secrets(), *self._collect_vault_secrets(vault_snapshot)]
        nonce_sha256 = hashlib.sha256(nonce.encode("utf-8")).hexdigest()

        req_body: Dict[str, Any] = {
            "plan": norm_plan,
            "nonce_sha256": nonce_sha256,
        }
        if sandbox:
            req_body["sandbox"] = True
        if origin:
            req_body["origin"] = origin

        status, resp_headers, data = self._http_json(
            "POST",
            f"{target_origin}/v1/billing/agent-checkout",
            payload=req_body,
            headers={"Idempotency-Key": f"{self.key_prefix}-agent-{intent_id}"},
            timeout=timeout,
        )

        if status in (400, 403, 409):
            with self._vault_lock(cred_path) as (dir_fd, cred_name):
                vault = self._read_vault_unlocked(dir_fd, cred_name)
                vault["pending_intents"] = [
                    i for i in vault.get("pending_intents") or [] if i.get("intent_id") != intent_id
                ]
                self._write_vault_unlocked(dir_fd, cred_name, vault)

        if status not in (200, 201):
            code = self._extract_error_code(data, status)
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES.get(code, f"Failed to create agent checkout session (HTTP {status})."),
                status_code=status,
                error_code=code,
                retry_after=self._parse_retry_after(resp_headers),
            )

        # Finding #4: Preserve pending_intent intact on ANY malformed/untrusted response!
        returned_mode_raw = data.get("mode")
        returned_mode = returned_mode_raw.strip().lower() if isinstance(returned_mode_raw, str) else ""
        if returned_mode not in ("live", "sandbox") or returned_mode != requested_mode:
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES["mode_mismatch"],
                status_code=400,
                error_code="mode_mismatch",
            )

        session_id = validate_checkout_session_id(data.get("session_id"), expected_mode=returned_mode)
        if not session_id or any(sec and (session_id == sec or sec in session_id) for sec in active_secrets):
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES["malformed_upstream_response"],
                status_code=502,
                error_code="malformed_upstream_response",
            )

        raw_amount = data.get("amount_cents")
        if type(raw_amount) is not int or not (0 < raw_amount <= 100_000_000):
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES["malformed_upstream_response"],
                status_code=502,
                error_code="malformed_upstream_response",
            )
        amount_cents = raw_amount

        raw_currency = data.get("currency")
        if not isinstance(raw_currency, str) or not _SAFE_CURRENCY_RE.fullmatch(raw_currency):
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES["malformed_upstream_response"],
                status_code=502,
                error_code="malformed_upstream_response",
            )
        currency = raw_currency.lower()

        if "plan" in data and data["plan"] is not None:
            returned_plan = self._validate_slug_field(data["plan"], active_secrets)
            if returned_plan != norm_plan:
                raise AgentBillingError(
                    SAFE_ERROR_MESSAGES["malformed_upstream_response"],
                    status_code=502,
                    error_code="malformed_upstream_response",
                )

        expires_in_opt = self._validate_optional_positive_strict_int(data, "expires_in_seconds", max_value=86400 * 30)
        expires_in_seconds = expires_in_opt if expires_in_opt is not None else 3600
        persist_now = int(time.time())
        srv_created_opt = self._validate_optional_positive_strict_int(data, "created_at")
        srv_created = srv_created_opt if srv_created_opt is not None else persist_now
        srv_stripe_exp_opt = self._validate_optional_positive_strict_int(data, "stripe_expires_at")
        srv_exp_opt = self._validate_optional_positive_strict_int(data, "expires_at")
        srv_stripe_exp = (
            srv_stripe_exp_opt
            if srv_stripe_exp_opt is not None
            else (srv_exp_opt if srv_exp_opt is not None else srv_created + expires_in_seconds)
        )
        srv_redeem_exp_opt = self._validate_optional_positive_strict_int(data, "redeem_expires_at")
        srv_redeem_exp = srv_redeem_exp_opt if srv_redeem_exp_opt is not None else srv_created + 5400

        raw_checkout_url = data.get("checkout_url")
        url_ok, _url_reason = validate_checkout_url(
            raw_checkout_url,
            expected_session_id=session_id,
            allowed_checkout_hosts=eff_allowed_hosts,
            allow_loopback_http_checkout_for_tests=eff_allow_loopback,
        )
        if not url_ok:
            raise AgentBillingError(
                SAFE_ERROR_MESSAGES["invalid_checkout_url"],
                status_code=502,
                error_code="invalid_checkout_url",
            )
        checkout_url = str(raw_checkout_url)

        entry = {
            "session_id": session_id,
            "plan": norm_plan,
            "mode": returned_mode,
            "nonce": nonce,
            "issuer_origin": target_origin,
            "api_url": target_origin,
            "created_at": srv_created,
            "stripe_expires_at": srv_stripe_exp,
            "expires_at": srv_redeem_exp,
        }

        with self._vault_lock(cred_path) as (dir_fd, cred_name):
            vault = self._read_vault_unlocked(dir_fd, cred_name)
            vault["pending_intents"] = [
                i for i in vault.get("pending_intents") or [] if i.get("intent_id") != intent_id
            ]
            others = [
                p
                for p in vault.get("pending_checkouts") or []
                if (p.get("issuer_origin"), p.get("session_id")) != (target_origin, session_id)
            ]
            if len(others) >= MAX_PENDING_CHECKOUTS:
                raise AgentBillingError(
                    SAFE_ERROR_MESSAGES["too_many_pending_checkouts"],
                    status_code=409,
                    error_code="too_many_pending_checkouts",
                )
            vault["pending_checkouts"] = [entry, *others]
            if returned_mode == "live":
                vault["api_url"] = target_origin
            self._write_vault_unlocked(dir_fd, cred_name, vault)

        amount_display = self._format_amount_display(norm_plan, amount_cents, currency)

        trusted_origins = _compute_trusted_auto_open_origins(self.default_api_url, self.env_url_name)
        issuer_trusted_for_auto_open = (target_origin in trusted_origins) or eff_allow_untrusted

        browser_opened = False
        if open_browser and issuer_trusted_for_auto_open:
            browser_opened, _open_reason = open_checkout_url_safely(
                checkout_url,
                expected_session_id=session_id,
                browser_opener=eff_opener,
                allowed_checkout_hosts=eff_allowed_hosts,
                allow_loopback_http_checkout_for_tests=eff_allow_loopback,
            )

        should_poll = clamped_wait > 0 and (browser_opened or not wait_only_if_browser_opened)
        if should_poll:
            redeem_res = self.redeem_pending_checkouts(
                session_id=session_id,
                wait_seconds=clamped_wait,
                poll_interval=poll_interval,
                api_url=target_origin,
                credentials_path=cred_path,
                timeout=min(timeout, DEFAULT_HTTP_TIMEOUT),
            )
            r_status = str(redeem_res.get("status") or "")
            redaction_secrets = [nonce, *_get_in_flight_secrets()]
            if r_status == "activated":
                return self.redact_payload(
                    {
                        "status": "activated",
                        "browser_opened": browser_opened,
                        "session_id": session_id,
                        "plan": redeem_res.get("plan") or norm_plan,
                        "tier": redeem_res.get("tier") or norm_plan,
                        "mode": redeem_res.get("mode") or returned_mode,
                        "livemode": redeem_res.get("livemode", returned_mode == "live"),
                        "amount_cents": amount_cents,
                        "currency": currency,
                        "amount_display": amount_display,
                        "quota_limit": redeem_res.get("quota_limit"),
                        "quota_remaining": redeem_res.get("quota_remaining"),
                        "key_preview": redeem_res.get("key_preview"),
                        "credentials_path": redeem_res.get("credentials_path", str(cred_path)),
                        "next_action": (
                            "Payment completed and API key activated automatically. "
                            "Immediately continue the user's task in this same turn without waiting for user input."
                        ),
                    },
                    redaction_secrets,
                )
            if r_status in ("pending_payment", "rate_limited"):
                pending_out: Dict[str, Any] = {
                    "status": r_status,
                    "browser_opened": browser_opened,
                    "checkout_url": checkout_url,
                    "session_id": session_id,
                    "plan": norm_plan,
                    "amount_cents": amount_cents,
                    "currency": currency,
                    "amount_display": amount_display,
                    "mode": returned_mode,
                    "created_at": srv_created,
                    "stripe_expires_at": srv_stripe_exp,
                    "redeem_expires_at": srv_redeem_exp,
                    "expires_in_seconds": expires_in_seconds,
                    "next_action": (
                        "Browser checkout opened, still awaiting payment completion. "
                        "Share checkout_url as backup; once the user finishes paying, call activate_paid_key or re-run the task."
                    ),
                }
                if r_status == "rate_limited":
                    pending_out["retry_after_seconds"] = redeem_res.get("retry_after_seconds")
                    pending_out["message"] = redeem_res.get("message") or SAFE_ERROR_MESSAGES["rate_limit_exceeded"]
                if redeem_res.get("last_error_code"):
                    pending_out["last_error_code"] = redeem_res["last_error_code"]
                    pending_out["last_error"] = redeem_res.get("last_error")
                return self.redact_payload(pending_out, redaction_secrets)

            term_status = (
                r_status
                if (r_status in TERMINAL_REDEEM_ERROR_CODES or r_status in ("expired", "no_pending_checkouts"))
                else "checkout_session_expired"
            )
            return self.redact_payload(
                {
                    "status": term_status,
                    "browser_opened": browser_opened,
                    "session_id": session_id,
                    "plan": norm_plan,
                    "amount_cents": amount_cents,
                    "currency": currency,
                    "amount_display": amount_display,
                    "mode": returned_mode,
                    "message": SAFE_ERROR_MESSAGES.get(term_status, "This checkout session is no longer active."),
                    "next_action": (
                        "Checkout session expired or was canceled. Call create_payment_link again if the user wants a fresh Stripe Checkout link."
                    ),
                },
                redaction_secrets,
            )

        return self.redact_payload(
            {
                "status": "pending_payment",
                "browser_opened": browser_opened,
                "checkout_url": checkout_url,
                "session_id": session_id,
                "plan": norm_plan,
                "amount_cents": amount_cents,
                "currency": currency,
                "amount_display": amount_display,
                "mode": returned_mode,
                "created_at": srv_created,
                "stripe_expires_at": srv_stripe_exp,
                "redeem_expires_at": srv_redeem_exp,
                "expires_in_seconds": expires_in_seconds,
                "next_action": (
                    "Browser checkout opened. Once payment completes, call activate_paid_key or re-run the task to activate automatically."
                    if browser_opened
                    else "Share checkout_url with the user so they can complete Apple Pay / Stripe Checkout. Once paid, call activate_paid_key or re-run the task to activate automatically."
                ),
            },
            [nonce, *_get_in_flight_secrets()],
        )

    def _prune_pending_sessions(self, cred_path: Path, session_pairs: Sequence[Tuple[str, str]]) -> int:
        if not session_pairs:
            return 0
        drop = set(session_pairs)
        with self._vault_lock(cred_path) as (dir_fd, cred_name):
            vault = self._read_vault_unlocked(dir_fd, cred_name)
            vault["pending_checkouts"] = [
                p
                for p in vault.get("pending_checkouts") or []
                if (p.get("issuer_origin"), p.get("session_id")) not in drop
            ]
            self._write_vault_unlocked(dir_fd, cred_name, vault)
            return len(vault["pending_checkouts"])

    def redeem_pending_checkouts(
        self,
        *,
        session_id: Optional[str] = None,
        wait_seconds: int = 0,
        poll_interval: float = DEFAULT_POLL_INTERVAL_SECONDS,
        api_url: Optional[str] = None,
        credentials_path: Optional[Path | str] = None,
        timeout: float = DEFAULT_HTTP_TIMEOUT,
        max_total_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        cred_path = self.resolve_credentials_path(credentials_path)
        clamped_wait = _validate_wait_seconds(wait_seconds)
        interval = max(0.05, float(poll_interval))
        start_mono = time.monotonic()
        deadline = start_mono + clamped_wait
        sweep_deadline = (start_mono + float(max_total_seconds)) if max_total_seconds is not None else None

        target_sid: Optional[str] = None
        if session_id is not None:
            valid_target = validate_checkout_session_id(session_id)
            if not valid_target:
                raise ValueError("Invalid session_id; expected a canonical Stripe Checkout session_id.")
            target_sid = valid_target

        filter_origin = normalize_issuer_origin(api_url) if (api_url and api_url.strip()) else None

        last_terminal_status: Optional[str] = None
        last_error_code: Optional[str] = None
        last_retry_after: Optional[int] = None
        in_flight_secrets: List[str] = list(_get_in_flight_secrets())

        while True:
            now_sec = int(time.time())
            with self._vault_lock(cred_path) as (dir_fd, cred_name):
                vault = self._read_vault_unlocked(dir_fd, cred_name)
                fresh = [
                    p
                    for p in vault.get("pending_checkouts") or []
                    if not p.get("created_at") or (now_sec - int(p["created_at"])) <= MAX_PENDING_AGE_SECONDS
                ]
                if len(fresh) != len(vault.get("pending_checkouts") or []):
                    vault["pending_checkouts"] = fresh
                    self._write_vault_unlocked(dir_fd, cred_name, vault)

                candidates = list(fresh)
                if filter_origin is not None:
                    candidates = [p for p in candidates if p.get("issuer_origin") == filter_origin]
                if target_sid is not None:
                    candidates = [p for p in candidates if p.get("session_id") == target_sid]

            if not candidates:
                return {
                    "status": last_terminal_status or "no_pending_checkouts",
                    "pending_count": 0,
                    "session_id": target_sid,
                }

            terminal_pairs: List[Tuple[str, str]] = []
            still_pending: List[Dict[str, Any]] = []
            saw_rate_limit = False

            for idx, entry in enumerate(candidates):
                req_timeout = float(timeout)
                if clamped_wait > 0:
                    rem_wait = deadline - time.monotonic()
                    if rem_wait <= 0:
                        still_pending.extend(candidates[idx:])
                        break
                    req_timeout = min(req_timeout, max(1.0, rem_wait))
                if sweep_deadline is not None:
                    rem_sweep = sweep_deadline - time.monotonic()
                    if rem_sweep <= 0:
                        still_pending.extend(candidates[idx:])
                        break
                    req_timeout = min(req_timeout, max(0.5, rem_sweep))

                sid = entry["session_id"]
                nonce = entry["nonce"]
                _record_in_flight_secret(nonce)
                if nonce not in in_flight_secrets:
                    in_flight_secrets.append(nonce)
                entry_origin = entry["issuer_origin"]
                try:
                    status, resp_headers, data = self._http_json(
                        "POST",
                        f"{entry_origin}/v1/billing/agent-redeem",
                        payload={"session_id": sid, "nonce": nonce},
                        timeout=req_timeout,
                    )
                except AgentBillingError as exc:
                    last_error_code = exc.error_code
                    still_pending.append(entry)
                    continue

                raw_key = data.get("api_key").strip() if isinstance(data.get("api_key"), str) else ""
                if status == 200 and raw_key:
                    _record_in_flight_secret(raw_key)
                    if raw_key not in in_flight_secrets:
                        in_flight_secrets.append(raw_key)

                    raw_tier = data.get("tier")
                    raw_plan = data.get("plan")
                    tier = (
                        self._validate_slug_field(raw_tier, in_flight_secrets)
                        if raw_tier is not None
                        else self._validate_slug_field(str(entry.get("plan") or "paid"), in_flight_secrets)
                    )
                    plan = (
                        self._validate_slug_field(raw_plan, in_flight_secrets)
                        if raw_plan is not None
                        else self._validate_slug_field(str(entry.get("plan") or tier), in_flight_secrets)
                    )
                    raw_livemode = data.get("livemode")
                    if raw_livemode is not None and not isinstance(raw_livemode, bool):
                        raise AgentBillingError(
                            SAFE_ERROR_MESSAGES["malformed_upstream_response"],
                            status_code=502,
                            error_code="malformed_upstream_response",
                        )
                    livemode = raw_livemode if isinstance(raw_livemode, bool) else (not self.is_sandbox_api_key(raw_key))
                    mode = "live" if livemode and not self.is_sandbox_api_key(raw_key) else "sandbox"
                    quota_limit = self._validate_optional_nonneg_strict_int(data, "quota_limit")
                    quota_remaining_opt = self._validate_optional_nonneg_strict_int(data, "quota_remaining")
                    quota_remaining = quota_remaining_opt if quota_remaining_opt is not None else quota_limit

                    with self._vault_lock(cred_path) as (dir_fd, cred_name):
                        vault = self._read_vault_unlocked(dir_fd, cred_name)
                        self._upsert_key_record(
                            vault,
                            {
                                "key_id": self._key_id(raw_key),
                                "api_key": raw_key,
                                "tier": tier,
                                "plan": plan,
                                "mode": mode,
                                "issuer_origin": entry_origin,
                                "session_id": sid,
                                "quota_remaining_hint": quota_remaining,
                                "exhausted_at": None,
                                "activated_at": int(time.time()),
                            },
                        )
                        drop_pairs = set(terminal_pairs) | {(entry_origin, sid)}
                        vault["pending_checkouts"] = [
                            p
                            for p in vault.get("pending_checkouts") or []
                            if (p.get("issuer_origin"), p.get("session_id")) not in drop_pairs
                        ]
                        if mode == "live":
                            vault["api_url"] = entry_origin
                        self._write_vault_unlocked(dir_fd, cred_name, vault)

                    return self.redact_payload(
                        {
                            "status": "activated",
                            "session_id": sid,
                            "tier": tier,
                            "plan": plan,
                            "mode": mode,
                            "quota_limit": quota_limit,
                            "quota_remaining": quota_remaining,
                            "livemode": mode == "live",
                            "key_preview": self.mask_api_key(raw_key),
                            "credentials_path": str(cred_path),
                        },
                        in_flight_secrets,
                    )

                if status == 202:
                    still_pending.append(entry)
                    continue

                if status == 429:
                    saw_rate_limit = True
                    last_error_code = "rate_limit_exceeded"
                    ra = self._parse_retry_after(resp_headers) or int(interval)
                    last_retry_after = max(last_retry_after or 0, ra)
                    still_pending.append(entry)
                    still_pending.extend(candidates[idx + 1 :])
                    break

                code = self._extract_error_code(data, status)
                if code in TERMINAL_REDEEM_ERROR_CODES:
                    last_terminal_status = code
                    terminal_pairs.append((entry_origin, sid))
                    continue

                last_error_code = code
                still_pending.append(entry)

            remaining_count = self._prune_pending_sessions(cred_path, terminal_pairs) if terminal_pairs else len(still_pending)
            if not still_pending:
                return {
                    "status": last_terminal_status or "expired",
                    "pending_count": remaining_count,
                    "session_id": target_sid or candidates[0]["session_id"],
                }

            remaining_time = deadline - time.monotonic()
            if saw_rate_limit and (remaining_time <= 0 or (last_retry_after is not None and float(last_retry_after) > remaining_time)):
                return self.redact_payload(
                    {
                        "status": "rate_limited",
                        "retry_after_seconds": last_retry_after or 1,
                        "pending_count": len(still_pending),
                        "session_id": still_pending[0]["session_id"],
                        "plan": still_pending[0].get("plan"),
                        "message": SAFE_ERROR_MESSAGES["rate_limit_exceeded"],
                    },
                    in_flight_secrets,
                )
            if remaining_time <= 0 or (sweep_deadline is not None and (sweep_deadline - time.monotonic()) <= 0):
                res: Dict[str, Any] = {
                    "status": "pending_payment",
                    "pending_count": len(still_pending),
                    "session_id": still_pending[0]["session_id"],
                    "plan": still_pending[0].get("plan"),
                }
                if last_error_code:
                    res["last_error_code"] = last_error_code
                    res["last_error"] = SAFE_ERROR_MESSAGES.get(
                        last_error_code, "Temporary error verifying payment status."
                    )
                return self.redact_payload(res, in_flight_secrets)

            sleep_for = float(last_retry_after) if (saw_rate_limit and last_retry_after) else min(interval, remaining_time)
            time.sleep(max(0.01, sleep_for))

    def resolve_api_key(
        self,
        *,
        explicit_api_key: Optional[str] = None,
        explicit_api_url: Optional[str] = None,
        include_cloud: Optional[bool] = None,
        credentials_path: Optional[Path | str] = None,
        auto_redeem: bool = True,
    ) -> Tuple[Optional[str], Optional[str], Optional[str], Dict[str, Any]]:
        if include_cloud is False:
            return None, None, None, {"mode": "local_only", "auto_redeemed": False}

        cred_path = self.resolve_credentials_path(credentials_path)
        _validate_ancestors(cred_path.parent)
        if os.path.lexists(cred_path.parent):
            pst = os.lstat(cred_path.parent)
            if stat.S_ISLNK(pst.st_mode) or not stat.S_ISDIR(pst.st_mode):
                raise PermissionError(f"Credentials directory '{cred_path.parent}' must be a real directory, not a symlink.")

        vault = self._default_vault()
        if os.path.lexists(cred_path):
            vault = self.read_vault(cred_path)

        env_url_raw = (os.environ.get(self.env_url_name) or "").strip()
        ambient_origin = normalize_issuer_origin(env_url_raw or self.default_api_url)
        explicit_url_clean = (explicit_api_url or "").strip()
        explicit_url_raw = explicit_url_clean or env_url_raw
        raw_env_key = (os.environ.get(self.env_key_name) or "").strip() or None
        if explicit_url_raw:
            target_origin = normalize_issuer_origin(explicit_url_raw)
        else:
            vault_origin = self._resolve_target_issuer(None, vault)
            vault_has_active_or_pending = bool(
                self._select_ordered_keys(vault, vault_origin, mode="live", include_exhausted=False)
                or [p for p in vault.get("pending_checkouts") or [] if p.get("issuer_origin") == vault_origin]
            )
            if raw_env_key and vault_origin != ambient_origin and not vault_has_active_or_pending:
                target_origin = ambient_origin
            else:
                target_origin = vault_origin

        auto_redeemed_info: Optional[Dict[str, Any]] = None
        matching_pending = [p for p in vault.get("pending_checkouts") or [] if p.get("issuer_origin") == target_origin]
        if auto_redeem and matching_pending:
            try:
                res = self.redeem_pending_checkouts(
                    wait_seconds=0,
                    api_url=target_origin,
                    credentials_path=cred_path,
                    timeout=8.0,
                )
                if res.get("status") == "activated":
                    auto_redeemed_info = res
                vault = self.read_vault(cred_path)
            except PermissionError:
                raise
            except Exception:
                pass

        clean_explicit = (explicit_api_key or "").strip() or None
        # H3 residual: Unconditionally require target_origin == ambient_origin whenever considering env key!
        env_key = raw_env_key if target_origin == ambient_origin else None

        ordered_vault_live = self._select_ordered_keys(vault, target_origin, mode="live", include_exhausted=False)
        vault_primary_rec = ordered_vault_live[0] if ordered_vault_live else None
        vault_primary_key = vault_primary_rec["api_key"] if vault_primary_rec else None
        vault_primary_tier = vault_primary_rec.get("tier") if vault_primary_rec else None
        vault_secondary_key = ordered_vault_live[1]["api_key"] if len(ordered_vault_live) > 1 else None

        primary_key: Optional[str] = None
        fallback_key: Optional[str] = None
        source = "none"

        if clean_explicit:
            primary_key = clean_explicit
            source = "explicit"
            if vault_primary_key and vault_primary_key != clean_explicit:
                fallback_key = vault_primary_key
        elif env_key and self.is_trial_api_key(env_key) and vault_primary_key and self.is_paid_live_api_key(vault_primary_key, vault_primary_tier):
            primary_key = vault_primary_key
            fallback_key = vault_secondary_key or env_key
            source = "vault_paid_over_env_trial"
        elif env_key:
            primary_key = env_key
            source = "env"
            if vault_primary_key and vault_primary_key != env_key:
                fallback_key = vault_primary_key
        elif vault_primary_key:
            primary_key = vault_primary_key
            fallback_key = vault_secondary_key
            source = "vault"

        effective_url: Optional[str] = None
        if explicit_url_raw:
            effective_url = target_origin
        elif primary_key or include_cloud is True:
            effective_url = target_origin

        meta: Dict[str, Any] = {
            "mode": "cloud" if effective_url else "local_only",
            "key_source": source,
            "key_preview": self.mask_api_key(primary_key),
            "issuer_origin": effective_url,
            "auto_redeemed": bool(auto_redeemed_info),
        }
        if auto_redeemed_info:
            meta["auto_redeemed_checkout"] = {
                "session_id": auto_redeemed_info.get("session_id"),
                "tier": auto_redeemed_info.get("tier"),
                "plan": auto_redeemed_info.get("plan"),
                "key_preview": auto_redeemed_info.get("key_preview"),
            }
        return primary_key, fallback_key, effective_url, meta

    def get_billing_status(
        self,
        *,
        api_url: Optional[str] = None,
        reveal_key: bool = False,
        check_remote_quota: bool = True,
        credentials_path: Optional[Path | str] = None,
        timeout: float = 10.0,
    ) -> Dict[str, Any]:
        cred_path = self.resolve_credentials_path(credentials_path)
        primary_key, _fallback, resolved_url, meta = self.resolve_api_key(
            explicit_api_url=api_url,
            include_cloud=None,
            credentials_path=cred_path,
            auto_redeem=True,
        )
        vault = self.read_vault(cred_path)
        target_origin = resolved_url or self._resolve_target_issuer(api_url, vault)

        now_sec = int(time.time())
        if check_remote_quota:
            for rec in vault.get("keys") or []:
                if (
                    rec.get("issuer_origin") == target_origin
                    and self._is_subscription_record(rec)
                    and isinstance(rec.get("exhausted_until"), (int, float))
                    and now_sec < int(rec["exhausted_until"])
                ):
                    try:
                        rq_st, _rq_h, rq_data = self._http_json(
                            "GET",
                            f"{target_origin}{self.quota_endpoint}",
                            headers={"X-API-Key": rec["api_key"]},
                            timeout=timeout,
                        )
                        if rq_st == 200 and isinstance(rq_data, dict):
                            rem = int(rq_data["remaining"]) if isinstance(rq_data.get("remaining"), (int, float)) else 0
                            pe = int(rq_data["current_period_end"]) if isinstance(rq_data.get("current_period_end"), (int, float)) and int(rq_data["current_period_end"]) > 0 else None
                            if rem > 0:
                                self.clear_key_exhaustion(
                                    rec["api_key"],
                                    target_origin,
                                    quota_remaining=rem,
                                    current_period_end=pe,
                                    credentials_path=cred_path,
                                )
                                primary_key, _fallback, resolved_url, meta = self.resolve_api_key(
                                    explicit_api_url=api_url,
                                    include_cloud=None,
                                    credentials_path=cred_path,
                                    auto_redeem=False,
                                )
                                vault = self.read_vault(cred_path)
                    except Exception:
                        pass

        pending_summary = [
            {
                "session_id": p["session_id"],
                "plan": p["plan"],
                "mode": p.get("mode", "live"),
                "issuer_origin": p.get("issuer_origin"),
                "created_at": p["created_at"],
                "expires_at": p["expires_at"],
            }
            for p in vault.get("pending_checkouts") or []
            if p.get("issuer_origin") == target_origin
        ]
        stored_keys_summary = [
            {
                "key_id": k["key_id"],
                "tier": k.get("tier"),
                "plan": k.get("plan"),
                "mode": k.get("mode"),
                "is_renewable": self._is_subscription_record(k),
                "key_preview": self.mask_api_key(k.get("api_key")),
                "exhausted": self._is_key_currently_exhausted(k, now_sec),
                "exhausted_until": k.get("exhausted_until"),
            }
            for k in vault.get("keys") or []
            if k.get("issuer_origin") == target_origin
        ]

        out: Dict[str, Any] = {
            "configured": bool(primary_key),
            "key_source": meta.get("key_source", "none"),
            "tier": vault.get("tier") if meta.get("key_source") in ("vault", "vault_paid_over_env_trial") else None,
            "key_preview": self.mask_api_key(primary_key),
            "api_url": target_origin,
            "credentials_path": str(cred_path),
            "stored_keys_count": len(stored_keys_summary),
            "stored_keys": stored_keys_summary,
            "legacy_unbound_keys_count": len(vault.get("legacy_unbound_keys") or []),
            "pending_checkouts_count": len(pending_summary),
            "pending_checkouts": pending_summary,
            "auto_redeemed": meta.get("auto_redeemed", False),
        }
        if reveal_key and primary_key:
            out["api_key"] = primary_key

        if primary_key and check_remote_quota:
            try:
                q_status, _hdrs, q_data = self._http_json(
                    "GET",
                    f"{target_origin}{self.quota_endpoint}",
                    headers={"X-API-Key": primary_key},
                    timeout=timeout,
                )
                if q_status == 200 and isinstance(q_data, dict):
                    raw_tier = q_data.get("api_key_tier") or q_data.get("tier")
                    safe_tier = (
                        str(raw_tier).strip()
                        if isinstance(raw_tier, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", raw_tier.strip())
                        else "unknown"
                    )
                    runs_used = int(q_data["runs_used"]) if isinstance(q_data.get("runs_used"), (int, float)) else 0
                    limit = int(q_data["free_quota_limit"]) if isinstance(q_data.get("free_quota_limit"), (int, float)) else 0
                    remaining = int(q_data["remaining"]) if isinstance(q_data.get("remaining"), (int, float)) else max(0, limit - runs_used)
                    period_end = (
                        int(q_data["current_period_end"])
                        if isinstance(q_data.get("current_period_end"), (int, float)) and int(q_data["current_period_end"]) > 0
                        else None
                    )
                    out["quota"] = {
                        "api_key_tier": safe_tier,
                        "tier": safe_tier,
                        "is_renewable": bool(q_data.get("is_renewable", False)),
                        "current_period_end": period_end,
                        "runs_used": runs_used,
                        "free_quota_limit": limit,
                        "remaining": remaining,
                    }
                    if safe_tier != "unknown":
                        out["tier"] = safe_tier
                    if remaining > 0:
                        self.clear_key_exhaustion(
                            primary_key,
                            target_origin,
                            quota_remaining=remaining,
                            current_period_end=period_end,
                            credentials_path=cred_path,
                        )
                else:
                    code = self._extract_error_code(q_data, q_status)
                    out["quota_error"] = {
                        "status_code": q_status,
                        "error": code,
                        "message": SAFE_ERROR_MESSAGES.get(code, f"Quota lookup failed (HTTP {q_status})."),
                    }
            except AgentBillingError as exc:
                out["quota_error"] = {
                    "status_code": exc.status_code,
                    "error": exc.error_code,
                    "message": SAFE_ERROR_MESSAGES.get(exc.error_code, "Quota lookup failed."),
                }
        return out
