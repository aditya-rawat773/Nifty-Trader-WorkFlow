"""Typed specialist workflow with a read-only advisory provider boundary."""
from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class Role(str, Enum):
    DIRECTOR = "research_director"
    SCIENTIST = "strategy_scientist"
    LEVELS = "support_resistance_analyst"
    RULES = "strategy_rules_engineer"
    DATA = "market_data_auditor"
    OPTIONS = "options_intelligence"
    VALIDATION = "backtesting_and_validation"
    RED_TEAM = "independent_red_team"


class Capability(str, Enum):
    HYPOTHESIS = "read_hypothesis"
    CONFIG = "read_configuration"
    COVERAGE = "read_data_quality"
    RESULTS = "read_results"
    REVIEW = "issue_review"


PERMISSIONS = {
    Role.DIRECTOR: frozenset(Capability),
    Role.SCIENTIST: frozenset((Capability.HYPOTHESIS, Capability.CONFIG, Capability.REVIEW)),
    Role.LEVELS: frozenset((Capability.CONFIG, Capability.REVIEW)),
    Role.RULES: frozenset((Capability.CONFIG, Capability.REVIEW)),
    Role.DATA: frozenset((Capability.COVERAGE, Capability.REVIEW)),
    Role.OPTIONS: frozenset((Capability.COVERAGE, Capability.CONFIG, Capability.REVIEW)),
    Role.VALIDATION: frozenset((Capability.CONFIG, Capability.RESULTS, Capability.REVIEW)),
    Role.RED_TEAM: frozenset((Capability.CONFIG, Capability.COVERAGE, Capability.RESULTS, Capability.REVIEW)),
}


@dataclass(frozen=True)
class ReviewInput:
    experiment_id: str
    role: Role
    evidence_json: str


@dataclass(frozen=True)
class Finding:
    role: Role
    status: str
    findings: tuple[str, ...]
    advisory: str | None = None


class Advisor(Protocol):
    identity: str

    def __call__(self, request: ReviewInput) -> str: ...


def access(role, capability, evidence):
    if capability not in PERMISSIONS[role]:
        raise PermissionError(f"{role.value} lacks {capability.value}")
    return evidence[capability]


def review(experiment_id, evidence, *, advisor: Advisor | None = None):
    from .records import canonical

    def task(role, findings, status="recorded"):
        visible = {capability.value: access(role, capability, evidence)
                   for capability in sorted(PERMISSIONS[role] - {Capability.REVIEW}, key=lambda c: c.value)}
        advisory = advisor(ReviewInput(experiment_id, role, canonical(visible).decode())) if advisor else None
        if advisory is not None and not isinstance(advisory, str):
            raise TypeError("Advisory provider must return text")
        return Finding(role, status, tuple(findings), advisory)

    result = access(Role.RED_TEAM, Capability.RESULTS, evidence)
    coverage = access(Role.DATA, Capability.COVERAGE, evidence)
    blockers = list(coverage["blockers"])
    issues = list(result["integrity_findings"])
    if not result["has_executable_outcomes"]:
        issues.append("No completed executable historical comparison.")
    issues.append("Requested period overlaps prior development and lacks a demonstrated untouched holdout.")
    return (
        task(Role.DIRECTOR, ["Registered comparison and separated deterministic decision from advisory text."]),
        task(Role.SCIENTIST, ["Compare each standalone filter with LS-001 in net INR per session and net R."]),
        task(Role.LEVELS, ["Review 2+2 confirmation, anchored higher frames and pre-sweep zone versions."]),
        task(Role.RULES, ["Review invalidation precedence, session boundaries and deterministic sizing."]),
        task(Role.DATA, blockers or ["Manifest, calendar and data shape checks passed."], "blocked" if blockers else "recorded"),
        task(Role.OPTIONS, ["Contract snapshots and fill evidence are required for executable comparison."]),
        task(Role.VALIDATION, ["Freeze configuration and use chronological evaluation with session-cluster inference."]),
        task(Role.RED_TEAM, issues, "withheld"),
        task(Role.DIRECTOR, ["Promotion withheld pending executable data and independent future validation."], "withheld"),
    )
