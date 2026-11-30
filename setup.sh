#!/usr/bin/env bash
#
# UCIP one-shot setup for macOS / Linux.
#
#   chmod +x setup.sh
#   ./setup.sh
#
# Creates a virtual environment, installs dependencies, prepares .env, and
# runs the test suite. Safe to re-run: it will not clobber an existing .env
# or an existing working venv.

set -euo pipefail

BOLD=$'\033[1m'
DIM=$'\033[2m'
GREEN=$'\033[32m'
YELLOW=$'\033[33m'
RED=$'\033[31m'
RESET=$'\033[0m'

step() { printf "\n%s==>%s %s%s%s\n" "$GREEN" "$RESET" "$BOLD" "$1" "$RESET"; }
info() { printf "    %s%s%s\n" "$DIM" "$1" "$RESET"; }
warn() { printf "%s  ! %s%s\n" "$YELLOW" "$1" "$RESET"; }
die()  { printf "\n%s  x %s%s\n\n" "$RED" "$1" "$RESET"; exit 1; }

cd "$(dirname "$0")"

# --- 1. Python -------------------------------------------------------------
step "Checking Python"
if ! command -v python3 >/dev/null 2>&1; then
  die "python3 not found. Install it with: brew install python@3.12
     (or download from https://www.python.org/downloads/)"
fi

PY_VERSION=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
PY_MAJOR=$(python3 -c 'import sys; print(sys.version_info[0])')
PY_MINOR=$(python3 -c 'import sys; print(sys.version_info[1])')

info "found python3 $PY_VERSION at $(command -v python3)"

if [ "$PY_MAJOR" -lt 3 ] || { [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 11 ]; }; then
  die "UCIP needs Python 3.11 or newer (found $PY_VERSION).
     macOS:  brew install python@3.12
     Then re-run ./setup.sh"
fi

# --- 2. Virtual environment ------------------------------------------------
step "Setting up virtual environment"
if [ -d ".venv" ] && [ -f ".venv/bin/activate" ]; then
  info "reusing existing .venv"
else
  python3 -m venv .venv
  info "created .venv"
fi

# shellcheck disable=SC1091
. .venv/bin/activate
info "active interpreter: $(python -c 'import sys; print(sys.executable)')"

# --- 3. Dependencies -------------------------------------------------------
step "Installing dependencies"
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt
info "requests, python-dotenv, pytest installed"

# --- 4. Environment file ---------------------------------------------------
step "Preparing .env"
if [ -f ".env" ]; then
  info ".env already exists — leaving it alone"
else
  cp .env.example .env
  info "created .env from .env.example"
  warn "open .env and paste your own POLYGON_RPC_URL to use live commands"
  warn "everything except 'verify' and 'scan' works without it"
fi

# --- 5. Sanity check -------------------------------------------------------
step "Running the test suite"
if python -m pytest -q 2>&1 | tail -2; then
  info "tests passed"
else
  die "tests failed — do not proceed until this is green"
fi

# --- 6. Smoke test ---------------------------------------------------------
step "Smoke test: status + report"
python main.py status >/dev/null && info "status OK"
python main.py report >/dev/null && info "report OK (21 Polygon Aave reserves)"

# --- 7. Next steps ---------------------------------------------------------
cat <<EOF

${GREEN}${BOLD}Setup complete.${RESET}

${BOLD}Every time you work on this project:${RESET}
    cd $(pwd)
    source .venv/bin/activate

${BOLD}Then try:${RESET}
    python main.py dashboard
        ${DIM}-> open http://127.0.0.1:8765${RESET}
        ${DIM}-> learning center at http://127.0.0.1:8765/learn${RESET}

    python main.py scan --offline
        ${DIM}-> score liquidation opportunities from committed snapshots${RESET}

    python main.py signals --candles data/samples/ethusdt_1h_sample.json
        ${DIM}-> candlestick signals with stop, target, confidence${RESET}

    python main.py paper metrics
    python main.py paper gate
        ${DIM}-> the graduation gate: what stands between you and live mode${RESET}

${DIM}Stop the dashboard with Ctrl+C.${RESET}
EOF
