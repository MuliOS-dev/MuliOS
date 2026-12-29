"""Command line interface for the MuliOS System Policy Engine."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import core, domains, engine


def _print(value: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(value, indent=2, sort_keys=True))
        return
    if isinstance(value, dict):
        print(json.dumps(value, indent=2, sort_keys=True))
    else:
        print(value)


def _confirm() -> bool:
    if not sys.stdin.isatty():
        return False
    reply = input("Apply this policy plan? [y/N] ")
    return reply.strip().lower() in {"y", "yes"}


def _domain_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("domain", choices=["hardware_kernel", "workload_profiles", "software_bundles", "essential_desktop"])
    parser.add_argument("--profile")
    parser.add_argument("--workload")
    parser.add_argument("--bundle", action="append", default=[])
    parser.add_argument("--integrate-essential", action="store_true")
    parser.add_argument("--json", action="store_true")


def _options(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "profile": args.profile,
        "workload": args.workload,
        "bundles": args.bundle,
        "integrate_essential": args.integrate_essential,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mulios-policy", description="MuliOS 27 System Policy Engine")
    sub = parser.add_subparsers(dest="command", required=True)
    status = sub.add_parser("status")
    status.add_argument("--json", action="store_true")
    hardware = sub.add_parser("hardware")
    hardware.add_argument("--json", action="store_true")
    plan = sub.add_parser("plan")
    _domain_args(plan)
    apply_parser = sub.add_parser("apply")
    _domain_args(apply_parser)
    apply_parser.add_argument("--dry-run", action="store_true")
    apply_parser.add_argument("--yes", action="store_true")
    verify = sub.add_parser("verify")
    verify.add_argument("--json", action="store_true")
    drift = sub.add_parser("drift")
    drift.add_argument("--json", action="store_true")
    journal = sub.add_parser("journal")
    journal.add_argument("--json", action="store_true")
    rollback = sub.add_parser("rollback")
    rollback.add_argument("journal_id", nargs="?")
    rollback.add_argument("--yes", action="store_true")
    rollback.add_argument("--json", action="store_true")
    compat = sub.add_parser("compat")
    compat.add_argument("--target", required=True)
    compat.add_argument("--json", action="store_true")
    migrate = sub.add_parser("migrate")
    migrate.add_argument("--target", required=True)
    migrate.add_argument("--yes", action="store_true")
    migrate.add_argument("--json", action="store_true")
    restore_governor = sub.add_parser("restore-governor")
    restore_governor.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "status":
            _print(engine.status(), args.json)
            return 0
        if args.command == "hardware":
            _print(core.detect_hardware(), args.json)
            return 0
        if args.command == "restore-governor":
            _print(core.restore_governor_persistence(), args.json)
            return 0
        if args.command == "plan":
            plan = domains.build_plan(args.domain, _options(args))
            engine.validate_plan(plan) if not plan.get("blocked") else None
            _print(plan, args.json)
            return 2 if plan.get("blocked") else 0
        if args.command == "apply":
            plan = domains.build_plan(args.domain, _options(args))
            engine.validate_plan(plan)
            if args.dry_run:
                _print(engine.apply_plan(plan, dry_run=True), args.json)
                return 0
            if not args.yes and not _confirm():
                print("Policy apply cancelled; pass --yes to apply non-interactively.", file=sys.stderr)
                return 2
            result = engine.apply_plan(plan)
            engine.save_requested(plan)
            _print(result, args.json)
            return 0
        if args.command == "verify":
            state = core.load_state()
            plan = state.get("active_plan")
            mismatches = engine.verify_plan(plan) if plan else []
            payload = {"verified": not mismatches, "mismatches": mismatches}
            _print(payload, args.json)
            return 0 if not mismatches else 1
        if args.command == "drift":
            mismatches = engine.drift()
            summary = engine.drift_summary(mismatches)
            _print({"drift": mismatches, "summary": summary}, args.json)
            return 0 if not mismatches else 1
        if args.command == "journal":
            _print({"journal": core.load_journals()}, args.json)
            return 0
        if args.command == "rollback":
            if not args.yes and not _confirm():
                print("Policy rollback cancelled; pass --yes to apply non-interactively.", file=sys.stderr)
                return 2
            result = engine.rollback(args.journal_id)
            _print(result, args.json)
            return 0 if result.get("recovery_complete", False) else 1
        if args.command == "compat":
            result = engine.compat(args.target)
            _print(result, args.json)
            return 0
        if args.command == "migrate":
            if not args.yes and not _confirm():
                print("Policy migration cancelled; pass --yes to apply non-interactively.", file=sys.stderr)
                return 2
            _print(engine.migrate(args.target), args.json)
            return 0
    except core.PolicyError as error:
        print(f"mulios-policy: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
