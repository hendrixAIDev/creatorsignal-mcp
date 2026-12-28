"""Thin CLI surface for CreatorSignal B2A (creatorsignal signal|evidence|brief|billing|feedback|skills|mcp)."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from . import __version__
from .agent_billing_client import AgentBillingError
from .client import (
    CreatorSignalApiError,
    CreatorSignalClient,
    DEFAULT_PLAN,
    TRIAL_429_RECOVERY_HINT,
    VALID_FEEDBACK_KINDS,
    VALID_PLANS,
)

BUNDLED_SKILLS = (
    "creator-sponsor-intel",
    "comment-gap-ideation",
    "topic-radar",
    "brand-sentiment-audit",
)

UPGRADEABLE_402_ERRORS = frozenset(
    {
        "payment_required",
        "trial_x_forbidden",
        "trial_x_brief_forbidden",
        "quota_exceeded",
        "insufficient_credits",
    }
)

CLI_UPGRADE_HINT = (
    "Upgrade via CLI: `creatorsignal billing checkout starter_pack` ($9 for 400 non-expiring credits, default), "
    "`creatorsignal billing checkout growth_pack` ($29 for 1,500 non-expiring credits), or "
    "`creatorsignal billing checkout creator_pro` ($39/mo for 3,000 monthly credits) — "
    "or re-run with `--auto-upgrade` for zero-copy-paste checkout and same-turn auto-resume."
)


def _cli_ize_upgrade_hint(raw_hint: Optional[str]) -> Optional[str]:
    """Rewrite MCP-phrased upgrade hints into CLI-native checkout commands when invoked via CLI."""
    if not raw_hint:
        return None
    if "create_payment_link" in raw_hint or "MCP tool" in raw_hint:
        return CLI_UPGRADE_HINT
    return raw_hint


def _format_urls(urls: Any, ev_ids: Any) -> str:
    url_list = [str(u) for u in urls if isinstance(u, str) and u.strip()] if isinstance(urls, list) else []
    id_list = [str(i) for i in ev_ids if isinstance(i, str) and i.strip()] if isinstance(ev_ids, list) else []
    parts: List[str] = []
    if url_list:
        parts.append("Proof: " + " | ".join(url_list))
    elif id_list:
        parts.append("Evidence IDs: " + ", ".join(id_list))
    return " ".join(parts)


def _emit_brief_sections(brief: Dict[str, Any]) -> None:
    """Render all 4 Stage-2 Deep Brief sections in full with clickable primary evidence URLs."""
    # 1) Reputation & Polarity Summary
    rep = brief.get("reputation_polarity_summary")
    if isinstance(rep, dict):
        print(f"\n## Reputation & Polarity Summary (stance: {rep.get('overall_stance', 'mixed')})")
        trust = rep.get("trust_drivers") or []
        if trust:
            print("  Trust Drivers:")
            for item in trust:
                proof = _format_urls(item.get("evidence_urls"), item.get("evidence_ids"))
                print(f"    + {item.get('theme', '')}: {item.get('summary', '')}")
                if proof:
                    print(f"      {proof}")
        risks = rep.get("risk_polarities") or []
        if risks:
            print("  Risk Polarities:")
            for item in risks:
                proof = _format_urls(item.get("evidence_urls"), item.get("evidence_ids"))
                print(f"    ! {item.get('theme', '')}: {item.get('summary', '')}")
                if proof:
                    print(f"      {proof}")

    # 2) Sponsor Opportunities
    sponsors = brief.get("sponsor_opportunities") or []
    print(f"\n## Sponsor Opportunities ({len(sponsors)})")
    for card in sponsors:
        proof = _format_urls(card.get("evidence_urls"), card.get("evidence_ids"))
        print(f"  * [{card.get('fit_type')}] {card.get('brand_or_category')} (confidence: {card.get('confidence')})")
        print(f"    Rationale: {card.get('rationale', '')}")
        if card.get("pitch_angle"):
            print(f"    Pitch Angle: {card.get('pitch_angle')}")
        if proof:
            print(f"    {proof}")

    # 3) Peer & Comment Gaps
    gaps = brief.get("peer_and_comment_gaps") or []
    print(f"\n## Peer & Comment Gaps ({len(gaps)})")
    for gap in gaps:
        proof = _format_urls(gap.get("evidence_urls"), gap.get("evidence_ids"))
        print(f"  * {gap.get('gap_title', '')}")
        print(f"    Friction: {gap.get('audience_friction', '')}")
        print(f"    Opportunity: {gap.get('opportunity', '')}")
        if proof:
            print(f"    {proof}")

    # 4) Cited Next-Video Hooks
    hooks = brief.get("cited_next_video_hooks") or []
    print(f"\n## Cited Next-Video Hooks ({len(hooks)})")
    for hook in hooks:
        proof = _format_urls(hook.get("evidence_urls"), hook.get("evidence_ids"))
        print(f"  * {hook.get('hook_title', '')}")
        print(f"    Angle: {hook.get('angle', '')}")
        if hook.get("why_now"):
            print(f"    Why Now: {hook.get('why_now')}")
        if proof:
            print(f"    {proof}")


def _format_remaining_credits(data: Dict[str, Any]) -> str:
    quota = data.get("quota") if isinstance(data.get("quota"), dict) else None
    if not quota:
        return ""
    rem = quota.get("credits_remaining", quota.get("remaining"))
    lim = quota.get("credits_limit", quota.get("quota_limit"))
    if isinstance(rem, int) and isinstance(lim, int):
        return f" remaining={rem}/{lim}"
    if isinstance(rem, int):
        return f" remaining={rem}"
    return ""


def _emit(data: Any, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    if isinstance(data, dict):
        if "signal_id" in data and "evidence" in data:
            print(
                f"[CreatorSignal Evidence] signal={data['signal_id']} target={data.get('target')} "
                f"count={data.get('evidence_count')} silos={data.get('independent_silos_count', '-')}"
            )
            for item in data.get("evidence", [])[:15]:
                print(
                    f"  - [{item.get('evidence_id')}] ({item.get('platform')}) "
                    f"{item.get('title', '')[:90]} -> {item.get('url')}"
                )
            return
        if "signal_id" in data and "brief" in data and "source_tier" not in data:
            brief = data["brief"] or {}
            rem_part = _format_remaining_credits(data)
            print(
                f"[CreatorSignal Brief] signal={data['signal_id']} target={data.get('target', '')} "
                f"engine={brief.get('engine')} credits={data.get('credits_charged')}{rem_part}"
            )
            if isinstance(brief, dict):
                _emit_brief_sections(brief)
            return
        if "signal_id" in data:
            pol = data.get("reputation_polarity") or {}
            scan_c = data.get("scan_credits_charged", data.get("credits_charged", 0))
            brief_c = data.get("brief_credits_charged", 0)
            total_c = data.get("total_credits_charged", scan_c + (brief_c or 0))
            cost_str = (
                f"credits={total_c} (scan={scan_c}, brief={brief_c}"
                f"{', refund_unconfirmed=True' if data.get('refund_unconfirmed') else ''})"
                if brief_c or "brief_error" in data or data.get("credit_settlement_unknown")
                else f"credits={scan_c}"
            )
            silos = data.get("independent_silos_count")
            silo_part = f" silos={silos}" if silos is not None else ""
            rem_part = _format_remaining_credits(data)
            print(
                f"[CreatorSignal] id={data['signal_id']} target={data.get('target')} "
                f"tier={data.get('source_tier')} {cost_str}{rem_part} "
                f"evidence={data.get('evidence_count')} sources={data.get('independent_sources_count')}{silo_part} "
                f"polarity=+{pol.get('positive', 0)}/~{pol.get('neutral', 0)}/-{pol.get('negative', 0)}"
            )
            for h in data.get("top_highlights", []):
                print(f"  - {h}")
            if isinstance(data.get("brief"), dict):
                _emit_brief_sections(data["brief"])
            if isinstance(data.get("brief_error"), dict):
                print(
                    f"  [Brief Partial Error] signal_id={data['signal_id']} preserved: {data['brief_error'].get('message')}",
                    file=sys.stderr,
                )
            return
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _locate_bundled_skills_dir() -> Path:
    pkg_dir = Path(__file__).resolve().parent
    candidates = [
        pkg_dir / "skills",
        pkg_dir.parent / "skills",
    ]
    for cand in candidates:
        if cand.is_dir() and all((cand / name / "SKILL.md").is_file() for name in BUNDLED_SKILLS):
            return cand
    raise CreatorSignalApiError(
        "Bundled CreatorSignal skills directory could not be located in this installation.",
        status_code=500,
        error_code="internal_error",
    )


def _is_interactive_tty() -> bool:
    if (os.environ.get("CI") or "").strip().lower() in ("1", "true", "yes"):
        return False
    if (os.environ.get("PYTEST_CURRENT_TEST") or "").strip():
        return False
    return bool(sys.stdin.isatty() and sys.stderr.isatty())


def _select_plan_for_auto_upgrade(args: argparse.Namespace, error_message: str) -> Optional[str]:
    """Return a user-consented plan for zero-copy-paste checkout + same-turn auto-resume, or None."""
    if getattr(args, "auto_upgrade", False):
        plan = str(getattr(args, "upgrade_plan", DEFAULT_PLAN) or DEFAULT_PLAN)
        return plan if plan in VALID_PLANS else DEFAULT_PLAN

    # Never pop unsolicited Stripe Checkout in --json, CI, or non-interactive pipes
    if getattr(args, "json", False) or not _is_interactive_tty():
        return None

    print(f"\n[CreatorSignal 402] {error_message}", file=sys.stderr, flush=True)
    print(
        "Upgrade now & auto-resume this exact command in the same turn?\n"
        "  [1] Starter Pack — $9 one-time (400 non-expiring credits, default)\n"
        "  [2] Growth Pack  — $29 one-time (1,500 non-expiring credits)\n"
        "  [3] Creator Pro  — $39/mo (3,000 monthly credits)\n"
        "  [N] Cancel",
        file=sys.stderr,
        flush=True,
    )
    try:
        sys.stderr.write("Choose [1/2/3/N]: ")
        sys.stderr.flush()
        choice = sys.stdin.readline().strip().lower()
    except (EOFError, KeyboardInterrupt):
        return None
    if choice in ("1", "y", "yes", "starter", "starter_pack"):
        return "starter_pack"
    if choice in ("2", "growth", "growth_pack"):
        return "growth_pack"
    if choice in ("3", "pro", "creator_pro"):
        return "creator_pro"
    return None


def _resolve_wait_seconds(args: argparse.Namespace) -> int:
    """P2-4: Preserve explicit `--wait-seconds 0` instead of treating 0 as falsy."""
    raw = getattr(args, "wait_seconds", None)
    return 90 if raw is None else int(raw)


def _run_checkout_for_same_turn_resume(
    client: CreatorSignalClient,
    plan: str,
    *,
    wait_seconds: int = 90,
    quiet: bool = False,
) -> Optional[Dict[str, Any]]:
    if not quiet:
        print(
            f"Opening Stripe Checkout for {plan} and polling for instant activation (up to {wait_seconds}s)...",
            file=sys.stderr,
            flush=True,
        )
    res = client.create_payment_link(
        plan=plan,
        open_browser=True,
        wait_seconds=wait_seconds,
        wait_only_if_browser_opened=True,
    )
    if res.get("status") == "activated":
        if not quiet:
            print(
                f"Payment confirmed ({res.get('tier')}, {res.get('key_preview')}) — resuming your command automatically...",
                file=sys.stderr,
                flush=True,
            )
        return res
    # Always print checkout_url notice to stderr (including in --json mode, keeping stdout pure JSON!)
    if res.get("checkout_url"):
        print(
            f"Complete Stripe Checkout in your browser: {res['checkout_url']}\n"
            f"Then run `creatorsignal billing activate` or re-run your command.",
            file=sys.stderr,
            flush=True,
        )
    return None


def _cmd_signal(args: argparse.Namespace) -> int:
    client = CreatorSignalClient(api_url=args.api_url)
    if args.brief and not args.json:
        print("Generating Stage-2 AI Deep Brief (typically 10-25s)...", file=sys.stderr, flush=True)
    try:
        res = client.scan_signal(
            args.target,
            target_type=args.target_type,
            include_x=args.include_x,
            max_x_posts=args.max_x_posts,
            refresh=args.refresh,
            with_brief=args.brief,
        )
    except CreatorSignalApiError as exc:
        if exc.status_code == 402 and exc.error_code in UPGRADEABLE_402_ERRORS:
            chosen_plan = _select_plan_for_auto_upgrade(args, str(exc))
            if chosen_plan:
                activated = _run_checkout_for_same_turn_resume(
                    client,
                    chosen_plan,
                    wait_seconds=_resolve_wait_seconds(args),
                    quiet=bool(args.json),
                )
                if activated:
                    res = client.scan_signal(
                        args.target,
                        target_type=args.target_type,
                        include_x=args.include_x,
                        max_x_posts=args.max_x_posts,
                        refresh=args.refresh,
                        with_brief=args.brief,
                    )
                    res["auto_upgraded"] = True
                    res["auto_upgraded_tier"] = activated.get("tier")
                else:
                    raise
            else:
                raise
        else:
            raise

    # Zero-recompute state preservation: if Stage-1 scan succeeded and ONLY Stage-2 brief hit 402,
    # auto-upgrade and resume ONLY `generate_brief(signal_id)` without re-running or re-charging Stage 1!
    brief_err = res.get("brief_error") if isinstance(res, dict) else None
    if (
        isinstance(brief_err, dict)
        and brief_err.get("status_code") == 402
        and brief_err.get("error") in UPGRADEABLE_402_ERRORS
        and isinstance(res.get("signal_id"), str)
    ):
        chosen_plan = _select_plan_for_auto_upgrade(args, str(brief_err.get("message") or "Insufficient credits for Deep Brief."))
        if chosen_plan:
            activated = _run_checkout_for_same_turn_resume(
                client,
                chosen_plan,
                wait_seconds=int(getattr(args, "wait_seconds", 90) or 90),
                quiet=bool(args.json),
            )
            if activated:
                brief_res = client.generate_brief(res["signal_id"])
                res.pop("brief_error", None)
                res["brief"] = brief_res.get("brief")
                b_cost = int(brief_res.get("credits_charged") or 0)
                s_cost = int(res.get("scan_credits_charged") or 0)
                res["brief_credits_charged"] = b_cost
                res["total_credits_charged"] = s_cost + b_cost
                if "quota" in brief_res:
                    res["quota"] = brief_res["quota"]
                res["auto_upgraded"] = True
                res["auto_upgraded_tier"] = activated.get("tier")

    _emit(res, as_json=args.json)
    return 0


def _cmd_evidence(args: argparse.Namespace) -> int:
    client = CreatorSignalClient(api_url=args.api_url)
    res = client.get_evidence(args.signal_id)
    _emit(res, as_json=args.json)
    return 0


def _cmd_brief(args: argparse.Namespace) -> int:
    client = CreatorSignalClient(api_url=args.api_url)
    if not args.json:
        print("Generating Stage-2 AI Deep Brief (typically 10-25s)...", file=sys.stderr, flush=True)
    try:
        res = client.generate_brief(args.signal_id)
    except CreatorSignalApiError as exc:
        if exc.status_code == 402 and exc.error_code in UPGRADEABLE_402_ERRORS:
            chosen_plan = _select_plan_for_auto_upgrade(args, str(exc))
            if chosen_plan:
                activated = _run_checkout_for_same_turn_resume(
                    client,
                    chosen_plan,
                    wait_seconds=_resolve_wait_seconds(args),
                    quiet=bool(args.json),
                )
                if activated:
                    res = client.generate_brief(args.signal_id)
                    res["auto_upgraded"] = True
                    res["auto_upgraded_tier"] = activated.get("tier")
                else:
                    raise
            else:
                raise
        else:
            raise
    _emit(res, as_json=args.json)
    return 0


def _cmd_billing(args: argparse.Namespace) -> int:
    client = CreatorSignalClient(api_url=args.api_url)
    action = args.billing_action
    if action == "status":
        res = client.get_billing_status(check_remote_quota=not args.offline)
    elif action == "trial":
        res = client.claim_free_trial(owner=args.owner, force=args.force)
        if isinstance(res, dict) and (
            res.get("status") == "trial_already_issued" or res.get("error") == "trial_key_already_issued"
        ):
            res = dict(res)
            res["recovery_hint"] = TRIAL_429_RECOVERY_HINT
            res["upgrade_hint"] = CLI_UPGRADE_HINT
            _emit(res, as_json=True)
            return 1
    elif action in ("set-key", "login"):
        if args.stdin or args.api_key == "-":
            raw_key = sys.stdin.readline().strip()
        elif args.api_key:
            raw_key = args.api_key.strip()
        elif not sys.stdin.isatty():
            raw_key = sys.stdin.readline().strip()
        else:
            raw_key = getpass.getpass("CreatorSignal API key: ").strip()
        if not raw_key:
            raise CreatorSignalApiError(
                "No API key provided. Pass <api_key>, pipe via --stdin, or enter it at the prompt.",
                status_code=400,
                error_code="invalid_request",
            )
        res = client.save_api_key(raw_key, verify_remote=not args.offline)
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


def _cmd_skills(args: argparse.Namespace) -> int:
    if args.skills_action != "install":
        raise CreatorSignalApiError(
            f"Unknown skills action: {args.skills_action}", status_code=400, error_code="invalid_request"
        )
    src_root = _locate_bundled_skills_dir()
    target_root = Path(args.target).expanduser().resolve()
    target_root.mkdir(parents=True, exist_ok=True)

    installed: List[Dict[str, str]] = []
    for name in BUNDLED_SKILLS:
        src_dir = src_root / name
        dst_dir = target_root / name
        dst_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_dir / "SKILL.md", dst_dir / "SKILL.md")
        installed.append({"name": name, "path": str(dst_dir / "SKILL.md")})

    payload = {
        "status": "installed",
        "target_dir": str(target_root),
        "skills_installed": len(installed),
        "skills": installed,
    }
    if args.json:
        _emit(payload, as_json=True)
    else:
        print(f"Installed {len(installed)} CreatorSignal Agent Skills into {target_root}:")
        for s in installed:
            print(f"  - {s['name']} -> {s['path']}")
    return 0


def _cmd_feedback(args: argparse.Namespace) -> int:
    client = CreatorSignalClient(api_url=args.api_url)
    ctx: Dict[str, Any] = {
        "os": platform.system(),
        "arch": platform.machine(),
    }
    if args.command_ctx:
        ctx["command"] = args.command_ctx
    if args.error_code:
        ctx["error_code"] = args.error_code
    res = client.submit_feedback(
        args.message,
        kind=args.kind,
        surface="cli",
        author_alias=args.alias,
        context=ctx,
        idempotency_key=args.idempotency_key,
    )
    if args.json:
        _emit(res, as_json=True)
    else:
        print(f"Feedback submitted to CreatorSignal inbox (id: {res.get('id', 'received')})")
    return 0


def _cmd_mcp(_args: argparse.Namespace) -> int:
    from .mcp_server import run_mcp_server

    run_mcp_server()
    return 0


def register_b2a_subcommands(sub: argparse._SubParsersAction) -> None:
    """Attach B2A CLI commands (`signal`, `evidence`, `brief`, `billing`, `skills`, `mcp`) to any parent ArgumentParser."""
    p_sig = sub.add_parser(
        "signal",
        help="Run a cross-silo creator or topic signal scan (0 credits @MrBeast showcase / 10 credits standard / 150 credits --include-x / +40 credits --brief)",
        description=(
            "Run a cross-silo creator or topic signal scan via CreatorSignal B2A API "
            "(0 credits @MrBeast showcase / 10 credits standard / 150 credits --include-x / +40 credits --brief)."
        ),
    )
    p_sig.add_argument("target", help="Creator handle (e.g. @MrBeast) or topic (e.g. 'AI coding agents')")
    p_sig.add_argument("--type", dest="target_type", choices=["creator", "topic"], default=None, help="Explicit target type")
    p_sig.add_argument(
        "--include-x",
        action="store_true",
        help="Include bounded live X discourse merge (paid plans starter_pack/growth_pack/creator_pro only, 150 credits, 10-100 posts)",
    )
    p_sig.add_argument("--max-x-posts", type=int, default=None, help="Requested X posts (10-100)")
    p_sig.add_argument("--brief", action="store_true", help="Also generate Stage-2 structured brief written by Google Gemini AI models operated by Google (+40 credits)")
    p_sig.add_argument("--refresh", action="store_true", help="Bypass cached snapshot/showcase replay")
    p_sig.add_argument(
        "--auto-upgrade",
        action="store_true",
        help="On 402 Payment Required, open Stripe Checkout, poll for instant activation, and auto-resume in the same turn",
    )
    p_sig.add_argument(
        "--upgrade-plan",
        choices=list(VALID_PLANS),
        default=DEFAULT_PLAN,
        help="Plan to purchase when --auto-upgrade triggers (default: starter_pack)",
    )
    p_sig.add_argument(
        "--wait-seconds",
        type=int,
        default=90,
        help="Seconds to poll Stripe activation when auto-upgrading (default: 90)",
    )
    p_sig.add_argument("--api-url", default=None, help="Optional CreatorSignal API target URL override")
    p_sig.add_argument("--json", action="store_true", help="Emit JSON output")
    p_sig.set_defaults(func=_cmd_signal)

    p_ev = sub.add_parser("evidence", help="Fetch verified primary-URL evidence & purity flags for a signal ID (0 credits)")
    p_ev.add_argument("signal_id", help="Signal ID (e.g. showcase_mrbeast or sig_...)")
    p_ev.add_argument("--api-url", default=None, help="Optional CreatorSignal API target URL override")
    p_ev.add_argument("--json", action="store_true", help="Emit JSON output")
    p_ev.set_defaults(func=_cmd_evidence)

    p_br = sub.add_parser("brief", help="Generate Stage-2 evidence-grounded brief written by Google Gemini AI models operated by Google for a signal ID (40 credits; 0 credits showcase/cached)")
    p_br.add_argument("signal_id", help="Signal ID")
    p_br.add_argument(
        "--auto-upgrade",
        action="store_true",
        help="On 402 Payment Required, open Stripe Checkout, poll for instant activation, and auto-resume in the same turn",
    )
    p_br.add_argument(
        "--upgrade-plan",
        choices=list(VALID_PLANS),
        default=DEFAULT_PLAN,
        help="Plan to purchase when --auto-upgrade triggers (default: starter_pack)",
    )
    p_br.add_argument(
        "--wait-seconds",
        type=int,
        default=90,
        help="Seconds to poll Stripe activation when auto-upgrading (default: 90)",
    )
    p_br.add_argument("--api-url", default=None, help="Optional CreatorSignal API target URL override")
    p_br.add_argument("--json", action="store_true", help="Emit JSON output")
    p_br.set_defaults(func=_cmd_brief)

    p_bill = sub.add_parser("billing", help="Manage CreatorSignal trial keys, saved keys, Stripe Checkout, activation, and credit status")
    p_bill.add_argument("--api-url", default=None, help="Optional CreatorSignal API target URL override")
    p_bill.add_argument("--json", action="store_true", help="Emit JSON output")
    bill_sub = p_bill.add_subparsers(dest="billing_action", required=True)

    p_bstatus = bill_sub.add_parser("status", help="Inspect active tier, masked key, pending checkouts, and credit balance (0 credits)")
    p_bstatus.add_argument("--offline", action="store_true", help="Inspect local vault only without calling remote quota endpoint")
    p_bstatus.set_defaults(func=_cmd_billing)

    p_btrial = bill_sub.add_parser("trial", help="Mint a 60-credit non-expiring trial key into ~/.creatorsignal/credentials.json (0 credits)")
    p_btrial.add_argument("--owner", default="cli-user", help="Owner label for trial key")
    p_btrial.add_argument("--force", action="store_true", help="Mint trial even if a paid key exists locally")
    p_btrial.set_defaults(func=_cmd_billing)

    p_bsetkey = bill_sub.add_parser(
        "set-key",
        aliases=["login"],
        help="Save an existing web-minted or paid CreatorSignal API key into ~/.creatorsignal/credentials.json (0600)",
    )
    p_bsetkey.add_argument(
        "api_key",
        nargs="?",
        default=None,
        help="Your cs_trial_*, cs_paid_*, or cs_pro_* API key (omit or pass '-' / --stdin to read securely without shell argv)",
    )
    p_bsetkey.add_argument(
        "--stdin",
        action="store_true",
        help="Read the API key from stdin instead of command-line arguments",
    )
    p_bsetkey.add_argument("--offline", action="store_true", help="Save key locally without live remote quota verification")
    p_bsetkey.set_defaults(func=_cmd_billing)

    p_bcheckout = bill_sub.add_parser(
        "checkout",
        help="Start zero-copy-paste Stripe Checkout for starter_pack ($9 default), growth_pack ($29), or creator_pro ($39/mo)",
    )
    p_bcheckout.add_argument("plan", nargs="?", default="starter_pack", choices=list(VALID_PLANS), help="Plan ID (default: starter_pack)")
    p_bcheckout.add_argument("--no-open", action="store_true", help="Print checkout URL without opening local browser")
    p_bcheckout.add_argument("--wait-seconds", type=int, default=90, help="Seconds to poll for same-turn activation")
    p_bcheckout.add_argument("--sandbox", action="store_true", help="Use sandbox checkout on sandbox-configured server")
    p_bcheckout.set_defaults(func=_cmd_billing)

    p_bact = bill_sub.add_parser("activate", help="Redeem any pending Stripe Checkout session into local vault (0 credits)")
    p_bact.add_argument("--session-id", default=None, help="Optional specific Stripe session_id to redeem")
    p_bact.add_argument("--wait-seconds", type=int, default=30, help="Seconds to wait for Stripe confirmation")
    p_bact.set_defaults(func=_cmd_billing)

    p_skills = sub.add_parser("skills", help="Install bundled CreatorSignal Agent Skills into Claude Code / Cursor / Codex")
    p_skills.add_argument("--json", action="store_true", help="Emit JSON output")
    skills_sub = p_skills.add_subparsers(dest="skills_action", required=True)
    p_sinst = skills_sub.add_parser("install", help="Copy the 4 bundled SKILL.md packs into ~/.claude/skills (or --target)")
    p_sinst.add_argument("--target", default="~/.claude/skills", help="Destination skills directory (default: ~/.claude/skills)")
    p_sinst.add_argument("--json", action="store_true", help="Emit JSON output")
    p_sinst.set_defaults(func=_cmd_skills)

    p_fb = sub.add_parser(
        "feedback",
        help="Submit product feedback, UX friction, feature requests, or sanitized error reports ($0, 0 credits)",
    )
    p_fb.add_argument("message", help="Feedback message or error description (max 2000 chars; secrets/emails/phones auto-scrubbed)")
    p_fb.add_argument(
        "--kind",
        choices=list(VALID_FEEDBACK_KINDS),
        default="bug",
        help="Feedback category (default: bug)",
    )
    p_fb.add_argument("--command", dest="command_ctx", default=None, help="Optional CLI command context")
    p_fb.add_argument("--error-code", dest="error_code", default=None, help="Optional error code context")
    p_fb.add_argument("--alias", default=None, help="Optional non-PII handle or first name (no email)")
    p_fb.add_argument("--idempotency-key", dest="idempotency_key", default=None, help="Optional idempotency key")
    p_fb.add_argument("--api-url", default=None, help="Optional CreatorSignal API target URL override")
    p_fb.add_argument("--json", action="store_true", help="Emit JSON output")
    p_fb.set_defaults(func=_cmd_feedback)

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
        if isinstance(exc, CreatorSignalApiError):
            raw_payload = exc.to_dict()
            if isinstance(raw_payload.get("upgrade_hint"), str):
                raw_payload["upgrade_hint"] = _cli_ize_upgrade_hint(raw_payload["upgrade_hint"])
        else:
            raw_payload = {
                "status": "error",
                "error": exc.error_code,
                "status_code": exc.status_code,
                "message": str(exc),
            }
        safe_payload = scrubber.redact(raw_payload)
        print(json.dumps(safe_payload, indent=2, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
