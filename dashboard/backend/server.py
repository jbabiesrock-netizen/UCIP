"""Local, read-only dashboard server for UCIP."""

import json
import logging
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from urllib.parse import urlparse


PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = PROJECT_ROOT / "dashboard" / "frontend"

sys.path.insert(0, str(PROJECT_ROOT))

from core.analytics import (
    DEFAULT_CONFIGURATION,
    DEFAULT_UTILIZATION,
    build_unified_report,
)
from analytics.polygon_aave_reserve_summary import build_reserve_summary


import os

# Default is localhost-only. Set UCIP_DASHBOARD_HOST=0.0.0.0 deliberately when
# you want to view the dashboard from another device on your own network.
HOST = os.getenv("UCIP_DASHBOARD_HOST", "127.0.0.1")
PORT = int(os.getenv("UCIP_DASHBOARD_PORT", "8765"))

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ucip.dashboard")


def build_dashboard_payload():
    """Build a fresh dashboard response from local snapshots only."""

    report = build_unified_report(
        DEFAULT_CONFIGURATION,
        DEFAULT_UTILIZATION,
    )

    summary = build_reserve_summary(report)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "interpretation": report["interpretation"],
        "summary": summary,
    }


def _prediction_stats():
    """Prediction hit-rate summary, or None when nothing has been recorded.

    Deliberately tolerant: a dashboard must never fail to render because a
    side ledger is missing or mid-write.
    """
    try:
        from paper.predictions import PredictionLedger

        ledger = PredictionLedger(PROJECT_ROOT / "data" / "paper" / "predictions.jsonl")
        stats = ledger.stats()
        return stats if stats.get("predictions") else None
    except Exception:  # noqa: BLE001 - never break the page for a stat
        logger.exception("Could not read prediction stats.")
        return None


def build_pnl_payload():
    """Profit-and-loss view built from the paper ledger, never from memory.

    Reads the append-only ledger and derives every figure. A corrupt or
    missing ledger returns an empty-but-valid payload so the page can say
    "nothing yet" instead of failing to load.
    """
    from paper.ledger import PaperLedger
    from paper.pnl import build_pnl_payload as _build

    try:
        trades = PaperLedger(PROJECT_ROOT / "data" / "paper" / "ledger.jsonl").trades()
    except Exception:  # noqa: BLE001 - a bad line must not kill the page
        logger.exception("Could not read the paper ledger.")
        return {
            "error": "The paper ledger could not be read.",
            "summary": None,
            "equity_curve": [],
            "recent_trades": [],
            "predictions": None,
        }

    return _build(trades, predictions=_prediction_stats())


def build_opportunities_payload():
    """Latest persisted liquidation scan, plus a small history index.

    Reads only files already written by ``main.py scan``. If nothing has been
    scanned yet this returns ``{"report": None, ...}`` rather than inventing
    an empty report, so the page can tell the difference between "no
    opportunities" and "never scanned".
    """
    directory = PROJECT_ROOT / "data" / "onchain" / "opportunities"
    predictions = _prediction_stats()
    if not directory.is_dir():
        return {
            "report": None,
            "history": [],
            "directory": str(directory),
            "predictions": predictions,
        }

    paths = sorted(directory.glob("opportunities_*.json"))
    history = []
    for path in paths[-12:]:
        history.append(
            {
                "file": path.name,
                "modified": datetime.fromtimestamp(
                    path.stat().st_mtime, timezone.utc
                ).isoformat(),
            }
        )

    if not paths:
        return {
            "report": None,
            "history": [],
            "directory": str(directory),
            "predictions": predictions,
        }

    try:
        report = json.loads(paths[-1].read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        logger.exception("Could not read the latest opportunity report.")
        return {
            "report": None,
            "history": history,
            "directory": str(directory),
            "error": "The latest report file is unreadable.",
            "predictions": predictions,
        }

    return {
        "report": report,
        "history": list(reversed(history)),
        "directory": str(directory),
        "report_count": len(paths),
        "predictions": predictions,
    }


class DashboardHandler(BaseHTTPRequestHandler):
    """Serve local dashboard assets and read-only API responses."""

    server_version = "UCIPDashboard/0.1"

    def send_bytes(self, content, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, data, status=200):
        content = json.dumps(data, indent=2).encode("utf-8")
        self.send_bytes(content, "application/json; charset=utf-8", status)

    def do_GET(self):
        path = urlparse(self.path).path

        if path == "/api/report":
            try:
                self.send_json(build_dashboard_payload())
            except Exception:
                logger.exception("Dashboard report generation failed.")
                self.send_json(
                    {"error": "Unable to build the local analytics report."},
                    status=500,
                )
            return

        if path in ("/api/learn", "/learn.json"):
            try:
                from signals.examples import learn_payload

                self.send_json(learn_payload())
            except Exception:
                logger.exception("Learning-center payload failed.")
                self.send_json(
                    {"error": "Unable to build the learning-center payload."},
                    status=500,
                )
            return

        if path in ("/api/opportunities", "/opportunities.json"):
            try:
                self.send_json(build_opportunities_payload())
            except Exception:
                logger.exception("Opportunities payload failed.")
                self.send_json(
                    {"error": "Unable to build the opportunities payload."},
                    status=500,
                )
            return

        if path in ("/api/pnl", "/pnl.json"):
            try:
                self.send_json(build_pnl_payload())
            except Exception:
                logger.exception("P&L payload failed.")
                self.send_json(
                    {"error": "Unable to build the P&L payload."},
                    status=500,
                )
            return

        assets = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "application/javascript; charset=utf-8"),
            "/learn": ("learn.html", "text/html; charset=utf-8"),
            "/learn.html": ("learn.html", "text/html; charset=utf-8"),
            "/learn.css": ("learn.css", "text/css; charset=utf-8"),
            "/learn.js": ("learn.js", "application/javascript; charset=utf-8"),
            "/opportunities": ("opportunities.html", "text/html; charset=utf-8"),
            "/opportunities.html": (
                "opportunities.html",
                "text/html; charset=utf-8",
            ),
            "/opportunities.css": ("opportunities.css", "text/css; charset=utf-8"),
            "/opportunities.js": (
                "opportunities.js",
                "application/javascript; charset=utf-8",
            ),
            "/pnl": ("pnl.html", "text/html; charset=utf-8"),
            "/pnl.html": ("pnl.html", "text/html; charset=utf-8"),
            "/pnl.css": ("pnl.css", "text/css; charset=utf-8"),
            "/pnl.js": ("pnl.js", "application/javascript; charset=utf-8"),
        }

        if path not in assets:
            self.send_json({"error": "Not found."}, status=404)
            return

        filename, content_type = assets[path]
        file_path = FRONTEND_DIR / filename

        if not file_path.is_file():
            self.send_json(
                {"error": "Dashboard frontend is not ready yet."},
                status=404,
            )
            return

        self.send_bytes(file_path.read_bytes(), content_type)

    def log_message(self, format_string, *args):
        logger.info("%s - %s", self.address_string(), format_string % args)


def main():
    server = ThreadingHTTPServer((HOST, PORT), DashboardHandler)

    print("=" * 60)
    print("UNIFIED CRYPTO INTELLIGENCE PLATFORM")
    print("Local read-only dashboard backend")
    print("=" * 60)
    print(f"Address: http://{HOST}:{PORT}")
    print("Network binding: localhost only")
    print("Wallet connections: disabled")
    print("Transaction execution: disabled")
    print("External network requests: none")
    print("Press Ctrl+C to stop.")
    print("=" * 60)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard server stopping.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
