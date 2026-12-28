"""CreatorSignal MCP Server exposing 9 cross-silo intelligence, billing, and feedback tools."""

from __future__ import annotations

import json
import platform
import sys
from typing import Any, Dict, Literal, Optional, Sequence

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import StrictBool, StrictInt

from . import __version__
from .agent_billing_client import AgentBillingError
from .client import CreatorSignalApiError, CreatorSignalClient

mcp = FastMCP("creatorsignal-mcp")
# P2-4: Expose package version (__version__) in MCP initialize `serverInfo.version` instead of mcp SDK version.
mcp._mcp_server.version = __version__


def _make_client() -> CreatorSignalClient:
    """Instantiate client using trusted local env vars only (never LLM-controlled api_url)."""
    return CreatorSignalClient()


def _dumps(payload: Any) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _handle_error(exc: Exception, client: CreatorSignalClient) -> str:
    if isinstance(exc, CreatorSignalApiError):
        return _dumps(client.redact(exc.to_dict()))
    if isinstance(exc, AgentBillingError):
        return _dumps(
            client.redact(
                {
                    "status": "error",
                    "error": exc.error_code,
                    "status_code": exc.status_code,
                    "message": str(exc),
                    "retry_after_seconds": exc.retry_after,
                }
            )
        )
    return _dumps(
        client.redact(
            {
                "status": "error",
                "error": "unexpected_error",
                "message": "CreatorSignal tool failed unexpectedly.",
            }
        )
    )


@mcp.tool(
    title="Scan Creator Across Silos",
    annotations=ToolAnnotations(
        title="Scan Creator Across Silos",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=True,
    ),
)
def scan_creator_signal(
    handle: str,
    include_x: StrictBool = False,
    max_x_posts: Optional[StrictInt] = None,
    refresh: StrictBool = False,
) -> str:
    """Collect cross-silo public evidence for a creator across YouTube, Google News RSS, Hacker News, Podcasts, Wikipedia, and optional paid X discourse.

    Returns signal summary metadata, silo counts, polarity breakdown, and evidence URL references.
    Supports 60 free non-expiring trial credits and paid plans (starter_pack, growth_pack, creator_pro).
    Costs 0 credits for @MrBeast showcase or cached replays; 10 credits for standard scans (0 credits if empty or failed);
    150 credits for include_x=True on paid plans (10-100 X posts).
    """
    client = _make_client()
    if type(include_x) is not bool or type(refresh) is not bool:
        return _dumps({"status": "error", "error": "invalid_request", "message": "Boolean flags must be strict booleans."})
    if max_x_posts is not None and type(max_x_posts) is not int:
        return _dumps({"status": "error", "error": "invalid_request", "message": "max_x_posts must be an integer."})
    try:
        res = client.scan_signal(
            handle,
            target_type="creator",
            include_x=include_x,
            max_x_posts=max_x_posts,
            refresh=refresh,
        )
        return _dumps(res)
    except Exception as exc:
        return _handle_error(exc, client)


@mcp.tool(
    title="Scan Topic Across Silos",
    annotations=ToolAnnotations(
        title="Scan Topic Across Silos",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=True,
    ),
)
def scan_topic_signal(
    topic: str,
    include_x: StrictBool = False,
    max_x_posts: Optional[StrictInt] = None,
    refresh: StrictBool = False,
) -> str:
    """Collect cross-silo public evidence for a topic or trend across YouTube, Google News RSS, Hacker News, Podcasts, Wikipedia, and optional paid X discourse.

    Returns signal summary metadata, silo counts, polarity breakdown, and evidence URL references.
    Costs 10 credits for standard scans (0 credits if empty, failed, or cached); 150 credits for include_x=True on paid plans (10-100 X posts).
    """
    client = _make_client()
    if type(include_x) is not bool or type(refresh) is not bool:
        return _dumps({"status": "error", "error": "invalid_request", "message": "Boolean flags must be strict booleans."})
    if max_x_posts is not None and type(max_x_posts) is not int:
        return _dumps({"status": "error", "error": "invalid_request", "message": "max_x_posts must be an integer."})
    try:
        res = client.scan_signal(
            topic,
            target_type="topic",
            include_x=include_x,
            max_x_posts=max_x_posts,
            refresh=refresh,
        )
        return _dumps(res)
    except Exception as exc:
        return _handle_error(exc, client)


@mcp.tool(
    title="Get Signal Primary Evidence",
    annotations=ToolAnnotations(
        title="Get Signal Primary Evidence",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
)
def get_signal_evidence(signal_id: str) -> str:
    """Return verified primary-URL excerpts, source IDs, purity flags, and independent corroboration counts for a signal_id (0 credits)."""
    client = _make_client()
    try:
        return _dumps(client.get_evidence(signal_id))
    except Exception as exc:
        return _handle_error(exc, client)


@mcp.tool(
    title="Generate Deep Strategic Brief",
    annotations=ToolAnnotations(
        title="Generate Deep Strategic Brief",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=True,
    ),
)
def generate_signal_brief(signal_id: str) -> str:
    """Synthesize a cited cross-platform sponsor-fit, audience buying-intent, and retention brief written by Google Gemini AI models operated by Google using real YouTube, podcast, and X evidence for a stored signal_id (40 credits; 0 credits for showcase or cached replay).

    Returns audience_demand and production_fit sponsor cards, peer and comment gaps, reputation polarity summary,
    and cited next-video hooks grounded in stored primary evidence IDs with inline evidence_urls.
    """
    client = _make_client()
    try:
        return _dumps(client.generate_brief(signal_id))
    except Exception as exc:
        return _handle_error(exc, client)


@mcp.tool(
    title="Claim 60-Credit Free Trial Key",
    annotations=ToolAnnotations(
        title="Claim 60-Credit Free Trial Key",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=True,
    ),
)
def claim_free_trial(owner: str = "mcp-agent") -> str:
    """Issue a 60-credit non-expiring salted-IP free trial key (cs_trial_*) and store it in ~/.creatorsignal/credentials.json (0 credits)."""
    client = _make_client()
    try:
        return _dumps(client.claim_free_trial(owner=owner))
    except Exception as exc:
        return _handle_error(exc, client)


@mcp.tool(
    title="Create Stripe Credit Checkout Link",
    annotations=ToolAnnotations(
        title="Create Stripe Credit Checkout Link",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=True,
    ),
)
def create_payment_link(
    plan: Literal["starter_pack", "growth_pack", "creator_pro"] = "starter_pack",
    open_browser: StrictBool = True,
    wait_seconds: StrictInt = 90,
) -> str:
    """Create a Stripe Checkout link for starter_pack ($9 / 400 non-expiring credits, default), growth_pack ($29 / 1,500 non-expiring credits), or creator_pro ($39/mo / 3,000 credits/mo) (0 credits).

    When open_browser=True on a local desktop, opens Stripe Checkout and polls for activation; returns the checkout URL immediately in headless/CI/SSH environments.
    """
    client = _make_client()
    if type(open_browser) is not bool:
        return _dumps({"status": "error", "error": "invalid_request", "message": "open_browser must be a strict boolean."})
    if type(wait_seconds) is not int:
        return _dumps({"status": "error", "error": "invalid_request", "message": "wait_seconds must be a strict integer."})
    try:
        res = client.create_payment_link(
            plan=plan,
            open_browser=open_browser,
            wait_seconds=wait_seconds,
            wait_only_if_browser_opened=True,
        )
        return _dumps(res)
    except Exception as exc:
        return _handle_error(exc, client)


@mcp.tool(
    title="Activate Paid Key from Checkout",
    annotations=ToolAnnotations(
        title="Activate Paid Key from Checkout",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=True,
    ),
)
def activate_paid_key(
    session_id: Optional[str] = None,
    wait_seconds: StrictInt = 30,
) -> str:
    """Redeem a pending Stripe Checkout session into ~/.creatorsignal/credentials.json and return masked key metadata (0 credits)."""
    client = _make_client()
    if type(wait_seconds) is not int:
        return _dumps({"status": "error", "error": "invalid_request", "message": "wait_seconds must be a strict integer."})
    try:
        return _dumps(client.activate_paid_key(session_id=session_id, wait_seconds=wait_seconds))
    except Exception as exc:
        return _handle_error(exc, client)


@mcp.tool(
    title="Get Billing Status and Credit Balance",
    annotations=ToolAnnotations(
        title="Get Billing Status and Credit Balance",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    ),
)
def get_billing_status(check_remote_quota: StrictBool = True) -> str:
    """Return active tier, masked API key preview, pending checkouts, and remaining credit balance (0 credits)."""
    client = _make_client()
    if type(check_remote_quota) is not bool:
        return _dumps({"status": "error", "error": "invalid_request", "message": "check_remote_quota must be a strict boolean."})
    try:
        return _dumps(client.get_billing_status(check_remote_quota=check_remote_quota))
    except Exception as exc:
        return _handle_error(exc, client)


@mcp.tool(
    title="Submit Product Feedback or Error Report",
    annotations=ToolAnnotations(
        title="Submit Product Feedback or Error Report",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    ),
)
def submit_feedback(
    message: str,
    kind: Literal["bug", "ux", "feature", "praise", "error_report"] = "bug",
    author_alias: Optional[str] = None,
    context: Optional[Dict[str, Any]] = None,
    idempotency_key: Optional[str] = None,
) -> str:
    """Submits user-requested product feedback, UX notes, feature requests, or sanitized error diagnostics to the CreatorSignal engineering inbox. Free ($0, 0 credits); emails, phone numbers, and API keys are automatically redacted."""
    client = _make_client()
    merged_ctx: Dict[str, Any] = {}
    if isinstance(context, dict):
        merged_ctx.update(context)
    elif context is not None:
        return _dumps({"status": "error", "error": "invalid_context", "message": "context must be a JSON object."})
    if "os" not in merged_ctx and len(merged_ctx) < 19:
        merged_ctx["os"] = platform.system()
    if "arch" not in merged_ctx and len(merged_ctx) < 20:
        merged_ctx["arch"] = platform.machine()
    try:
        return _dumps(
            client.submit_feedback(
                message=message,
                kind=kind,
                surface="mcp",
                author_alias=author_alias,
                context=merged_ctx,
                idempotency_key=idempotency_key,
            )
        )
    except Exception as exc:
        return _handle_error(exc, client)


def run_mcp_server() -> None:  # pragma: no cover
    if sys.stdin.isatty():
        print(
            "creatorsignal-mcp is a stdio MCP server awaiting JSON-RPC on stdin.\n"
            "For interactive CLI usage, run: creatorsignal --help (Press Ctrl+C to exit).",
            file=sys.stderr,
            flush=True,
        )
    mcp.run()


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Direct entrypoint for `creatorsignal-mcp` (bare launch, `mcp`, `--version`, or CLI delegation)."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args == ["mcp"]:
        run_mcp_server()
        return 0
    if args in (["--version"], ["-V"]):
        print(f"creatorsignal-mcp {__version__}")
        return 0
    from .cli import main as cli_main

    return cli_main(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
