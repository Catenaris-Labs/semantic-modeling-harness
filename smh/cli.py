"""Command line: smh count | enumerate | check | trace."""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List

from . import __version__, trace as trace_mod
from .check import Checker, size_of
from .domain import Domain, DomainError
from .runner import DEFAULT_TIMEOUT, SubjectError

# How many cases `check` generates for an infinite domain when --sample is not given.
DEFAULT_RANDOM_CASES = 1000


def _cases(domain: Domain, args: argparse.Namespace) -> List[Dict[str, Any]]:
    if args.sample is not None:
        return list(domain.sample(args.sample, args.seed))
    return list(domain.cases())


def cmd_count(args: argparse.Namespace) -> int:
    size = Domain.load(args.domain).size()
    print("infinite" if size is None else size)
    return 0


def cmd_enumerate(args: argparse.Namespace) -> int:
    for case in _cases(Domain.load(args.domain), args):
        print(_json(case))
    return 0


def _json(value: Any, **kw: Any) -> str:
    """JSON that keeps non-ASCII text readable, but escapes what UTF-8 cannot
    hold (a lone UTF-16 surrogate, as JavaScript produces when it cuts an
    emoji in half)."""
    text = json.dumps(value, ensure_ascii=False, **kw)
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return json.dumps(value, ensure_ascii=True, **kw)


def _show(label: str, value: Any) -> None:
    text = value if isinstance(value, str) and label in ("", "reason", "differs at") else _json(value)
    print(f"  {label:<15}{text}")


def _show_failure(f: Dict[str, Any], fields: List[str]) -> None:
    shown = f.get("shrunk", f)
    _show("input", shown["input"])
    if "shrunk" in f:
        _show("", f"(shrunk from case {f['id']}; the original is in --report)")
    for field in fields:
        _show(field, shown[field])
    at = shown.get("at")
    if at and ("." in at or "[" in at):
        _show("differs at", at)


def _print_failures(title: str, failures: List[Dict[str, Any]], fields: List[str], show: int) -> None:
    print(title)
    # Several failures often shrink to the same input; print it once.
    printed: set = set()
    for f in sorted(failures, key=size_of):
        if len(printed) >= show:
            break
        key = json.dumps(f.get("shrunk", f)["input"], sort_keys=True)
        if key not in printed:
            printed.add(key)
            _show_failure(f, fields)
    if len(failures) > len(printed):
        print(f"  ... {len(failures) - len(printed)} more (see --report)")


def cmd_check(args: argparse.Namespace) -> int:
    with open(args.config, encoding="utf-8") as f:
        config = json.load(f)
    for key, override in (("semantics", args.semantics), ("judge", args.judge)):
        if override is not None:
            config[key] = override
    semantics_cmd, judge_cmd = config.get("semantics"), config.get("judge")
    if semantics_cmd is None and judge_cmd is None:
        hint = ' (the "model" key was renamed to "semantics")' if "model" in config else ""
        raise ValueError(f'{args.config}: needs a "semantics" command, a "judge" command, or both{hint}')
    base = os.path.dirname(os.path.abspath(args.config))
    # --domain is relative to where smh runs; the config's "domain" to the config.
    domain = Domain.load(os.path.abspath(args.domain) if args.domain else os.path.join(base, config["domain"]))
    if semantics_cmd is not None and not domain.observe:
        raise ValueError('the semantic model is compared on the fields in the domain\'s "observe" list, '
                         'which is empty; list the fields, or use only a "judge"')

    names = args.only or list(config["implementations"])
    unknown = [n for n in names if n not in config["implementations"]]
    if unknown:
        print(f"unknown implementation(s): {', '.join(unknown)}", file=sys.stderr)
        return 2

    if not domain.finite and args.sample is None:
        args.sample = DEFAULT_RANDOM_CASES
    cases = _cases(domain, args)
    if not domain.finite:
        scope = f"{len(cases)} random cases (seed {args.seed})"
    elif args.sample is not None:
        scope = f"{len(cases)} of {domain.size()} cases"
    else:
        scope = f"all {len(cases)} cases"
    # Exhaustive runs already contain the smallest failing inputs; random ones need shrinking.
    shrink = args.sample is not None and not args.no_shrink

    timeout = args.timeout if args.timeout is not None else config.get("timeout", DEFAULT_TIMEOUT)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ValueError(f'"timeout" must be a positive number of seconds, got {timeout!r}')
    checker = Checker(domain, semantics_cmd, judge_cmd, base, timeout)
    semantics = checker.run_semantics(cases)
    passed = []
    if semantics_cmd is not None:
        passed.append("agrees with the semantic model")
    if judge_cmd is not None:
        passed.append("the judge accepts every answer")

    failed = False
    # The report says what was checked, so it stands on its own as evidence of coverage.
    report: Dict[str, Any] = {"run": {
        "smh": __version__,
        "config": os.path.abspath(args.config),
        "domain": os.path.abspath(args.domain) if args.domain else os.path.join(base, config["domain"]),
        "mode": "exhaustive" if args.sample is None else ("random" if not domain.finite else "sample"),
        "cases": len(cases),
        "domainSize": domain.size(),
        "seed": None if args.sample is None else args.seed,
        "observe": domain.observe,
        "semantics": semantics_cmd,
        "judge": judge_cmd,
        "timeout": timeout,
        "shrink": shrink,
    }, "results": {}}
    for name in names:
        impl_cmd = config["implementations"][name]
        mismatches, rejected = checker.run(impl_cmd, cases, semantics)
        if shrink:
            for kind, failures in (("mismatch", mismatches), ("rejection", rejected)):
                if failures:
                    # Shrink a few more than are shown: several often shrink to the same input.
                    checker.shrink(impl_cmd, sorted(failures, key=size_of)[:args.show * 3], kind)
        report["results"][name] = {"command": impl_cmd, "mismatches": mismatches, "rejections": rejected}

        if mismatches:
            _print_failures(f"MISMATCH  {name}: {len(mismatches)} of {len(cases)} cases differ from the semantic model",
                            mismatches, ["semantics", "implementation"], args.show)
        if rejected:
            _print_failures(f"REJECTED  {name}: the judge rejects {len(rejected)} of {len(cases)} answers",
                            rejected, ["implementation", "reason"], args.show)
        if mismatches or rejected:
            failed = True
        else:
            sep = ", on" if len(passed) > 1 else " on"
            print(f"ok        {name}: {' and '.join(passed)}{sep} {scope}")
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            f.write(_json(report, indent=2) + "\n")
    return 1 if failed else 0


def cmd_trace(args: argparse.Namespace) -> int:
    if args.action == "pin":
        entries = trace_mod.pin(args.file, args.root)
        # Show where each span starts and ends, so an off-by-one span is visible.
        for e in entries:
            first, last = e["first"], e["last"]
            print(f'pinned {e["semantics"]}  {e["path"]}:{e["lines"][0]}-{e["lines"][1]}')
            print(f"  first: {first}")
            if e["lines"][1] > e["lines"][0]:
                print(f"  last:  {last}")
        print(f"pinned {len(entries)} entries")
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
        p.add_argument("--sample", type=int,
                       help="check this many randomly chosen cases instead of all "
                            f"(infinite domains: default {DEFAULT_RANDOM_CASES})")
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
    p.add_argument("--domain", help='use this domain file instead of the config\'s "domain"')
    p.add_argument("--semantics", metavar="COMMAND",
                   help='use this semantic model command instead of the config\'s (run in the config\'s directory)')
    p.add_argument("--judge", metavar="COMMAND", help='use this judge command instead of the config\'s')
    p.add_argument("--timeout", type=float,
                   help=f'seconds each subject run may take (default: the config\'s "timeout", '
                        f'else {DEFAULT_TIMEOUT:g})')
    p.add_argument("--no-shrink", action="store_true",
                   help="do not shrink counterexamples found among random cases")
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
