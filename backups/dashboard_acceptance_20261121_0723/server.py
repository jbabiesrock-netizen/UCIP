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


HOST = "127.0.0.1"
PORT = 8765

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

        assets = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "application/javascript; charset=utf-8"),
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
