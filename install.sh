#!/bin/bash
# Install the NIFTY options paper-trading skills into ~/.claude/skills.
# Each skill folder gets its own script, its SKILL.md and a copy of lib/niftyopt.py.
# Any other trader-* skills there (e.g. the original US ones) are copied to a dated backup first.
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
SKILLS="trader-scanner trader-analysis trader-level trader-liquidity trader-sweep-day trader-entry trader-exit trader-timemachine trader-budget trader-risk trader-broker trader-alerts"
RETIRED="trader-analyst trader-news trader-pelosi"   # US-only (SEC EDGAR, Congress trades) or Dhan PREMIUM-only (news)

mkdir -p "$DEST"
# back up trader-* skills that are not from this project (ours carry niftyopt.py and are rebuilt from source)
existing=$(for d in $(find "$DEST" -maxdepth 1 -type d -name 'trader-*' | sort); do
  [ -f "$d/niftyopt.py" ] || echo "$d"; done)
if [ -n "$existing" ]; then
  backup="$HOME/.claude/trader-skill-backup-$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$backup"
  for d in $existing; do cp -Rp "$d" "$backup/"; done
  echo "backed up $(echo "$existing" | wc -l | tr -d ' ') skills to $backup"
fi

for s in $SKILLS; do
  rm -rf "${DEST:?}/$s"
  mkdir -p "$DEST/$s"
  find "$SRC/skills/$s" -maxdepth 1 -type f ! -name '*.pyc' -exec cp {} "$DEST/$s/" \;
  cp "$SRC/lib/niftyopt.py" "$DEST/$s/"
  echo "installed $s"
done

# The sweep-day recap uses the same research rules and dated session calendar as the source runner.
if [ -d "$SRC/quant_research" ]; then
  mkdir -p "$DEST/trader-liquidity/quant_research/experiments" "$DEST/trader-liquidity/research"
  cp "$SRC"/quant_research/*.py "$DEST/trader-liquidity/quant_research/"
  cp "$SRC"/quant_research/experiments/*.py "$DEST/trader-liquidity/quant_research/experiments/"
  cp "$SRC/research/nse-sessions-2024-2026.json" "$DEST/trader-liquidity/research/"
fi

for s in $RETIRED; do
  if [ -d "$DEST/$s" ]; then
    rm -rf "${DEST:?}/$s"
    echo "retired $s (it is in the backup)"
  fi
done

mkdir -p "${NIFTY_TRADER_HOME:-$HOME/dayT/trader}"
echo "paper-trading files go to ${NIFTY_TRADER_HOME:-$HOME/dayT/trader}"
if [ ! -f "${DHAN_CREDENTIALS:-$HOME/.dhan/credentials.json}" ] && [ -z "${DHAN_ACCESS_TOKEN:-}" ]; then
  echo "no Dhan credentials yet: python3 $DEST/trader-scanner/niftyopt.py token --set"
fi
