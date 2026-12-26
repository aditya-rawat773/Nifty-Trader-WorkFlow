"""Run the registered sweep study on explicit offline archives."""
import argparse
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from ..agents import Capability, review
from ..data import OPTION_EVIDENCE_BLOCKERS, local_spot_paths, read_dataset
from ..execution import EXECUTION_VERSION, FEE_VERSION, SCENARIOS, ExecutionRules, RiskPolicy
from ..legacy import N, ROOT
from ..levels import ZoneRules
from ..models import timestamp
from ..records import Records, canonical, checksum
from ..replay import build_replay, run_variant
from ..statistics import add_months, folds, paired, summarize
from ..strategy import STRATEGY, VARIANTS, SweepRules, filter_signal

HYPOTHESIS = "Each standalone S/R filter improves net INR per session over LS-001 with comparable execution."
STUDY_END = date(2026, 11, 3)
STUDY_START = date(2024, 11, 4)


def source_version():
    try:
        git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, capture_output=True, check=True)
        commit = git.stdout.strip() or "unknown"
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"
    paths = sorted((ROOT / "quant_research").rglob("*.py"))
    paths.extend(ROOT / name for name in ("lib/niftyopt.py", "skills/trader-analysis/ta.py", "skills/trader-risk/check.py"))
    files = {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in paths}
    return {"git_commit": commit, "source_checksum": checksum(files)}


def run_matrix(replay, data, start, end, sweep, execution, risk, seed, variants, *, detailed=True):
    raw, summaries, comparisons = {}, {}, {}
    for scenario in SCENARIOS:
        rows = {variant: run_variant(replay, data, start, end, variant, sweep, execution, risk, scenario)
                for variant in variants}
        raw[scenario.name] = rows
        summaries[scenario.name] = {v: summarize(r, seed, detailed=detailed) for v, r in rows.items()}
        if "LS-001" in rows:
            base = rows["LS-001"]
            comparisons[scenario.name] = {v: paired(base["trades"], r["trades"], base["sessions"], seed)
                                          for v, r in rows.items() if v != "LS-001"}
    return raw, summaries, comparisons


def red_team(full, target_r):
    issues = set()
    for variants in full.values():
        for result in variants.values():
            if result["unresolved"]:
                issues.add("At least one position had no supported exit; its P&L is unresolved.")
            if not result["trades"]:
                issues.add("At least one variant/scenario has zero completed trades.")
            ids = set()
            previous = None
            for t in result["trades"]:
                if not (t.signal_at <= t.order_at < t.entry.available_at <= t.trigger_at <= t.exit.available_at
                        and t.entry.available_at.date() == t.exit.available_at.date()):
                    issues.add("Execution timeline violates event ordering or session isolation.")
                if t.signal_id in ids or (previous and previous > t.entry.available_at):
                    issues.add("Duplicate order or overlapping position detected.")
                if t.reason == "net_target" and t.net + 0.01 < target_r * t.planned_risk:
                    issues.add("Recorded target exit fell below planned net R.")
                ids.add(t.signal_id)
                previous = t.exit.available_at
    return sorted(issues)


def experiment(data, start, end, sweep, zones, execution, risk, *, mode, seed, variants,
               replay_days=(), sensitivity=False, boundary_pools=False, screen_spot=False, advisor=None):
    perturbations = ({"spot_premium_sensitivity": 0.35}, {"spot_premium_sensitivity": 0.65},
                     {"zone_width": 3}, {"zone_width": 8}, {"confluence_distance": 3}, {"confluence_distance": 8})
    config = {"strategy": STRATEGY, "strategy_version": 1, "sweep": sweep, "zones": zones,
              "execution": execution, "risk": risk, "scenarios": SCENARIOS, "variants": variants,
              "mode": mode, "start": start, "end": end, "seed": seed, "sensitivity": perturbations if sensitivity else (),
              "replay_days": replay_days, "boundary_pools": boundary_pools, "screen_spot": screen_spot,
              "execution_model": EXECUTION_VERSION, "fee_schedule": FEE_VERSION}
    version = source_version()
    configuration_checksum = checksum(config)
    key = checksum({"source": version, "configuration": configuration_checksum, "dataset_id": data.dataset_id,
                    "advisor": None if advisor is None else advisor.identity})
    coverage = data.report(start, end, execution.mode)
    plan, holdout = folds(start, end)
    results = {"folds": plan, "nominal_holdout": holdout, "holdout_independent": False,
               "full": {}, "summary": {}, "comparisons": {}, "walk_forward": [], "sensitivity": [], "spot_screen": None}
    blocked = bool(coverage["blockers"])
    spot_blockers = set(coverage["blockers"]) - OPTION_EVIDENCE_BLOCKERS
    replay = ()
    if (mode != "audit" and not blocked) or ((screen_spot or replay_days) and not spot_blockers):
        replay = tuple(build_replay(data, end, sweep, zones, boundary_pools=boundary_pools, start=start,
                                    history_days=replay_days))
    if screen_spot and replay:
        signals = [signal for frame in replay for signal in frame.signals]
        results["spot_screen"] = {
            "eligible_sessions": len(replay),
            "candidate_sweeps": sum(len(frame.candidates) if frame.bars else frame.candidates for frame in replay),
            "confirmed_setups": len(signals), "confirmation_rejections": dict(
                Counter(rejection.reason for frame in replay for rejection in frame.rejected)),
            "passing_filters": {v: sum(filter_signal(signal, v, sweep) is None for signal in signals) for v in variants},
        }
    if mode != "audit" and not blocked:
        full, summary, comparisons = run_matrix(replay, data, start, end, sweep, execution, risk, seed, variants)
        results.update(full=full, summary=summary, comparisons=comparisons)
        if mode == "walk_forward":
            periods = [(fold["start"], fold["end"], "validation") for fold in plan]
            if holdout:
                periods.append((holdout["start"], holdout["end"], "retrospective_holdout"))
            for a, b, label in periods:
                raw, metrics, pairs = run_matrix(replay, data, a, b, sweep, execution, risk, seed, variants, detailed=False)
                results["walk_forward"].append({"start": a, "end": b, "role": label, "summary": metrics,
                                                "comparisons": pairs, "integrity_findings": red_team(raw, sweep.target_r)})
        if sensitivity:
            for settings in perturbations:
                altered = replace(execution, sensitivity=settings.get("spot_premium_sensitivity", execution.sensitivity))
                sweep_run = replace(sweep, near=settings.get("confluence_distance", sweep.near))
                zone_run = replace(zones, width=settings.get("zone_width", zones.width))
                frames = replay
                if sweep_run != sweep or zone_run != zones:
                    frames = tuple(build_replay(data, end, sweep_run, zone_run, boundary_pools=boundary_pools, start=start))
                raw, metrics, pairs = run_matrix(frames, data, start, end, sweep_run, altered, risk, seed, variants,
                                                 detailed=False)
                results["sensitivity"].append({"parameter": settings, "summary": metrics, "comparisons": pairs,
                                               "integrity_findings": red_team(raw, sweep.target_r)})
    issues = red_team(results["full"], sweep.target_r)
    completed = any(r["trades"] for v in results["full"].values() for r in v.values())
    quote_results = completed and execution.mode == "quotes" and data.provenance.get("options") == "Dhan v2"
    evidence = {Capability.HYPOTHESIS: HYPOTHESIS, Capability.CONFIG: config, Capability.COVERAGE: coverage,
                Capability.RESULTS: {"integrity_findings": issues, "has_executable_outcomes": quote_results,
                                     "summary": results["summary"], "comparisons": results["comparisons"]}}
    status = "blocked_data" if blocked else "audit_only" if mode == "audit" else "retrospective_provisional"
    record = {"experiment_id": key, **version, "configuration_checksum": configuration_checksum,
              "configuration": config, "hypothesis": HYPOTHESIS, "data_quality": coverage,
              "results": results, "status": status, "validation_decision": "promotion_withheld",
              "execution_evidence": "synthetic" if data.provenance.get("options") == "synthetic" else execution.mode,
              "agent_findings": review(key, evidence, advisor=advisor), "timezone": "Asia/Kolkata",
              "provisional_assumptions": ["Cost components are estimated and rounded in aggregate.",
                                          "Scenario slippage/impact and stop sensitivity are fixed assumptions."]}
    artifacts = tuple(frame for frame in replay if frame.bars)
    return record, artifacts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strategy", choices=(STRATEGY,), default=STRATEGY)
    parser.add_argument("--period-months", type=int, default=24)
    parser.add_argument("--end", type=date.fromisoformat, default=STUDY_END)
    parser.add_argument("--target-r", type=float, default=2)
    parser.add_argument("--mode", choices=("audit", "full", "walk_forward"), default="walk_forward")
    parser.add_argument("--spot", action="append", type=Path)
    parser.add_argument("--sessions", type=Path, default=ROOT / "research/nse-sessions-2024-2026.json")
    parser.add_argument("--options", type=Path)
    parser.add_argument("--execution", choices=("quotes", "candles"), default="quotes")
    parser.add_argument("--stop-model", choices=("SPOT_STRUCTURE_STOP", "FIXED_PREMIUM_STOP"), default="SPOT_STRUCTURE_STOP")
    parser.add_argument("--seed", type=int, default=20261104)
    parser.add_argument("--output", type=Path, default=ROOT / "research/data/quant-experiments")
    parser.add_argument("--replay-day", action="append", default=[], type=date.fromisoformat)
    parser.add_argument("--sensitivity", action="store_true")
    parser.add_argument("--screen-spot", action="store_true", help="Record historical signal counts without inferring option fills")
    parser.add_argument("--role-flip", action="store_true", help="Run a separate role-flip comparison")
    parser.add_argument("--zone-pools", action="store_true", help="Separate opt-in boundary-pool experiment")
    parser.add_argument("--suspend-at", type=timestamp)
    args = parser.parse_args(argv)
    if not 1 <= args.period_months <= 24 or not 0 < args.target_r <= 10:
        parser.error("Use 1–24 months and a positive target R no greater than 10")
    start = add_months(args.end + timedelta(days=1), -args.period_months)
    if start < STUDY_START or args.end > STUDY_END:
        parser.error("Evaluation dates must lie within the registered study")
    if any(not start <= d <= args.end for d in args.replay_day):
        parser.error("Replay dates must be in the evaluation period")
    if args.sensitivity and args.stop_model != "SPOT_STRUCTURE_STOP":
        parser.error("Spot sensitivity applies only to the spot structure stop")
    spot = args.spot or local_spot_paths(ROOT, Path(N.path("cache/history-5m.json")))
    try:
        data = read_dataset(spot, args.sessions, args.options)
        record, replay = experiment(data, start, args.end, SweepRules(target_r=args.target_r), ZoneRules(),
                                    ExecutionRules(mode=args.execution, stop_model=args.stop_model),
                                    RiskPolicy(emergency_at=args.suspend_at), mode=args.mode, seed=args.seed,
                                    variants=("LS-001", "ROLE_FLIP") if args.role_flip else VARIANTS,
                                    replay_days=tuple(sorted(set(args.replay_day))), sensitivity=args.sensitivity,
                                    boundary_pools=args.zone_pools, screen_spot=args.screen_spot)
        path = Records(args.output).save(record, replay)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print(f"Input or artifact error — {error}", file=sys.stderr)
        return 1
    print(canonical({"experiment_id": record["experiment_id"], "status": record["status"], "record": str(path),
                     "blockers": record["data_quality"]["blockers"],
                     "validation_decision": record["validation_decision"]}).decode())
    return 2 if record["status"] == "blocked_data" else 0


if __name__ == "__main__":
    sys.exit(main())
