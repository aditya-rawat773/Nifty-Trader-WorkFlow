"""Offline descriptive session audit under LIQUIDITY-SESSION-RETEST-PLAN.md."""
import argparse
from collections import Counter
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from quant_research.data import local_spot_paths, read_dataset
from quant_research.legacy import N, SKILLS
from quant_research.review import session_screen
from quant_research.liquidity_patterns import FAMILIES

sys.path[:0] = [str(SKILLS / 'trader-analysis'), str(SKILLS / 'trader-liquidity')]
from sweep import outcome

ORDER = ('LS-SWEEP',) + FAMILIES


def observations(screen):
    groups = {}
    rows = [('LS-SWEEP', s, f"LS/{s['trade_number']}") for s in screen['confirmations']]
    rows += [(s['family'], s, s['pattern_id']) for s in screen['patterns']['confirmations']]
    for family, signal, identity in rows:
        key = (signal['confirmed_at'], signal['side'], signal['stop'])
        group = groups.setdefault(key, {'confirmed_at': key[0], 'side': key[1], 'stop': key[2],
                                        'families': [], 'signal_ids': [], 'pools': []})
        if family not in group['families']:
            group['families'].append(family)
        group['signal_ids'].append(identity)
        group['pools'].append(signal['pool'])
    return sorted(groups.values(), key=lambda g: (g['confirmed_at'], min(ORDER.index(f) for f in g['families']),
                                                 min(g['signal_ids'])))


def score(session, bars, group):
    at = datetime.fromisoformat(group['confirmed_at'])
    if at >= session.flat:
        return dict(group, blocked='at_or_after_flat_time')
    index = next((i for i, b in enumerate(bars) if b.start == at), None)
    if index is None or index == 0 or bars[index-1].end != at:
        return dict(group, blocked='missing_contiguous_entry_candle')
    entry, stop = bars[index].o, group['stop']
    direction = 1 if group['side'] == 'CE' else -1
    risk = direction * (entry - stop)
    if risk <= 0:
        return dict(group, blocked='entry_at_or_beyond_stop')
    setup = {'dir': 'long' if direction == 1 else 'short', 'entry': entry, 'stop': stop,
             'risk': risk, 'target_r': 2}
    result = outcome([b.as_ta() for b in bars], index-1, setup, flat_by=session.flat.time())
    end = bars[result['i']]
    return dict(group, entry_at=at.isoformat(), entry=entry, risk_points=risk,
                target=entry+direction*2*risk, exit=result['exit'], reason=result['why'],
                exit_bar_start=end.start.isoformat(), exit_bar_end=end.end.isoformat(),
                spot_R=result['R'], stress_R=result['R'] - 0.0004*entry/risk)


def summary(rows):
    usable = [r for r in rows if 'blocked' not in r]
    return {'observations': len(rows), 'eligible': len(usable),
            'outcomes': dict(Counter(r['reason'] for r in usable)),
            'sum_spot_R': sum(r['spot_R'] for r in usable),
            'sum_stress_R': sum(r['stress_R'] for r in usable)}


def audit(session, bars, screen):
    if tuple(b.start for b in bars) != session.starts():
        raise ValueError('Audit requires the complete regular-session candle grid')
    rows = [score(session, bars, g) for g in observations(screen)]
    open_until = session.opens
    for row in rows:
        at = datetime.fromisoformat(row['confirmed_at'])
        if 'blocked' in row:
            row['combined_taken'] = False
            row['combined_skip'] = row['blocked']
        elif at < open_until:
            row['combined_taken'] = False
            row['combined_skip'] = f'position_open_until_{open_until:%H:%M}'
        else:
            row['combined_taken'] = True
            open_until = datetime.fromisoformat(row['exit_bar_end'])
    return {'groups': rows, 'independent_inventory': summary(rows),
            'by_family': {f: summary([r for r in rows if f in r['families']]) for f in ORDER},
            'illustrative_combined': summary([r for r in rows if r['combined_taken']])}


def markdown(result):
    lines = [f"# Full liquidity retest — {result['day']}", '',
             'Retrospective Dhan NIFTY spot replay; next-open entries, original structure stops, 2R targets and 15:15 exit.',
             'Stop-first candle logic. No option fills or rupee P&L. Times are IST.', '',
             '| Confirmation | Family | Side | Pools | Entry | Stop | 2R target | Outcome | Exit candle | Spot R | Combined |',
             '|---|---|---|---:|---:|---:|---:|---|---|---:|---|']
    for r in result['audit']['groups']:
        if 'blocked' in r:
            lines.append(f"| {r['confirmed_at'][11:16]} | {' / '.join(r['families'])} | {r['side']} | {len(r['signal_ids'])} | — | {r['stop']:.2f} | — | {r['blocked']} | — | — | skipped |")
            continue
        lines.append(f"| {r['confirmed_at'][11:16]} | {' / '.join(r['families'])} | {r['side']} | {len(r['signal_ids'])} | {r['entry']:,.2f} | {r['stop']:,.2f} | {r['target']:,.2f} | {r['reason']} | {r['exit_bar_start'][11:16]}–{r['exit_bar_end'][11:16]} | {r['spot_R']:+.2f} | {'taken' if r['combined_taken'] else r['combined_skip']} |")
    lines += ['', '## Independent family inventory — may overlap', '',
              '| Family | Unique groups | Outcomes | Sum spot R | Sum stress R |', '|---|---:|---|---:|---:|']
    for f, s in result['audit']['by_family'].items():
        lines.append(f"| {f} | {s['eligible']} | {s['outcomes']} | {s['sum_spot_R']:+.2f} | {s['sum_stress_R']:+.2f} |")
    combined = result['audit']['illustrative_combined']
    lines += ['', '## Illustrative combined stream — one position at a time', '',
              f"{combined['eligible']} accepted groups; {combined['outcomes']}; spot {combined['sum_spot_R']:+.2f}R; stress {combined['sum_stress_R']:+.2f}R.", '',
              'Stress subtracts two basis points of entry price per leg, divided by spot risk. It is a fixed spot sensitivity assumption, not actual option costs.',
              'The inventory includes overlapping counterfactuals; its sum is not a portfolio return. The combined stream has no option risk gates or daily trade cap and is not an enabled trading policy.',
              'One already-inspected session cannot validate an edge. No thresholds were selected from these outcomes and the prospective directional-close study was not scored.', '',
              f"Source: {result['source_commit']}. Plan: research/LIQUIDITY-SESSION-RETEST-PLAN.md."]
    return '\n'.join(lines)+'\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--day', required=True, type=date.fromisoformat)
    parser.add_argument('--spot', action='append', type=Path)
    parser.add_argument('--sessions', type=Path, default=ROOT/'research/nse-sessions-2024-2026.json')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args(argv)
    paths = args.spot or local_spot_paths(ROOT, Path(N.path('cache/history-5m.json')))
    data = read_dataset(paths, args.sessions)
    session = next(s for s in data.sessions if s.day == args.day)
    if session.closes > N.now_ist():
        raise ValueError('A complete closed session is required')
    screen = session_screen(data, args.day, include_patterns=True)
    try:
        commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True,
                                         stderr=subprocess.DEVNULL).strip() or 'unknown'
    except (OSError, subprocess.CalledProcessError):
        commit = 'unknown'
    result = {'day': str(args.day), 'source_commit': commit, 'data_checksums': data.checksums,
        'source_checksums': {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in (
            Path(__file__), ROOT/'quant_research/liquidity_patterns.py', ROOT/'quant_research/replay.py',
            ROOT/'quant_research/review.py', SKILLS/'trader-liquidity/sweep.py',
            ROOT/'research/LIQUIDITY-SESSION-RETEST-PLAN.md')},
        'screen': screen, 'audit': audit(session, data.session_bars(session), screen)}
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output/'retest.json').write_text(json.dumps(result, indent=2, default=str)+'\n')
    (args.output/'retest.md').write_text(markdown(result))
    print(markdown(result))
    print('Saved:', args.output/'retest.md')
    return 0


if __name__ == '__main__':
    sys.exit(main())
