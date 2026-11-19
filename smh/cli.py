"""Command line: smh count | enumerate | check | trace."""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List

from . import __version__, judge as judge_mod, trace as trace_mod
from .diff import diff
from .domain import Domain, DomainError
from .runner import SubjectError, run_subject


def _cases(domain: Domain, args: argparse.Namespace) -> List[Dict[str, Any]]:
    if args.sample is not None:
        return list(domain.sample(args.sample, args.seed))
    return list(domain.cases())


def cmd_count(args: argparse.Namespace) -> int:
    print(Domain.load(args.domain).size())
    return 0


def cmd_enumerate(args: argparse.Namespace) -> int:
    for case in _cases(Domain.load(args.domain), args):
        print(json.dumps(case, ensure_ascii=False))
    return 0


def _show(label: str, value: Any) -> None:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    print(f"  {label:<15}{text}")


def cmd_check(args: argparse.Namespace) -> int:
    with open(args.config, encoding="utf-8") as f:
        config = json.load(f)
    semantics_cmd, judge_cmd = config.get("semantics"), config.get("judge")
    if semantics_cmd is None and judge_cmd is None:
        hint = ' (the "model" key was renamed to "semantics")' if "model" in config else ""
        raise ValueError(f'{args.config}: needs a "semantics" command, a "judge" command, or both{hint}')
    base = os.path.dirname(os.path.abspath(args.config))
    domain = Domain.load(os.path.join(base, config["domain"]))
    if semantics_cmd is not None and not domain.observe:
        raise ValueError('the semantic model is compared on the fields in the domain\'s "observe" list, '
                         'which is empty; list the fields, or use only a "judge"')

    names = args.only or list(config["implementations"])
    unknown = [n for n in names if n not in config["implementations"]]
    if unknown:
        print(f"unknown implementation(s): {', '.join(unknown)}", file=sys.stderr)
        return 2

    cases = _cases(domain, args)
    semantics = run_subject(semantics_cmd, cases, cwd=base) if semantics_cmd is not None else None
    scope = f"{len(cases)} of {domain.size()} cases" if args.sample is not None else f"all {len(cases)} cases"
    passed = []
    if semantics_cmd is not None:
        passed.append("agrees with the semantic model")
    if judge_cmd is not None:
        passed.append("the judge accepts every answer")

    failed = False
    report: Dict[str, Any] = {}
    for name in names:
        impl = run_subject(config["implementations"][name], cases, cwd=base)
        mismatches = diff(cases, semantics, impl, domain.observe) if semantics is not None else []
        rejected = judge_mod.rejections(judge_cmd, cases, impl, cwd=base) if judge_cmd is not None else []
        report[name] = {"mismatches": mismatches, "rejections": rejected}

        if mismatches:
            print(f"MISMATCH  {name}: {len(mismatches)} of {len(cases)} cases differ from the semantic model")
            for m in mismatches[:args.show]:
                _show("input", m["input"])
                _show("semantics", m["semantics"])
                _show("implementation", m["implementation"])
            if len(mismatches) > args.show:
                print(f"  ... {len(mismatches) - args.show} more (see --report)")
        if rejected:
            print(f"REJECTED  {name}: the judge rejects {len(rejected)} of {len(cases)} answers")
            for r in rejected[:args.show]:
                _show("input", r["input"])
                _show("implementation", r["implementation"])
                _show("reason", r["reason"])
            if len(rejected) > args.show:
                print(f"  ... {len(rejected) - args.show} more (see --report)")
        if mismatches or rejected:
            failed = True
        else:
            sep = ", on" if len(passed) > 1 else " on"
            print(f"ok        {name}: {' and '.join(passed)}{sep} {scope}")
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    return 1 if failed else 0


def cmd_trace(args: argparse.Namespace) -> int:
    if args.action == "pin":
        print(f"pinned {trace_mod.pin(args.file, args.root)} entries")
        return 0
    drifted = trace_mod.check(args.file, args.root)
    for d in drifted:
        print(f'DRIFT  {d["semantics"]}  {d["path"]}: {d["reason"]}')
    if not drifted:
        print("ok     every traced source span matches its pinned hash")
    return 1 if drifted else 0


def main(argv: List[str] = None) -> int:
    parser = argparse.ArgumentParser(prog="smh", description="Check that a semantic model and real code agree.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_sampling(p: argparse.ArgumentParser) -> None:
        p.add_argument("--sample", type=int, help="check this many randomly chosen cases instead of all")
        p.add_argument("--seed", type=int, default=0, help="seed for --sample (default 0)")

    p = sub.add_parser("count", help="number of cases in a domain")
    p.add_argument("domain")
    p.set_defaults(func=cmd_count)

    p = sub.add_parser("enumerate", help="print the cases of a domain, one JSON object per line")
    p.add_argument("domain")
    add_sampling(p)
    p.set_defaults(func=cmd_enumerate)

    p = sub.add_parser("check", help="run each implementation against the semantic model and/or judge, report disagreements")
    p.add_argument("config")
    p.add_argument("--only", nargs="+", metavar="NAME", help="check only these implementations")
    p.add_argument("--show", type=int, default=3, help="mismatches to print per implementation (default 3)")
    p.add_argument("--report", help="write every mismatch to this JSON file")
    add_sampling(p)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("trace", help="pin or check the source spans a semantic model was written from")
    p.add_argument("action", choices=["pin", "check"])
    p.add_argument("file")
    p.add_argument("--root", default=".", help="checkout of the code under test (default: current directory)")
    p.set_defaults(func=cmd_trace)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (DomainError, SubjectError, OSError, ValueError, KeyError) as e:
        print(f"smh: {e}", file=sys.stderr)
        return 2
