"""Normalize explicit Dhan archives and report evidence quality before replay."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
import json

from .models import Bar, Contract, Quote, Session, timestamp


OPTION_EVIDENCE_BLOCKERS = frozenset((
    "historical_contract_master_missing", "historical_contract_master_coverage_unverified",
    "historical_quotes_missing", "identified_option_candles_missing",
))


def local_spot_paths(root, recent):
    archives = (root / "research/data/nifty5m.json", Path.home() / "dayT/nifty-trader/research/data/nifty5m.json")
    primary = next((path for path in archives if path.is_file()), None)
    return [path for path in (primary, recent) if path is not None and path.is_file()]


@dataclass(frozen=True)
class OptionBar:
    security_id: str
    bar: Bar
    volume: int

    def __post_init__(self):
        if type(self.volume) is not int or self.volume < 0:
            raise ValueError("Invalid historical candle volume")


@dataclass(frozen=True)
class Dataset:
    dataset_id: str
    checksums: dict
    sessions: tuple[Session, ...]
    spot: dict
    contracts: tuple[Contract, ...]
    quotes: dict
    option_bars: dict
    provenance: dict
    issues: tuple[str, ...]

    def session_bars(self, session):
        return tuple(bar for bar in self.spot.get(session.day, ()) if session.opens <= bar.start < session.closes)

    def complete(self, session):
        bars = self.session_bars(session)
        return (tuple(bar.start for bar in bars) == session.starts()
                and all(bar.duration == session.step for bar in bars))

    def report(self, start, end, execution):
        expected = [s for s in self.sessions if start <= s.day <= end]
        missing = [s.day for s in expected if s.day not in self.spot]
        incomplete = [s.day for s in expected if s.day in self.spot and not self.complete(s)]
        expected_days = {s.day for s in expected}
        outside_hours = sum(len(self.spot.get(s.day, ())) - len(self.session_bars(s)) for s in expected)
        unexpected = sorted(day for day in self.spot if start <= day <= end and day not in expected_days)
        audit_issues = list(self.issues)
        warmup = self.sessions[0].day if self.sessions else start
        blockers = [issue for issue in audit_issues
                    if not issue.startswith(("invalid_spot_ohlc:", "duplicate_or_conflicting_spot_bar:"))
                    or warmup.isoformat() <= issue.split(":", 1)[1][:10] <= end.isoformat()]
        calendar = self.provenance.get("calendar_coverage")
        if not calendar or calendar[0] > start.isoformat() or calendar[1] < end.isoformat():
            blockers.append("exchange_calendar_period_unverified")
        if not expected or missing or incomplete or unexpected:
            blockers.append("calendar_or_spot_coverage_incomplete")
        if not self.contracts:
            blockers.append("historical_contract_master_missing")
        elif self.provenance.get("options") == "Dhan v2":
            master = self.provenance.get("master_coverage")
            if not master or master[0] > start.isoformat() or master[1] < end.isoformat():
                blockers.append("historical_contract_master_coverage_unverified")
        if not (self.quotes if execution == "quotes" else self.option_bars):
            blockers.append("historical_quotes_missing" if execution == "quotes" else "identified_option_candles_missing")
        return {"dataset_id": self.dataset_id, "checksums": self.checksums, "provenance": self.provenance,
                "eligible_sessions": len(expected), "complete_sessions": len(expected) - len(missing) - len(incomplete),
                "missing_spot_sessions": missing, "incomplete_spot_sessions": incomplete,
                "spot_dates_outside_calendar": unexpected, "excluded_outside_session_bars": outside_hours,
                "spot_sessions_loaded": len(self.spot),
                "spot_first_day": min(self.spot, default=None), "spot_last_day": max(self.spot, default=None),
                "historical_contract_rows": len(self.contracts), "quote_rows": sum(map(len, self.quotes.values())),
                "option_candle_rows": sum(map(len, self.option_bars.values())), "audit_issues": audit_issues, "blockers": blockers}


def calendar_rows(raw):
    if "sessions" in raw:
        return raw["sessions"]
    start = date.fromisoformat(raw["coverage_start"])
    end = date.fromisoformat(raw["coverage_end"])
    closed = set(raw["closed"])
    overrides = {day: (opens, closes) for day, opens, closes in raw["overrides"]}
    if (len(overrides) != len(raw["overrides"]) or closed.intersection(overrides)
            or any(not str(start) <= day <= str(end) for day in closed | overrides.keys())):
        raise ValueError("Invalid calendar exceptions")
    rows = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        iso = day.isoformat()
        if iso in overrides or (day.weekday() < 5 and iso not in closed):
            rows.append((iso, *overrides.get(iso, raw["regular_hours"])))
    return rows


def read_dataset(spot_paths, calendar_path=None, options_path=None):
    hashes, issues, spot, provenance = {}, [], {}, {}
    sessions, contracts, quotes, option_bars = [], [], [], []

    def read(path, name):
        raw = path.read_bytes()
        hashes[name] = sha256(raw).hexdigest()
        return json.loads(raw)

    for index, path in enumerate(spot_paths):
        raw = read(path, f"spot_{index}")
        rows = raw["bars"] if isinstance(raw, dict) else raw
        seen = set()
        for at, o, h, l, c in rows:
            start = timestamp(at)
            try:
                bar = Bar(start, o, h, l, c)
            except ValueError:
                issues.append(f"invalid_spot_ohlc:{start.isoformat()}")
                continue
            if bar.start in seen or (bar.start in spot and spot[bar.start] != bar):
                issues.append(f"duplicate_or_conflicting_spot_bar:{bar.start.isoformat()}")
            seen.add(bar.start)
            spot[bar.start] = bar
    if calendar_path:
        raw = read(calendar_path, "calendar")
        provenance["calendar"] = raw.get("source")
        if not provenance["calendar"]:
            issues.append("calendar_source_missing")
        coverage_start, coverage_end = raw.get("coverage_start"), raw.get("coverage_end")
        if coverage_start and coverage_end:
            provenance["calendar_coverage"] = [date.fromisoformat(v).isoformat() for v in (coverage_start, coverage_end)]
        provenance["calendar_sources"] = raw.get("sources", [])
        for day, opens, closes in calendar_rows(raw):
            d = date.fromisoformat(day)
            sessions.append(Session(d, datetime.combine(d, time.fromisoformat(opens)),
                                    datetime.combine(d, time.fromisoformat(closes))))
        if coverage_start and coverage_end and (coverage_end < coverage_start or
                any(not coverage_start <= s.day.isoformat() <= coverage_end for s in sessions)):
            issues.append("calendar_rows_outside_declared_coverage")
        if len({s.day for s in sessions}) != len(sessions):
            issues.append("duplicate_calendar_session")
    else:
        issues.append("exchange_session_calendar_missing")
    if options_path:
        raw = read(options_path, "options")
        provenance["options"] = raw.get("source")
        if raw.get("master_coverage"):
            first, last = (date.fromisoformat(v).isoformat() for v in raw["master_coverage"])
            provenance["master_coverage"] = [first, last]
        if raw.get("source") not in ("Dhan v2", "synthetic"):
            issues.append("unsupported_options_provenance")
        for row in raw.get("contracts", ()):
            contracts.append(Contract(**dict(row, expiry=date.fromisoformat(row["expiry"]),
                                            known_at=timestamp(row["known_at"]),
                                            valid_until=timestamp(row["valid_until"]))))
        for row in raw.get("quotes", ()):
            quotes.append(Quote(**dict(row, event_at=timestamp(row["event_at"]),
                                      available_at=timestamp(row["available_at"]))))
        for security_id, at, o, h, l, c, volume in raw.get("candles", ()):
            option_bars.append(OptionBar(security_id, Bar(timestamp(at), o, h, l, c), volume))
    contract_index = defaultdict(list)
    for contract in sorted(contracts, key=lambda c: (c.security_id, c.known_at)):
        earlier = contract_index[contract.security_id]
        if earlier and (earlier[-1].valid_until > contract.known_at
                        or (earlier[-1].strike, earlier[-1].expiry, earlier[-1].side)
                        != (contract.strike, contract.expiry, contract.side)):
            issues.append(f"overlapping_or_changed_contract_identity:{contract.security_id}")
        earlier.append(contract)
    for label, observations, get_time in (
        ("quote", quotes, lambda q: q.available_at), ("candle", option_bars, lambda b: b.bar.start)
    ):
        seen = set()
        for row in observations:
            key = (row.security_id, get_time(row))
            if key in seen:
                issues.append(f"duplicate_{label}_timestamp:{row.security_id}")
            seen.add(key)
            if row.security_id not in contract_index:
                issues.append(f"unidentified_{label}:{row.security_id}")
    identity = sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    return Dataset(identity, hashes, tuple(sorted(sessions, key=lambda s: s.day)),
                   group(sorted(spot.values(), key=lambda b: b.start), lambda b: b.start.date()),
                   tuple(contracts), group(sorted(quotes, key=lambda q: q.available_at), lambda q: q.security_id),
                   group(sorted(option_bars, key=lambda b: b.bar.start), lambda b: b.security_id),
                   provenance, tuple(sorted(set(issues))))


def group(items, key):
    grouped = defaultdict(list)
    for item in items:
        grouped[key(item)].append(item)
    return {k: tuple(rows) for k, rows in grouped.items()}
