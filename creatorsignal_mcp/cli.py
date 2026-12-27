"""Thin CLI surface for CreatorSignal B2A (creatorsignal signal|evidence|brief|billing|mcp)."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Optional, Sequence

from . import __version__
from .agent_billing_client import AgentBillingError
from .client import CreatorSignalApiError, CreatorSignalClient, VALID_PLANS


def _emit(data: Any, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    if isinstance(data, dict):
        if "signal_id" in data and "evidence" in data:
            print(f"[CreatorSignal Evidence] signal={data['signal_id']} target={data.get('target')} count={data.get('evidence_count')}")
            for item in data.get("evidence", [])[:10]:
                print(f"  - [{item.get('evidence_id')}] ({item.get('platform')}) {item.get('title', '')[:90]} -> {item.get('url')}")
            return
        if "signal_id" in data and "brief" in data and "source_tier" not in data:
            brief = data["brief"] or {}
            print(f"[CreatorSignal Brief] signal={data['signal_id']} engine={brief.get('engine')} credits={data.get('credits_charged')}")
            for card in brief.get("sponsor_opportunities", []):
                print(f"  * [{card.get('fit_type')}] {card.get('brand_or_category')} ({card.get('confidence')}): {card.get('rationale', '')[:120]}")
            return
        if "signal_id" in data:
            pol = data.get("reputation_polarity") or {}
            scan_c = data.get("scan_credits_charged", data.get("credits_charged", 0))
            brief_c = data.get("brief_credits_charged", 0)
            total_c = data.get("total_credits_charged", scan_c + brief_c)
            cost_str = (
                f"credits={total_c} (scan={scan_c}, brief={brief_c}{', refund_unconfirmed=True' if data.get('refund_unconfirmed') else ''})"
                if brief_c or "brief_error" in data
                else f"credits={scan_c}"
            )
            print(
                f"[CreatorSignal] id={data['signal_id']} target={data.get('target')} "
                f"tier={data.get('source_tier')} {cost_str} "
                f"evidence={data.get('evidence_count')} sources={data.get('independent_sources_count')} "
                f"polarity=+{pol.get('positive', 0)}/~{pol.get('neutral', 0)}/-{pol.get('negative', 0)}"
            )
            for h in data.get("top_highlights", []):
                print(f"  - {h}")
            if isinstance(data.get("brief"), dict):
                print(f"  [Brief] engine={data['brief'].get('engine')} sponsors={len(data['brief'].get('sponsor_opportunities') or [])}")
            if isinstance(data.get("brief_error"), dict):
                print(
                    f"  [Brief Partial Error] signal_id={data['signal_id']} preserved: {data['brief_error'].get('message')}",
                    file=sys.stderr,
                )
            return
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _cmd_signal(args: argparse.Namespace) -> int:
    client = CreatorSignalClient(api_url=args.api_url)
    res = client.scan_signal(
        args.target,
        target_type=args.target_type,
        include_x=args.include_x,
        max_x_posts=args.max_x_posts,
        refresh=args.refresh,
        with_brief=args.brief,
    )
    _emit(res, as_json=args.json)
    return 0


def _cmd_evidence(args: argparse.Namespace) -> int:
    client = CreatorSignalClient(api_url=args.api_url)
    res = client.get_evidence(args.signal_id)
    _emit(res, as_json=args.json)
    return 0


def _cmd_brief(args: argparse.Namespace) -> int:
    client = CreatorSignalClient(api_url=args.api_url)
    res = client.generate_brief(args.signal_id)
    _emit(res, as_json=args.json)
    return 0


def _cmd_billing(args: argparse.Namespace) -> int:
    client = CreatorSignalClient(api_url=args.api_url)
    action = args.billing_action
    if action == "status":
        res = client.get_billing_status(check_remote_quota=not args.offline)
    elif action == "trial":
        res = client.claim_free_trial(owner=args.owner, force=args.force)
    elif action == "checkout":
        res = client.create_payment_link(
            plan=args.plan,
            open_browser=not args.no_open,
            wait_seconds=args.wait_seconds,
            sandbox=args.sandbox,
        )
    elif action == "activate":
        res = client.activate_paid_key(session_id=args.session_id, wait_seconds=args.wait_seconds)
    else:
        raise CreatorSignalApiError(f"Unknown billing action: {action}", status_code=400, error_code="invalid_request")
    _emit(res, as_json=True if args.json else False)
    return 0


def _cmd_mcp(_args: argparse.Namespace) -> int:
    from .mcp_server import run_mcp_server

    run_mcp_server()
    return 0


def register_b2a_subcommands(sub: argparse._SubParsersAction) -> None:
    """Attach B2A CLI commands (`signal`, `evidence`, `brief`, `billing`, `mcp`) to any parent ArgumentParser."""
    p_sig = sub.add_parser("signal", help="Run a cross-silo creator or topic signal scan via CreatorSignal B2A API")
    p_sig.add_argument("target", help="Creator handle (e.g. @MrBeast) or topic (e.g. 'AI coding agents')")
    p_sig.add_argument("--type", dest="target_type", choices=["creator", "topic"], default=None, help="Explicit target type")
    p_sig.add_argument("--include-x", action="store_true", help="Include bounded live X discourse merge (paid plans starter_pack/growth_pack/creator_pro only, 150 credits, 10-100 posts)")
    p_sig.add_argument("--max-x-posts", type=int, default=None, help="Requested X posts (10-100)")
    p_sig.add_argument("--brief", action="store_true", help="Also generate Stage-2 gemini-4-neon structured brief (+40 credits)")
    p_sig.add_argument("--refresh", action="store_true", help="Bypass cached snapshot/showcase replay")
    p_sig.add_argument("--api-url", default=None, help="Optional CreatorSignal API target URL override")
    p_sig.add_argument("--json", action="store_true", help="Emit JSON output")
    p_sig.set_defaults(func=_cmd_signal)

    p_ev = sub.add_parser("evidence", help="Fetch verified primary-URL evidence & purity flags for a signal ID (0 credits)")
    p_ev.add_argument("signal_id", help="Signal ID (e.g. showcase_mrbeast or sig_...)")
    p_ev.add_argument("--api-url", default=None, help="Optional CreatorSignal API target URL override")
    p_ev.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ev.set_defaults(func=_cmd_evidence)

    p_br = sub.add_parser("brief", help="Generate Stage-2 gemini-4-neon evidence-grounded brief for a signal ID (40 credits)")
    p_br.add_argument("signal_id", help="Signal ID")
    p_br.add_argument("--api-url", default=None, help="Optional CreatorSignal API target URL override")
    p_br.add_argument("--json", action="store_true", help="Emit JSON output")
    p_br.set_defaults(func=_cmd_brief)

    p_bill = sub.add_parser("billing", help="Manage CreatorSignal trial keys, Stripe Checkout, activation, and credit status")
    p_bill.add_argument("--api-url", default=None, help="Optional CreatorSignal API target URL override")
    p_bill.add_argument("--json", action="store_true", help="Emit JSON output")
    bill_sub = p_bill.add_subparsers(dest="billing_action", required=True)

    p_bstatus = bill_sub.add_parser("status", help="Inspect active tier, masked key, pending checkouts, and credit balance")
    p_bstatus.add_argument("--offline", action="store_true", help="Inspect local vault only without calling remote quota endpoint")
    p_bstatus.set_defaults(func=_cmd_billing)

    p_btrial = bill_sub.add_parser("trial", help="Mint a 60-credit non-expiring trial key into ~/.creatorsignal/credentials.json")
    p_btrial.add_argument("--owner", default="cli-user", help="Owner label for trial key")
    p_btrial.add_argument("--force", action="store_true", help="Mint trial even if a paid key exists locally")
    p_btrial.set_defaults(func=_cmd_billing)

    p_bcheckout = bill_sub.add_parser("checkout", help="Start zero-copy-paste Stripe Checkout for starter_pack ($9 default), growth_pack ($29), or creator_pro ($39/mo)")
    p_bcheckout.add_argument("plan", nargs="?", default="starter_pack", choices=list(VALID_PLANS), help="Plan ID (default: starter_pack)")
    p_bcheckout.add_argument("--no-open", action="store_true", help="Print checkout URL without opening local browser")
    p_bcheckout.add_argument("--wait-seconds", type=int, default=90, help="Seconds to poll for same-turn activation")
    p_bcheckout.add_argument("--sandbox", action="store_true", help="Use sandbox checkout on sandbox-configured server")
    p_bcheckout.set_defaults(func=_cmd_billing)

    p_bact = bill_sub.add_parser("activate", help="Redeem any pending Stripe Checkout session into local vault")
    p_bact.add_argument("--session-id", default=None, help="Optional specific Stripe session_id to redeem")
    p_bact.add_argument("--wait-seconds", type=int, default=30, help="Seconds to wait for Stripe confirmation")
    p_bact.set_defaults(func=_cmd_billing)

    p_mcp = sub.add_parser("mcp", help="Run the CreatorSignal MCP server over stdio")
    p_mcp.set_defaults(func=_cmd_mcp)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="creatorsignal",
        description="CreatorSignal B2A Cross-Silo Creator & Topic Intelligence CLI",
    )
    parser.add_argument("--version", action="version", version=f"creatorsignal-mcp {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    register_b2a_subcommands(sub)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (CreatorSignalApiError, AgentBillingError) as exc:
        # P2-14: Recursively scrub ALL error fields against active/in-flight/vault secrets before stderr output
        scrubber = CreatorSignalClient()
        raw_payload = (
            exc.to_dict()
            if isinstance(exc, CreatorSignalApiError)
            else {
                "status": "error",
                "error": exc.error_code,
                "status_code": exc.status_code,
                "message": str(exc),
            }
        )
        safe_payload = scrubber.redact(raw_payload)
        print(json.dumps(safe_payload, indent=2, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
