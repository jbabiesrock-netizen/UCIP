# Getting UCIP running on your Mac

Written for macOS 13+ (Ventura or newer). Apple Silicon or Intel, both fine.
Total time: about three minutes, most of it waiting for pip.

---

## 0. What you need first

You need **Python 3.11 or newer**. macOS ships an older Python, or none at all,
so check before anything else. Open **Terminal** (press `Cmd+Space`, type
"Terminal", hit Enter) and run:

```bash
python3 --version
```

Three possible outcomes:

| What you see | What it means | What to do |
| --- | --- | --- |
| `Python 3.11.x` or higher | You're ready | Skip to step 1 |
| `Python 3.9.x` (or 3.10) | Too old | Install a newer one (below) |
| `command not found: python3` | No Python | Install one (below) |

### Installing Python properly

The clean way on a Mac is Homebrew:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
brew install python@3.12
```

Homebrew will print two lines at the end starting with `echo` — **run them**.
They add `brew` to your PATH. Then close and reopen Terminal and check again:

```bash
python3 --version
```

> If you'd rather not use Homebrew, the installer from
> [python.org/downloads](https://www.python.org/downloads/) works fine too.
> Just make sure it's 3.11 or newer.

---

## 1. Put the project somewhere sane

Don't run it out of `~/Downloads`. That folder is for things you're about to
delete, and macOS treats it specially.

```bash
mkdir -p ~/Projects
cd ~/Projects
unzip ~/Downloads/ucip-v0.3.zip -d ucip
cd ucip
```

You should now see `main.py`, `setup.sh`, `requirements.txt`, and folders like
`signals/`, `engines/`, `dashboard/`.

> **If `unzip` complains the file doesn't exist**, check the actual name:
> `ls ~/Downloads | grep ucip`. If you downloaded it more than once, macOS may
> have named it `ucip-v0.3-2.zip`.

---

## 2. Run the setup script

```bash
chmod +x setup.sh
./setup.sh
```

That's it. The script checks your Python version, creates a virtual
environment in `.venv/`, installs the three dependencies, creates your `.env`
from the template, runs all 148 tests, and smoke-tests the CLI.

Expected tail end:

```
==> Running the test suite
148 passed, 6 subtests passed
    tests passed

==> Smoke test: status + report
    status OK
    report OK (21 Polygon Aave reserves)

Setup complete.
```

### If macOS blocks the script

Newly downloaded `.sh` files can carry a quarantine flag. If you see
"operation not permitted" or a Gatekeeper warning:

```bash
xattr -d com.apple.quarantine setup.sh
./setup.sh
```

Or skip the script entirely and do it by hand — it's only four commands:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

---

## 3. The one habit that matters

A virtual environment is a private Python for this project. It is **not**
active by default — every new Terminal window starts with the system Python.
So every time you sit down to work:

```bash
cd ~/Projects/ucip
source .venv/bin/activate
```

You'll know it worked because your prompt gains a `(.venv)` prefix:

```
(.venv) you@mac ucip %
```

If you ever see `ModuleNotFoundError: No module named 'requests'`, you forgot
this step. That is the single most common error, and it is always this.

To leave the environment: `deactivate`.

---

## 4. See it work

```bash
python main.py status
```

Expect `Trading: PAPER_MODE`, `Liquidation Execution: DISABLED`, and every
safety flag `False`. That is correct and intentional.

```bash
python main.py report
```

Expect 21 Polygon Aave reserves, classified into within-cap / above-cap /
uncapped / restricted. This reads committed snapshots — no network, no keys.

### The dashboard

```bash
python main.py dashboard
```

Then open **http://127.0.0.1:8765** in your browser. Two pages:

- `/` — reserve intelligence
- `/learn` — the candle learning center

Stop the server with `Ctrl+C` in the Terminal window that's running it.

> **Port already in use?** You probably have an old dashboard still running.
> Either find that Terminal window and `Ctrl+C` it, or use a different port:
> ```bash
> UCIP_DASHBOARD_PORT=8770 python main.py dashboard
> ```

### Signals

```bash
python main.py signals --candles data/samples/ethusdt_1h_sample.json
```

You should get three signals — a short at the top of a rally, a long after a
hammer in the decline, and a long on a dragonfly doji at the bottom.

### Liquidation scan

```bash
python main.py scan --offline
```

Scores the committed health-factor snapshots and writes a timestamped report
into `data/onchain/opportunities/`. Offline means no network at all.

### The gate

```bash
python main.py paper gate
```

This is the important one. It will say **NOT YET** with five failing criteria,
because you have zero paper trades. That's the honest starting line — and the
thing that stops this project from becoming another restart.

---

## 5. Live data (optional, later)

Only `verify` and `scan` without `--offline` need network access. For those,
open `.env` in any editor and fill in your own keys:

```bash
open -e .env
```

```
POLYGON_RPC_URL=https://polygon-mainnet.g.alchemy.com/v2/YOUR_KEY
SUBGRAPH_API=your_graph_api_key
AAVE_POLYGON_SUBGRAPH_ID=your_subgraph_deployment_id
```

Free tiers are enough. **`.env` is git-ignored** — it will never be committed.
Never paste a private key into it. This project does not need one, and
`Platform.validate_config()` will refuse to start if execution flags are ever
turned on.

---

## 6. Editing the code

VS Code is the path of least resistance:

```bash
brew install --cask visual-studio-code
code ~/Projects/ucip
```

Two things to set up once inside:

1. **Select the interpreter.** `Cmd+Shift+P` → "Python: Select Interpreter" →
   choose the one inside `.venv`. Otherwise VS Code will use the system Python
   and every import will look broken.
2. **Run tests from the integrated terminal** (`Ctrl+``):
   ```bash
   python -m pytest -q
   ```

Recommended extensions: Python, Pylance, Ruff.

---

## 7. When something goes wrong

| Symptom | Cause | Fix |
| --- | --- | --- |
| `command not found: python3` | No Python / PATH | Install via Homebrew, reopen Terminal |
| `No module named 'requests'` | venv not active | `source .venv/bin/activate` |
| `error: externally-managed-environment` | Installing into system Python | Use the venv; never `pip install` outside it |
| `Address already in use` | Old dashboard running | `Ctrl+C` it, or `UCIP_DASHBOARD_PORT=8770` |
| `Permission denied: ./setup.sh` | Not executable | `chmod +x setup.sh` |
| `operation not permitted` on setup.sh | Quarantine flag | `xattr -d com.apple.quarantine setup.sh` |
| Tests fail after you edit code | Real bug | Don't proceed. Fix it. That's the point of the suite |
| `POLYGON_RPC_URL is missing` | `.env` not filled | Only `verify`/`scan` need it; fill `.env` |
| Dashboard shows "Unable to build report" | Snapshots missing | Re-unzip; `data/onchain/` must exist |

---

## 8. A sane first week

Don't try to build everything at once. That's the pattern that burned you
before. In order:

1. Get `./setup.sh` green. Read `python main.py status` output until the
   safety flags make sense to you.
2. Open `/learn`. Read all seven patterns. Then open
   `signals/patterns.py` and find the code that matches each card. Seeing the
   picture and the predicate side by side is the fastest way to actually learn
   candlesticks.
3. Run `python main.py signals` on the sample. Change one threshold in
   `signals/patterns.py` and watch the output change. Break it on purpose, run
   the tests, see them catch you.
4. Read `docs/PAPER_TRADING_SPEC.md`. Understand the seven gate criteria
   before you write a single trade into the ledger.
5. Only then start recording paper trades.

Step 3 is the one people skip. Don't skip it.
