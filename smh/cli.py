"""Command line: smh count | enumerate | check | mutate | trace | model."""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
import unicodedata
from typing import Any, Dict, Iterator, List, Optional, Tuple

from . import __version__, baseline as baseline_mod, model as model_mod, mutate as mutate_mod, runner, trace as trace_mod
from . import view as view_mod
from . import coverage as coverage_mod, recorded as recorded_mod, workspace as workspace_mod
from .check import Checker, size_of
from .precondition import Precondition, Stats, batches, valid_batches, valid_cases
from .domain import Domain, DomainError
from .runner import DEFAULT_TIMEOUT, SubjectError

# How many cases `check` generates for an infinite domain when --sample is not given.
DEFAULT_RANDOM_CASES = 1000


# Cases go to the subjects in batches of this many, so memory stays bounded
# however large the domain is (--batch to change it).
DEFAULT_BATCH = 50_000
# Above this many cases, an exhaustive run gets a note suggesting --sample.
LARGE_DOMAIN = 1_000_000
# At most this many mismatches (and rejections) per implementation are kept for
# printing and the report; the counts are always exact.
MAX_STORED = 10_000
# How many killing inputs of each kind smh mutate shrinks per bug, keeping the smallest.
MUTANT_SHRINK_STARTS = 5


def _cases(domain: Domain, args: argparse.Namespace) -> Iterator[Dict[str, Any]]:
    """The cases, generated lazily."""
    if args.sample is not None:
        return domain.sample(args.sample, args.seed)
    return domain.cases()


def cmd_count(args: argparse.Namespace) -> int:
    size = Domain.load(args.domain).size()
    print("infinite" if size is None else size)
    return 0


def cmd_enumerate(args: argparse.Namespace) -> int:
    for case in _cases(Domain.load(args.domain), args):   # streamed, not collected
        print(_json(case))
    return 0


def _visible(text: str) -> str:
    """Escape characters that print as nothing or move the cursor (DEL, C1
    controls, U+2028, zero-width and other format characters), so that two
    different strings never look the same on the console."""
    return "".join(f"\\u{ord(ch):04x}" if unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp")
                   and ch not in "\n\t" else ch for ch in text)


def _json(value: Any, **kw: Any) -> str:
    """JSON that keeps non-ASCII text readable, but escapes what UTF-8 cannot
    hold (a lone UTF-16 surrogate, as JavaScript produces when it cuts an
    emoji in half) and invisible characters. Escaping leaves the value the same."""
    text = json.dumps(value, ensure_ascii=False, **kw)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return json.dumps(value, ensure_ascii=True, **kw)
    return _visible(text)


def _show(label: str, value: Any) -> None:
    text = _visible(value) if isinstance(value, str) and label in ("", "reason", "differs at", "case") else _json(value)
    print(f"  {label:<15}{text}")


def _show_failure(f: Dict[str, Any], fields: List[str], reported: bool = True) -> None:
    shown = f.get("shrunk", f)
    if "case" in f:
        _show("case", f["case"])
    _show("input", shown["input"])
    if "shrunk" in f:
        where = "the original is in the report" if reported else "--report keeps the original"
        _show("", f"(shrunk from case {f['id']}; {where})")
    for field in fields:
        _show(field, shown[field])
    at = shown.get("at")
    if at and ("." in at or "[" in at):
        _show("differs at", at)


def _print_failures(title: str, failures: List[Dict[str, Any]], fields: List[str], show: int,
                    count: Optional[int] = None, reported: bool = True) -> None:
    print(title)
    # Several failures often shrink to the same input; print it once.
    printed: set = set()
    for f in sorted(failures, key=size_of):
        if len(printed) >= show:
            break
        key = json.dumps(f.get("shrunk", f)["input"], sort_keys=True)
        if key not in printed:
            printed.add(key)
            _show_failure(f, fields, reported)
    count = len(failures) if count is None else count
    if count > len(printed):
        kept = "" if count == len(failures) else f"; the report keeps the first {len(failures)}"
        print(f"  ... {count - len(printed)} more (see --report{kept})")


class _Setup(argparse.Namespace):
    """Everything check and mutate share: the config, domain, cases and checker."""


def _setup(args: argparse.Namespace) -> _Setup:
    with open(args.config, encoding="utf-8") as f:
        config = json.load(f)
    if not isinstance(config, dict):
        raise ValueError(f"{args.config}: the config must be a JSON object")
    # An override replaces the config's command; an empty one removes it
    # (`--precondition ""` checks without the precondition).
    for key, override in (("semantics", args.semantics), ("judge", args.judge),
                          ("precondition", args.precondition)):
        if override is not None:
            if override.strip():
                config[key] = override
            else:
                config.pop(key, None)
    for key in ("semantics", "judge", "precondition"):
        if key in config and (not isinstance(config[key], str) or not config[key].strip()):
            raise ValueError(f'{args.config}: "{key}" must be a command, got {config[key]!r} '
                             f'(leave it out, or pass --{key} "" to check without it)')
    recorded_file = config.get("cases")
    if recorded_file is not None and (args.domain or "domain" in config):
        raise ValueError(f'{args.config}: give either "domain" (generated cases) or "cases" (recorded cases), not both')
    if recorded_file is None and "domain" not in config and not args.domain:
        raise ValueError(f'{args.config}: needs a "domain" (the domain file, relative to the config), '
                         'or "cases" (a file of recorded runs)')
    impls = config.get("implementations")
    if recorded_file is not None:
        # The recording is one more implementation; live ones are optional.
        impls = dict(impls or {}) if isinstance(impls, dict) or impls is None else impls
        if not isinstance(impls, dict):
            raise ValueError(f'{args.config}: "implementations" must map names to commands')
        recorded_name = config.get("recorded", recorded_mod.DEFAULT_NAME)
        if not isinstance(recorded_name, str) or not recorded_name or recorded_name in impls:
            raise ValueError(f'{args.config}: "recorded" names the recorded answers and must differ from the '
                             f'implementations, got {recorded_name!r}')
        impls[recorded_name] = recorded_mod.RECORDED
        config["implementations"] = impls
        if config.get("precondition") is not None:
            raise ValueError(f'{args.config}: recorded cases are what happened, so a "precondition" does not apply '
                             '(leave it out, or pass --precondition "")')
    else:
        stray = [k for k in ("recorded", *recorded_mod.COMPARE_KEYS) if k in config]
        if stray:
            raise ValueError(f'{args.config}: {", ".join(map(repr, stray))} belong in the domain file '
                             '(at the top level of the config only with "cases")')
    if not isinstance(impls, dict) or not impls:
        raise ValueError(f'{args.config}: needs "implementations", an object mapping names to commands')
    for name, command in impls.items():
        if not isinstance(command, str) or not command.strip():
            raise ValueError(f'{args.config}: implementation {name!r} needs a command, got {command!r}')
    semantics_cmd, judge_cmd = config.get("semantics"), config.get("judge")
    if semantics_cmd is None and judge_cmd is None:
        hint = ' (the "model" key was renamed to "semantics")' if "model" in config else ""
        raise ValueError(f'{args.config}: needs a "semantics" command, a "judge" command, or both{hint}')
    base = os.path.dirname(os.path.abspath(args.config))
    recorded = None
    if recorded_file is not None:
        if not isinstance(recorded_file, str):
            raise ValueError(f'{args.config}: "cases" must be a file name, got {recorded_file!r}')
        domain_path = os.path.join(base, recorded_file)
        recorded = recorded_mod.RecordedCases(
            domain_path, {k: config[k] for k in recorded_mod.COMPARE_KEYS if k in config})
        domain = recorded
    else:
        # --domain is relative to where smh runs; the config's "domain" to the config.
        domain_path = os.path.abspath(args.domain) if args.domain else os.path.join(base, config["domain"])
        domain = Domain.load(domain_path)
    if args.observe is not None:
        domain.observe = [f for f in args.observe.split(",") if f]
    if semantics_cmd is not None and not domain.observe:
        where = 'the config\'s "observe" list' if recorded is not None else 'the domain\'s "observe" list'
        raise ValueError(f'the semantic model is compared on the fields in {where}, '
                         'which is empty; list the fields, or use only a "judge"')

    timeout = args.timeout if args.timeout is not None else config.get("timeout", DEFAULT_TIMEOUT)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ValueError(f'"timeout" must be a positive number of seconds, got {timeout!r}')
    jobs = args.jobs if args.jobs is not None else config.get("jobs", runner.DEFAULT_JOBS)
    runner.set_jobs(jobs)

    if args.sample is not None and args.sample < 1:
        raise ValueError("--sample must be at least 1")
    if not domain.finite and args.sample is None:
        args.sample = DEFAULT_RANDOM_CASES
    if args.batch is not None and args.batch < 1:
        raise ValueError("--batch must be at least 1")
    batch = args.batch or DEFAULT_BATCH
    if domain.finite and args.sample is None and domain.size() > LARGE_DOMAIN:
        print(f"note: checking all {domain.size()} cases in batches of {batch}; this may take a while "
              "(--sample N checks part of them)", file=sys.stderr)
    pre_cmd = config.get("precondition")
    pre = Precondition(pre_cmd, domain, base, timeout) if pre_cmd is not None else None
    pre_stats = Stats() if pre is not None else None

    def case_batches() -> Iterator[List[Dict[str, Any]]]:
        """The cases to check, valid ones only, in batches. Each call starts afresh."""
        if pre is None:
            yield from batches(_cases(domain, args), batch)
        elif domain.finite:
            pre_stats.__init__()
            yield from valid_batches(pre, _cases(domain, args), batch, args.sample is None, pre_stats)
        else:
            cases, stats = valid_cases(pre, domain, args.sample, args.seed)
            pre_stats.__dict__.update(stats.__dict__)
            yield from batches(cases, batch)

    def scope(total: int) -> str:
        # Checking nothing is never a pass.
        if pre is not None and total == 0:
            raise ValueError(f"the precondition accepts none of the {pre_stats.asked} inputs it was asked "
                             "about; check the precondition or the domain")
        if total == 0:
            raise ValueError("no cases were checked")
        valid = " valid" if pre is not None else ""
        if recorded is not None:
            return (f"all {total} recorded cases" if args.sample is None
                    else f"{total} of {domain.size()} recorded cases")
        if not domain.finite:
            return f"{total} random{valid} cases (seed {args.seed})"
        if args.sample is not None:
            return f"{total}{valid} of {domain.size()} cases"
        return f"all {total}{valid} cases" + (f" (of {domain.size()})" if pre is not None else "")

    return _Setup(config=config, base=base, domain_path=domain_path, domain=domain,
                  semantics_cmd=semantics_cmd, judge_cmd=judge_cmd, pre_cmd=pre_cmd, pre_stats=pre_stats,
                  batches=case_batches, scope=scope, batch=batch, timeout=timeout,
                  recorded=recorded, checker=Checker(domain, semantics_cmd, judge_cmd, base, timeout, pre, recorded))


def _build_error(proc: "subprocess.CompletedProcess[str]") -> str:
    """The line of a failed build that says why: the first `error` line
    (compilers print progress and lock waits before it), else the last line."""
    lines = [line.strip() for line in (proc.stderr or proc.stdout or "").splitlines() if line.strip()]
    for line in lines:
        if line.lower().startswith("error"):
            return line
    return lines[-1] if lines else f"exit {proc.returncode}"


def _warn_missing_baseline(baseline: "baseline_mod.Baseline", names: List[str]) -> None:
    """A baseline is matched by implementation name; a name it lacks gets no known failures."""
    for name in names:
        if not baseline.has(name):
            print(f"warning: the baseline has no results for {name!r} (it has: "
                  f"{', '.join(sorted(baseline.names())) or 'none'}), so none of its failures are known",
                  file=sys.stderr)


def _run_info(args: argparse.Namespace, st: _Setup, total: int) -> Dict[str, Any]:
    """What was run, so a report stands on its own as evidence of coverage."""
    return {
        "smh": __version__,
        "config": os.path.abspath(args.config),
        "domain": st.domain_path,
        "mode": ("recorded" if st.recorded is not None and args.sample is None else
                 "recorded sample" if st.recorded is not None else
                 "exhaustive" if args.sample is None else ("random" if not st.domain.finite else "sample")),
        "cases": total,
        "batch": st.batch,
        "jobs": runner.current_jobs(),
        "domainSize": st.domain.size(),
        "seed": None if args.sample is None else args.seed,
        "observe": st.domain.observe,
        "semantics": st.semantics_cmd,
        "judge": st.judge_cmd,
        "precondition": st.pre_cmd,
        "preconditionStats": st.pre_stats.as_dict() if st.pre_stats is not None else None,
        "timeout": st.timeout,
    }


def _print_precondition(stats: Any) -> None:
    line = (f"precondition: kept {stats.valid} of {stats.asked} inputs; "
            f"{stats.repaired} repaired by dropping steps, {stats.duplicates} repaired into one already kept, "
            f"{stats.invalid} invalid")
    if stats.reasons:
        reason, n = max(stats.reasons.items(), key=lambda kv: kv[1])
        line += f" (most often: {reason}, {n}x)"
    print(line)
    if stats.asked and stats.valid < stats.asked * 0.1:
        print("              fewer than 10% of inputs are valid: consider reshaping the domain so most inputs are")


def cmd_check(args: argparse.Namespace) -> int:
    st = _setup(args)
    config, checker = st.config, st.checker
    names = args.only or list(config["implementations"])
    unknown = [n for n in names if n not in config["implementations"]]
    if unknown:
        print(f"unknown implementation(s): {', '.join(unknown)}", file=sys.stderr)
        return 2
    # Exhaustive runs already contain the smallest failing inputs; random ones need shrinking.
    shrink = args.sample is not None and not args.no_shrink and not args.fail_fast and st.recorded is None

    # One batch at a time: the semantic model, then every implementation (and
    # the judge). Only failures are kept, never every answer.
    baseline = baseline_mod.load(args.baseline)
    if baseline is not None:
        _warn_missing_baseline(baseline, names)
    if args.coverage_object and not args.coverage:
        raise ValueError("--coverage-object needs --coverage: the source files to measure")
    collector = (coverage_mod.Collector(coverage_mod.targets_from(args.coverage), args.coverage_object or [])
                 if args.coverage else None)
    try:
        return _check(args, st, names, shrink, baseline, collector)
    finally:
        if collector is not None:
            collector.close()


def _check(args: argparse.Namespace, st: _Setup, names: List[str], shrink: bool,
           baseline: Any, collector: Optional["coverage_mod.Collector"]) -> int:
    config, checker = st.config, st.checker
    measured = [n for n in names if config["implementations"][n] != recorded_mod.RECORDED]
    if collector is not None:
        for name in measured:
            checker.envs[config["implementations"][name]] = collector.env(config["implementations"][name])
    results: Dict[str, Dict[str, Any]] = {}
    total = 0
    stop = False
    for batch in st.batches():
        total += len(batch)
        semantics = checker.run_semantics(batch)
        for name in names:
            impl_cmd = config["implementations"][name]
            res = results.setdefault(name, {"command": impl_cmd, "mismatchCount": 0, "rejectionCount": 0,
                                            "knownCount": 0, "mismatches": [], "rejections": []})
            mismatches, rejected = checker.run(impl_cmd, batch, semantics)
            if baseline is not None:
                mismatches, known_m = baseline.split(name, mismatches, "mismatch")
                rejected, known_r = baseline.split(name, rejected, "rejection")
                res["knownCount"] += len(known_m) + len(known_r)
                # Kept in the report, so the report can be the next baseline.
                km = res.setdefault("knownMismatches", [])
                kr = res.setdefault("knownRejections", [])
                km.extend(known_m[:MAX_STORED - len(km)])
                kr.extend(known_r[:MAX_STORED - len(kr)])
            res["mismatchCount"] += len(mismatches)
            res["rejectionCount"] += len(rejected)
            res["mismatches"].extend(mismatches[:MAX_STORED - len(res["mismatches"])])
            res["rejections"].extend(rejected[:MAX_STORED - len(res["rejections"])])
            if (mismatches or rejected) and args.fail_fast:
                stop = True
                break
        if stop:
            break
    scope = st.scope(total)
    if st.pre_stats is not None:
        _print_precondition(st.pre_stats)
    # With --semantics the reference may be another implementation's probe.
    reference = "the --semantics reference" if args.semantics else "the semantic model"

    failed = False
    report: Dict[str, Any] = {"run": {**_run_info(args, st, total), "shrink": shrink,
                                      "baseline": os.path.abspath(args.baseline) if args.baseline else None,
                                      "coverage": args.coverage or None},
                              "results": {}}
    for name, res in results.items():
        mismatches, rejected = res["mismatches"], res["rejections"]
        if shrink:
            for kind, failures in (("mismatch", mismatches), ("rejection", rejected)):
                if failures:
                    # Shrink a few more than are shown: several often shrink to the same input.
                    new_only = ((lambda fs, k, n=name: baseline.split(n, fs, k)[0])
                                if baseline is not None else None)
                    checker.shrink(res["command"], sorted(failures, key=size_of)[:args.show * 3], kind,
                                   new_only=new_only)
        res["truncated"] = (res["mismatchCount"] > len(mismatches) or res["rejectionCount"] > len(rejected)
                            or res["knownCount"] > len(res.get("knownMismatches", [])) +
                            len(res.get("knownRejections", [])))
        if baseline is not None:
            gone = baseline.size(name) - res["knownCount"]
            res["noLongerSeen"] = max(gone, 0)
            if gone > 0 and not args.fail_fast:
                print(f"note      {name}: {gone} differences in the baseline did not occur this time "
                      "(fixed, or not among these cases)")
        report["results"][name] = res
        if mismatches:
            _print_failures(f"MISMATCH  {name}: {res['mismatchCount']} of {total} cases differ from {reference}",
                            mismatches, ["semantics", "implementation"], args.show, res["mismatchCount"],
                            bool(args.report))
        if rejected:
            _print_failures(f"REJECTED  {name}: the judge rejects {res['rejectionCount']} of {total} answers",
                            rejected, ["implementation", "reason"], args.show, res["rejectionCount"],
                            bool(args.report))
        if mismatches or rejected:
            failed = True
            if res.get("knownCount"):
                print(f"          (and {res['knownCount']} known differences from the baseline)")
        else:
            # "agrees on all N cases" only when nothing differed, known or not.
            known = res.get("knownCount", 0)
            passed = []
            if st.semantics_cmd is not None:
                passed.append(f"agrees with {reference}" if not known else f"no new differences from {reference}")
            if st.judge_cmd is not None:
                passed.append("the judge accepts every answer" if not known else "no new rejections by the judge")
            sep = ", on" if len(passed) > 1 else " on"
            note = f" ({known} known differences from the baseline)" if known else ""
            print(f"ok        {name}: {' and '.join(passed)}{sep} {scope}{note}")
    if collector is not None:
        # Measured over the whole run, shrinking included: every case run was checked.
        for name in measured:
            if name not in results:
                continue
            cov = collector.result(results[name]["command"])
            results[name]["coverage"] = cov
            for line in coverage_mod.summary(name, cov):
                print(line)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            f.write(_json(report, indent=2) + "\n")
    return 1 if failed else 0


def cmd_mutate(args: argparse.Namespace) -> int:
    # Mutants are written over the source many times a second, often with the
    # same size; Python's bytecode cache (keyed by mtime in seconds and size)
    # could then run an earlier mutant. Subjects inherit this setting.
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    st = _setup(args)
    impls = st.config["implementations"]
    if args.impl is None:
        if len(impls) != 1:
            raise ValueError(f"the config has {len(impls)} implementations; choose one with --impl")
        args.impl = next(iter(impls))
    if args.impl not in impls:
        raise ValueError(f"unknown implementation {args.impl!r}")
    if not args.source and not args.patch:
        raise ValueError("give the code to mutate with --source, or hand-written bugs with --patch")
    impl_cmd = impls[args.impl]
    if impl_cmd == recorded_mod.RECORDED:
        raise ValueError(f"{args.impl!r} is the recording: there is no code to mutate (choose a live "
                         "implementation with --impl)")
    baseline = baseline_mod.load(args.baseline)

    if baseline is not None:
        _warn_missing_baseline(baseline, [args.impl])

    def split_known(m: List[Dict[str, Any]], r: List[Dict[str, Any]]) -> Tuple[list, list, set]:
        """Failures not in the baseline, and the ids of the known ones still seen."""
        if baseline is None:
            return m, r, set()
        new_m, old_m = baseline.split(args.impl, m, "mismatch")
        new_r, old_r = baseline.split(args.impl, r, "rejection")
        return new_m, new_r, {f["id"] for f in old_m + old_r}

    candidates: List[mutate_mod.Candidate] = []
    specs: List[str] = []
    for spec in args.source or []:
        if spec.startswith("@"):        # a file listing FILE[:START-END] specs, one per line
            with open(spec[1:], encoding="utf-8") as f:
                specs.extend(line.strip() for line in f if line.strip() and not line.lstrip().startswith("#"))
        else:
            specs.append(spec)
    for spec in specs:
        path, lines = mutate_mod.parse_source(spec)
        if not os.path.isfile(path):
            raise ValueError(f"source file not found: {path}")
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
        candidates.extend(mutate_mod.from_mutant(m) for m in mutate_mod.mutants(path, text, lines))
    if args.max is not None:
        candidates = candidates[:args.max]
    candidates.extend(mutate_mod.from_patch(p, os.getcwd()) for p in args.patch or [])

    # Each mutant reruns the whole check, so the cases are kept in memory here.
    cases = [c for batch in st.batches() for c in batch]
    scope = st.scope(len(cases))
    if len(cases) > 200_000:
        print(f"note: each mutant runs all {len(cases)} cases; --sample N makes mutation testing faster",
              file=sys.stderr)

    # With a build command, build the unchanged code first, so the check below
    # does not run a stale (or missing) binary.
    if args.build:
        proc = subprocess.run(shlex.split(args.build), cwd=st.base, capture_output=True, text=True)
        if proc.returncode != 0:
            raise ValueError(f"--build fails on the unchanged code: {_build_error(proc)}")

    # The check must pass before mutants can say anything about it.
    started = time.monotonic()
    semantics = st.checker.run_semantics(cases)
    mismatches, rejected, known_ids = split_known(*st.checker.run(impl_cmd, cases, semantics))
    case_by_id = {c["id"]: c for c in cases}
    baseline_time = time.monotonic() - started
    if mismatches or rejected:
        hint = ("these are not in the baseline" if baseline is not None
                else "classify them, save a report, and pass it as --baseline, or fix them")
        raise ValueError(f"the check does not pass on the unmutated {args.impl!r} "
                         f"({len(mismatches)} mismatches, {len(rejected)} rejections); {hint}")

    # Several mutants at once, each in its own copy of the project, when the
    # copy is reasonable and the implementation is reached by relative paths.
    jobs = runner.current_jobs()
    workers_n, why_not = min(jobs, len(candidates)), ""
    root = workspace_mod.root_for([st.base] + [p for c in candidates for p in c.texts])
    if workers_n > 1:
        bypass = workspace_mod.bypasses(impl_cmd, st.base, root) or workspace_mod.bypasses(args.build, st.base, root)
        if bypass:
            why_not = (f"the implementation or --build command names {bypass}, which a copy of {root} would not "
                       "redirect (an absolute path, or one leading out of it), so the copies would run the "
                       "originals; use paths relative to the config, inside that directory")
        elif os.path.dirname(root) == root or root == os.path.expanduser("~"):
            why_not = f"the files to mutate and the config only share {root}"
        else:
            try:
                workspace_mod.plan_size(root, [p for c in candidates for p in c.texts])
            except workspace_mod.TooLarge as e:
                why_not = str(e)
        if why_not:
            print(f"note: trying mutants one at a time: {why_not}", file=sys.stderr)
            workers_n = 1
    if workers_n > 1:
        runner.set_jobs(max(1, jobs // workers_n))

    # A mutant can loop forever (a loop bound pushed past its end), so allow
    # each one a generous multiple of the unmutated run, not the full timeout;
    # with several at once, each runs on fewer processes and shares the CPU.
    per_mutant = min(st.timeout, max(5.0, 10 * baseline_time) * workers_n)
    # An exhaustive run already holds the smallest killing input; random ones are
    # shrunk, for hand-written bugs by default (they are few), for every mutant with --shrink-all.
    random_cases = args.sample is not None and not args.no_shrink

    def make_worker(base: str, path: Any) -> mutate_mod.Worker:
        """The check and build, run in `base` (the config's directory or its copy)."""
        checker = Checker(st.domain, st.semantics_cmd, st.judge_cmd, base, per_mutant, st.checker.precondition)

        def check(locate: bool, shrink_example: bool) -> mutate_mod.Outcome:
            try:
                m, r, still_known = split_known(*checker.run(impl_cmd, cases, semantics, locate=locate))
            except SubjectError as e:
                status = "timeout" if e.kind == "timeout" else "crashed"
                # The first line says what happened; the last one of stderr
                # usually says why (an exception raised when the module loads).
                lines = [line for line in str(e).splitlines() if line.strip()]
                detail = lines[0] + (f" ... {lines[-1].strip()}" if len(lines) > 1 else "")
                return mutate_mod.Outcome(status, detail, e.case["input"] if e.case else None)
            if m or r:
                first = min(m or r, key=size_of)
                what = f"{len(m)} mismatches" if m else f"{len(r)} rejections"
                if random_cases and (shrink_example or args.shrink_all):
                    # Greedy shrinking depends on where it starts: shrink a few of the
                    # smallest killing inputs, of both kinds, and keep the smallest result.
                    new_only = ((lambda fs, k: baseline.split(args.impl, fs, k)[0]) if baseline is not None else None)
                    original_size = size_of(first)[0]   # before shrinking adds "shrunk" to the same dict
                    starts = []
                    for kind, fs in (("mismatch", m), ("rejection", r)):
                        picked = sorted(fs, key=size_of)[:MUTANT_SHRINK_STARTS]
                        if picked:
                            checker.shrink(impl_cmd, picked, kind, new_only=new_only)
                            starts.extend(picked)
                    best = min(starts, key=size_of)
                    if "shrunk" in best and size_of(best)[0] < original_size:
                        return mutate_mod.Outcome("killed", what, best["shrunk"]["input"], True)
                return mutate_mod.Outcome("killed", what, first["input"])
            # No new failure, but known ones gone: the mutant changed behavior the
            # check sees (often it fixes a known bug), so it is detected.
            gone = known_ids - still_known
            if gone:
                example = min((case_by_id[i] for i in gone), key=lambda c: (len(_json(c["input"])), c["id"]))
                return mutate_mod.Outcome("fixes-known", f"{len(gone)} known differences no longer occur",
                                          example["input"])
            return mutate_mod.Outcome("survived", "", None)

        build = None
        if args.build:
            def build() -> Optional[str]:
                proc = subprocess.run(shlex.split(args.build), cwd=base, capture_output=True, text=True)
                if proc.returncode == 0:
                    return None
                return "build failed: " + _build_error(proc)

        return mutate_mod.Worker(path, check, build)

    def progress(k: int, n: int) -> None:
        if sys.stderr.isatty():
            print(f"\r  mutant {k + 1}/{n}", end="", file=sys.stderr, flush=True)

    local = make_worker(st.base, lambda p: p)
    if workers_n == 1:
        results = mutate_mod.run(candidates, local.check, local.build, progress)
    else:
        files = sorted({p for c in candidates for p in c.texts})
        with workspace_mod.Copies(root, workers_n, files, fresh_builds=bool(args.build)) as copies:
            workers = [make_worker(copies.path(i, st.base), lambda p, i=i: copies.path(i, p))
                       for i in range(workers_n)]
            stray = mutate_mod.unredirected(files, workers[0], local)
            if stray is None:
                results = mutate_mod.run(candidates, workers[0].check, workers[0].build, progress, workers)
        if stray is not None:
            print(f"note: trying mutants one at a time: in a copy of {root}, the check still runs the original "
                  f"{os.path.relpath(stray)} (a link or a loader leads back to it)", file=sys.stderr)
            workers_n = 1
            runner.set_jobs(jobs)
            results = mutate_mod.run(candidates, local.check, local.build, progress)
    if sys.stderr.isatty():
        print("\r" + " " * 30 + "\r", end="", file=sys.stderr)

    counts = {s: sum(1 for r in results if r["status"] == s)
              for s in ("killed", "crashed", "timeout", "fixes-known", "survived", "invalid", "equivalent")}
    valid = (counts["killed"] + counts["crashed"] + counts["timeout"] + counts["fixes-known"]
             + counts["survived"])
    detected = valid - counts["survived"]
    score = 100.0 * detected / valid if valid else 100.0
    survivors = [r for r in results if r["status"] == "survived"]
    unreached = sum(1 for r in survivors if r["reach"]["reached"] is False)
    reached = sum(1 for r in survivors if r["reach"]["reached"] is True)

    # Mutants that make known differences disappear: often a fix for a known
    # bug, worth reading; the input shows one of the differences it removes.
    for r in results:
        if r["status"] == "fixes-known" and not r.get("patch"):
            print(f'FIXES     {r["path"]}:{r["line"]}:{r["column"]}  {r["label"]}: {r["detail"]}')
            print(f'          e.g. {_json(r["example"])}')
            before, after = str(r["before"]).strip(), str(r["after"]).strip()
            print(f"  - {before}" if before else "  (lines inserted here)")
            print(f"  + {after}" if after else "  (lines deleted)")
    # Every hand-written bug the check caught, with the (shrunk) input that shows it.
    for r in results:
        if r.get("patch") and r["status"] != "survived":
            print(f'{r["status"].upper():<9} {r["label"]}')
            if "example" in r:
                note = " (shrunk)" if r.get("exampleShrunk") else ""
                print(f'          e.g. {_json(r["example"])}{note}')
            elif r["status"] in ("invalid", "equivalent"):
                print(f'          {r["detail"]}')
    # Survivors grouped by what to do about them: reached ones first, as they
    # point at a missing input, field or judge rule.
    groups = [
        ("reached", lambda r: r["reach"]["reached"] is True,
         "cases run these lines, but none shows the change: the domain may lack the input that would "
         "(other values, longer lists), observe may miss the field, the judge may be too lenient, or they "
         "are equivalent"),
        ("not reached", lambda r: r["reach"]["reached"] is False,
         "no case runs these lines: widen the domain, unless they cannot be reached through the interface "
         "being checked (then they are equivalent)"),
        ("reach unknown", lambda r: r["reach"]["reached"] is None,
         "lines run when the code loads (definitions, class attributes, module constants), or the probe "
         "could not be inserted: decide by reading them"),
    ]
    for name, member, why in groups:
        group = [r for r in survivors if member(r)]
        if not group:
            continue
        print(f"SURVIVED  {len(group)} {name}: {why}")
        for r in group:
            print(f'  {r["path"]}:{r["line"]}:{r["column"]}  {r["label"]}')
            reach = r["reach"]
            if reach.get("detail") and (reach["reached"] is None or "statement" in str(reach["detail"])):
                print(f'    reach {reach["detail"]}')     # unknown, or judged by the enclosing statement
            if "example" in reach:
                print(f'    e.g. {_json(reach["example"])}')
            before, after = str(r["before"]).strip(), str(r["after"]).strip()
            print(f"    - {before}" if before else "    (lines inserted here)")
            print(f"    + {after}" if after else "    (lines deleted)")
    if not results:
        print("no mutants: nothing in the given source lines matches a mutation operator")
    print(f"mutants   {args.impl}: the check kills {detected} of {valid} valid mutants ({score:.0f}%) on {scope}")
    fixes = f'removed known differences {counts["fixes-known"]}, ' if counts["fixes-known"] else ""
    print(f'          killed {counts["killed"]}, crashed {counts["crashed"]}, timed out {counts["timeout"]}, {fixes}'
          f'survived {counts["survived"]} (reached {reached}, not reached {unreached}, '
          f'reach unknown {counts["survived"] - reached - unreached}); '
          f'invalid {counts["invalid"]}, equivalent {counts["equivalent"]}')

    if args.report:
        report = {"run": {**_run_info(args, st, len(cases)), "jobs": jobs, "workers": workers_n,
                          "implementation": args.impl, "command": impl_cmd,
                          "sources": args.source or [], "patches": args.patch or [], "build": args.build,
                          "baseline": os.path.abspath(args.baseline) if args.baseline else None,
                          "mutantTimeout": per_mutant},
                  "score": {**counts, "valid": valid, "detected": detected, "percent": round(score, 1)},
                  "mutants": results}
        with open(args.report, "w", encoding="utf-8") as f:
            f.write(_json(report, indent=2) + "\n")
    if args.min_score is not None and score < args.min_score:
        return 1
    return 0


def cmd_trace(args: argparse.Namespace) -> int:
    if args.action == "view":
        model = args.model
        if not model:
            beside = os.path.join(os.path.dirname(os.path.abspath(args.file)), "lean")
            model = [beside] if os.path.isdir(beside) else []
        rules_file = args.rules
        if rules_file is None:
            beside = os.path.join(os.path.dirname(os.path.abspath(args.file)), "RULES.md")
            rules_file = beside if os.path.isfile(beside) else None
        data = view_mod.build(args.file, args.root, model, rules_file)
        out = args.out or os.path.splitext(args.file)[0] + ".html"
        with open(out, "w", encoding="utf-8") as f:
            f.write(view_mod.render(data))
        entries = data["entries"]
        unmatched = [e["semantics"] for e in entries if not e["decls"]]
        print(f"wrote {out}: {len(entries)} entries, {len(data['decls'])} Lean declarations "
              f"from {', '.join(model) or 'no model files (give --model)'}, "
              f"{len(data['rules'])} rules from {rules_file or 'no rules file (give --rules)'}")
        if unmatched:
            print(f"note: {len(unmatched)} entries have no Lean declaration (name them with \"model\": [...]): "
                  + "; ".join(unmatched[:5]) + (" ..." if len(unmatched) > 5 else ""))
        return 0
    if args.action == "pin":
        entries = trace_mod.pin(args.file, args.root, force=args.force)
        changed = [e for e in entries if e["status"] == "changed"]
        # Show where each span starts and ends, so an off-by-one span is visible.
        for e in entries:
            first, last = e["first"], e["last"]
            label = {"new": "pinned ", "same": "same   ", "moved": "moved  ", "changed": "CHANGED"}[e["status"]]
            where = f'{e["path"]}:{e["lines"][0]}-{e["lines"][1]}'
            if e["status"] == "moved":
                where += f' (was {e["from"][0]}-{e["from"][1]})'
            if "suggest" in e:
                where += f' (the pinned text is now at lines {e["suggest"][0]}-{e["suggest"][1]})'
            print(f'{label} {e["semantics"]}  {where}')
            print(f"  first: {first}")
            if e["lines"][1] > e["lines"][0]:
                print(f"  last:  {last}")
        if changed and not args.force:
            print(f"not pinned: {len(changed)} span(s) changed since they were pinned. Re-read the semantic "
                  "model against them (and fix their lines if the code grew or shrank), then pin with --force")
            return 1
        print(f"pinned {len(entries)} entries")
        return 0
    drifted = trace_mod.check(args.file, args.root)
    for d in drifted:
        print(f'{"MOVED " if d.get("moved") else "DRIFT "} {d["semantics"]}  {d["path"]}: {d["reason"]}')
    changed = [d for d in drifted if not d.get("moved")]
    if not drifted:
        print("ok     every traced source span matches its pinned hash")
    elif not changed:
        print("ok     the traced text is unchanged, but some of it moved: run smh trace pin to record the new lines")
    return 1 if changed else 0


def cmd_model(args: argparse.Namespace) -> int:
    if args.action == "init":
        made = model_mod.init(args.dir or model_mod.DEFAULT_DIR, args.smh, args.name)
        rel = os.path.relpath(made["dir"])
        print(f"created {rel}/ ({', '.join(made['files'])}): package {made['package']}, library {made['lib']}")
        print(f"  Smh library: {os.path.relpath(made['smh']) if made['smh'] else 'git dependency (no local copy found; give --smh DIR)'}")
        print("  next: `smh model status` lists the units, the lines each one needs to import it, and the "
              "types and fields to move into it")
        return 0
    data = model_mod.status(args.dir or ".", args.model, args.min_units, check=args.check)
    lines, code = model_mod.report(data, args.show)
    print("\n".join(lines))
    return code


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
    p.add_argument("--precondition", metavar="COMMAND", help='use this precondition command instead of the config\'s')
    p.add_argument("--observe", metavar="FIELDS",
                   help="compare these output fields (comma-separated) instead of the domain's \"observe\"")
    p.add_argument("--timeout", type=float,
                   help=f'seconds each subject run may take (default: the config\'s "timeout", '
                        f'else {DEFAULT_TIMEOUT:g})')
    p.add_argument("--no-shrink", action="store_true",
                   help="do not shrink counterexamples found among random cases")
    p.add_argument("--batch", type=int, metavar="N",
                   help=f"send cases to the subjects N at a time (default {DEFAULT_BATCH})")
    p.add_argument("--baseline", metavar="REPORT",
                   help="a report from an earlier check: failures in it (same input, same answers) are known "
                        "and do not fail this run")
    p.add_argument("--jobs", type=int, metavar="N",
                   help=f'run up to N copies of a subject at once on runs of {runner.MIN_CHUNK * 2}+ cases '
                        f'(default: the config\'s "jobs", else {runner.DEFAULT_JOBS}, from the CPU count; '
                        '1 runs one at a time)')
    p.add_argument("--fail-fast", action="store_true",
                   help="stop at the first implementation that fails, without shrinking "
                        "(for quick runs in CI)")
    p.add_argument("--coverage", action="append", metavar="FILE[:START-END]",
                   help="report which lines of this source file (optionally only lines START-END) the checked "
                        "cases ran (repeatable; @LIST reads specs from a file). Python and Node are measured "
                        "as they are; compiled code needs LLVM source-based coverage and --coverage-object")
    p.add_argument("--coverage-object", action="append", metavar="FILE",
                   help="an instrumented binary or library holding the --coverage code built with LLVM "
                        "source-based coverage (repeatable)")
    add_sampling(p)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("mutate", help="measure how strong a check is: how many small changes to the code it catches")
    p.add_argument("config")
    p.add_argument("--impl", metavar="NAME", help="the implementation to mutate (needed when the config has several)")
    p.add_argument("--source", action="append", metavar="FILE[:START-END]",
                   help="a source file of that implementation to mutate, optionally only lines START-END "
                        "(repeatable; relative to where smh runs). It is changed in place and always restored. "
                        "@LIST reads such specs from a file, one per line.")
    p.add_argument("--patch", action="append", metavar="DIFF",
                   help="a hand-written bug as a unified diff (repeatable), applied like a mutant; "
                        "text before the diff is its description")
    p.add_argument("--no-shrink", action="store_true",
                   help="do not shrink the inputs that kill hand-written bugs among random cases")
    p.add_argument("--shrink-all", action="store_true",
                   help="also shrink the killing input of every generated mutant (slower)")
    p.add_argument("--build", metavar="COMMAND",
                   help="run this in the config's directory after each change; a failure marks the mutant "
                        "invalid (Python, JavaScript and C are syntax-checked without it)")
    p.add_argument("--max", type=int, help="try at most this many generated mutants")
    p.add_argument("--min-score", type=float, metavar="PERCENT", help="exit 1 when fewer mutants are killed")
    p.add_argument("--baseline", metavar="REPORT",
                   help="known failures from an earlier check report: the check passes if nothing else fails, "
                        "and a mutant counts as detected only by new failures")
    p.add_argument("--report", help="write every mutant and its outcome to this JSON file")
    p.add_argument("--domain", help='use this domain file instead of the config\'s "domain"')
    p.add_argument("--semantics", metavar="COMMAND", help="use this semantic model command instead of the config's")
    p.add_argument("--judge", metavar="COMMAND", help="use this judge command instead of the config's")
    p.add_argument("--precondition", metavar="COMMAND", help="use this precondition command instead of the config's")
    p.add_argument("--observe", metavar="FIELDS",
                   help="compare these output fields (comma-separated) instead of the domain's \"observe\"")
    p.add_argument("--timeout", type=float, help="seconds the unmutated check may take")
    p.add_argument("--jobs", type=int, metavar="N",
                   help=f'run up to N copies of a subject at once on runs of {runner.MIN_CHUNK * 2}+ cases '
                        f'(default: the config\'s "jobs", else {runner.DEFAULT_JOBS}, from the CPU count; '
                        '1 runs one at a time)')
    p.add_argument("--batch", type=int, metavar="N",
                   help=f"send cases to the subjects N at a time (default {DEFAULT_BATCH})")
    add_sampling(p)
    p.set_defaults(func=cmd_mutate)

    p = sub.add_parser("trace", help="pin, check or view the source spans a semantic model was written from")
    p.add_argument("action", choices=["pin", "check", "view"])
    p.add_argument("file")
    p.add_argument("--root", default=".", help="checkout of the code under test (default: current directory)")
    p.add_argument("--force", action="store_true",
                   help="pin: also re-pin spans whose text changed (after re-reading the model against them)")
    p.add_argument("--model", action="append", metavar="PATH",
                   help="view: Lean files or directories of the model (default: lean/ next to the trace file)")
    p.add_argument("--rules", metavar="FILE",
                   help="view: the Markdown file of numbered rules (default: RULES.md next to the trace file)")
    p.add_argument("--out", metavar="FILE", help="view: the HTML file to write (default: the trace file with .html)")
    p.set_defaults(func=cmd_trace)

    p = sub.add_parser("model", help="create the shared Lean model the units import, or list units not tied to it")
    p.add_argument("action", choices=["init", "status"])
    p.add_argument("dir", nargs="?",
                   help=f"init: where to create the shared model (default: {model_mod.DEFAULT_DIR}); "
                        "status: the project to read (default: current directory)")
    p.add_argument("--smh", metavar="DIR", help="init: your copy of the Smh library (default: found nearby, else git)")
    p.add_argument("--name", help="init: the Lean library name (default: from the folder name)")
    p.add_argument("--model", metavar="DIR",
                   help=f"status: the shared model's package (default: {model_mod.DEFAULT_DIR}/ in the project)")
    p.add_argument("--min-units", type=int, default=model_mod.MIN_UNITS,
                   help=f"status: how many units make a field or type recurring (default {model_mod.MIN_UNITS})")
    p.add_argument("--show", type=int, default=10, help="status: rows shown per section (default 10)")
    p.add_argument("--check", action="store_true",
                   help="status: build each unit with refinements and report those resting on sorry or other axioms")
    p.set_defaults(func=cmd_model)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (DomainError, SubjectError, OSError, ValueError, KeyError) as e:
        print(f"smh: {e}", file=sys.stderr)
        return 2
