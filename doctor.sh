#!/usr/bin/env bash
#
# UCIP doctor — works out why a command is not running.
#
#   ./doctor.sh
#
# Deliberately written in plain bash with no dependencies, because the most
# common problem is that Python itself is not where you think it is. If this
# script runs, bash works; everything it checks is printed, not assumed.

set -uo pipefail

GREEN=$'\033[32m'; RED=$'\033[31m'; YELLOW=$'\033[33m'
BOLD=$'\033[1m'; DIM=$'\033[2m'; RESET=$'\033[0m'

ok()   { printf "  %sOK%s   %s\n" "$GREEN" "$RESET" "$1"; }
bad()  { printf "  %sFAIL%s %s\n" "$RED" "$RESET" "$1"; }
warn() { printf "  %sWARN%s %s\n" "$YELLOW" "$RESET" "$1"; }
note() { printf "       %s%s%s\n" "$DIM" "$1" "$RESET"; }

PROBLEMS=0
fail() { bad "$1"; PROBLEMS=$((PROBLEMS + 1)); }

printf "\n%sUCIP doctor%s\n" "$BOLD" "$RESET"
printf "%s%s%s\n\n" "$DIM" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$RESET"

# --- 1. where are we -------------------------------------------------------
printf "%sWhere you are%s\n" "$BOLD" "$RESET"
printf "  directory: %s\n" "$PWD"
if [ -f "main.py" ] && [ -d "paper" ] && [ -d "engines" ]; then
  ok "this looks like the UCIP project root"
else
  fail "main.py not found here — you are probably in the wrong folder"
  note "cd into the folder that contains main.py, then run ./doctor.sh again"
fi
printf "\n"

# --- 2. python -------------------------------------------------------------
printf "%sPython%s\n" "$BOLD" "$RESET"

if command -v python3 >/dev/null 2>&1; then
  PY3=$(command -v python3)
  PYV=$(python3 -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)
  ok "python3 found at $PY3 (version ${PYV:-unknown})"
  python3 - <<'PY' || fail "python3 is older than 3.11"
import sys
sys.exit(0 if sys.version_info >= (3, 11) else 1)
PY
else
  fail "python3 not found at all"
  note "install Python 3.11+ from https://www.python.org/downloads/"
fi

if command -v python >/dev/null 2>&1; then
  PV=$(python -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)
  if [ "${PV%%.*}" = "2" ]; then
    warn "'python' exists but it is Python ${PV} (that is the old one)"
    note "always type python3 on macOS, never python"
  else
    ok "'python' also works (Python ${PV})"
  fi
else
  warn "there is no 'python' command — this is normal on macOS"
  note "type python3 instead. 'python main.py' will always fail on a Mac."
fi
printf "\n"

# --- 3. virtual environment ------------------------------------------------
printf "%sVirtual environment%s\n" "$BOLD" "$RESET"

if [ -n "${VIRTUAL_ENV:-}" ]; then
  ok "active: $VIRTUAL_ENV"
elif [ -d ".venv" ]; then
  warn ".venv exists but is not activated"
  note "run: source .venv/bin/activate"
else
  warn "no .venv in this folder"
  note "run: python3 -m venv .venv && source .venv/bin/activate"
fi

PYBIN="python3"
if [ -x ".venv/bin/python" ]; then
  PYBIN=".venv/bin/python"
fi

if "$PYBIN" -c 'import pytest' >/dev/null 2>&1; then
  ok "pytest importable with $PYBIN"
else
  warn "pytest not installed for $PYBIN"
  note "run: pip install -r requirements.txt"
fi
printf "\n"

# --- 4. can the CLI actually run ------------------------------------------
printf "%sThe CLI%s\n" "$BOLD" "$RESET"

if "$PYBIN" main.py status >/dev/null 2>&1; then
  VERSION=$("$PYBIN" main.py status 2>/dev/null | awk '/^Version:/ {print $2}')
  ok "main.py status works (version ${VERSION:-unknown})"
else
  fail "main.py status failed — here is the actual error:"
  "$PYBIN" main.py status 2>&1 | sed 's/^/       /' | head -20
fi
printf "\n"

# --- 5. data files ---------------------------------------------------------
printf "%sData%s\n" "$BOLD" "$RESET"

for f in data/paper/ledger.jsonl data/paper/predictions.jsonl; do
  if [ -f "$f" ]; then
    ok "$f ($(wc -l < "$f" | tr -d ' ') records)"
  else
    note "$f does not exist yet — normal before the first run"
  fi
done
printf "\n"

# --- 6. dashboard port -----------------------------------------------------
printf "%sDashboard port 8765%s\n" "$BOLD" "$RESET"

if command -v lsof >/dev/null 2>&1; then
  if lsof -ti:8765 >/dev/null 2>&1; then
    warn "something is already listening on 8765"
    note "either it is your dashboard (just open http://127.0.0.1:8765) or:"
    note "lsof -ti:8765 | xargs kill -9"
  else
    ok "port 8765 is free"
  fi
else
  note "lsof not available, skipping port check"
fi
printf "\n"

# --- verdict ---------------------------------------------------------------
if [ "$PROBLEMS" -eq 0 ]; then
  printf "%sEverything checks out.%s Try:\n" "$GREEN" "$RESET"
  printf "  %spython3 main.py scan --offline%s\n" "$DIM" "$RESET"
  printf "  %spython3 main.py paper pnl%s\n\n" "$DIM" "$RESET"
  exit 0
else
  printf "%s%d problem(s) found above.%s Fix those first, then run this again.\n\n" \
    "$RED" "$PROBLEMS" "$RESET"
  exit 1
fi
