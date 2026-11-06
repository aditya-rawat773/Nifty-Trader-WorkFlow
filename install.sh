#!/bin/bash
# Install the Quant Research workflow and its supporting Python modules.
# Only trader-sweep-day is exposed as a skill. Legacy workflows are backed up and disabled.
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
SKILLS="trader-sweep-day"
SUPPORT="trader-analysis trader-liquidity trader-risk"
MANAGED="trader-scanner trader-analysis trader-level trader-liquidity trader-sweep-day trader-entry trader-exit trader-timemachine trader-budget trader-risk trader-broker trader-alerts"
RETIRED="trader-analyst trader-news trader-pelosi"   # US-only (SEC EDGAR, Congress trades) or Dhan PREMIUM-only (news)

mkdir -p "$DEST"
# Preserve installed code before replacing or disabling any workflow.
existing=()
for d in "$DEST"/trader-*; do
  if [ -d "$d" ]; then existing+=("$d"); fi
done
if [ "${#existing[@]}" -gt 0 ]; then
  backup="$HOME/.claude/trader-skill-backup-$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$backup"
  for d in "${existing[@]}"; do cp -Rp "$d" "$backup/"; done
  echo "backed up ${#existing[@]} skills to $backup"
fi

for s in $MANAGED; do
  rm -rf "${DEST:?}/$s"
done

for s in $SKILLS; do
  mkdir -p "$DEST/$s"
  find "$SRC/skills/$s" -maxdepth 1 -type f ! -name '*.pyc' -exec cp {} "$DEST/$s/" \;
  cp "$SRC/lib/niftyopt.py" "$DEST/$s/"
  echo "installed $s"
done

for s in $SUPPORT; do
  mkdir -p "$DEST/$s"
  # Supporting modules have no SKILL.md, so the old workflows are not registered.
  case "$s" in
    trader-analysis) cp "$SRC/skills/$s/ta.py" "$DEST/$s/" ;;
    trader-risk) cp "$SRC/skills/$s/check.py" "$DEST/$s/" ;;
    trader-liquidity)
      find "$SRC/skills/$s" -maxdepth 1 -type f \( -name '*.py' -o -name '*.mjs' \) -exec cp {} "$DEST/$s/" \;
      ;;
  esac
  cp "$SRC/lib/niftyopt.py" "$DEST/$s/"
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
echo "enabled workflow: Quant Research only"
echo "research files go to ${NIFTY_TRADER_HOME:-$HOME/dayT/trader}"
if [ ! -f "${DHAN_CREDENTIALS:-$HOME/.dhan/credentials.json}" ] && [ -z "${DHAN_ACCESS_TOKEN:-}" ]; then
  echo "no Dhan credentials yet: python3 $DEST/trader-liquidity/niftyopt.py token --set"
fi
