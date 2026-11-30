import json
import tempfile
import unittest
from pathlib import Path

from core.platform import Platform


def make_config():
    return {
        "project": {
            "name": "Test UCIP",
            "version": "0.1.0",
            "environment": "test",
        },
        "trading": {
            "enabled": False,
            "paper_trading": True,
            "default_timeframe": "1m",
            "symbols": ["BTC/USDT"],
        },
        "liquidation": {
            "monitoring_enabled": False,
            "execution_enabled": False,
            "network": "research_only",
        },
        "security": {
            "wallet_connections_enabled": False,
            "private_keys_required": False,
        },
        "logging": {
            "level": "INFO",
            "file": "logs/platform.log",
        },
    }


class TestPlatform(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.config_path = Path(self.temp_dir.name) / "settings.json"

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_config(self, config):
        self.config_path.write_text(
            json.dumps(config),
            encoding="utf-8",
        )

    def test_loads_valid_configuration(self):
        config = make_config()
        self.write_config(config)

        platform = Platform(self.config_path)

        self.assertEqual(platform.load_config(), config)

    def test_reports_safe_startup_status(self):
        self.write_config(make_config())

        platform = Platform(self.config_path)
        status = platform.get_status()

        self.assertEqual(
            status["components"]["platform_core"],
            "READY",
        )
        self.assertEqual(
            status["components"]["trading"],
            "PAPER_MODE",
        )
        self.assertEqual(
            status["components"]["borrower_discovery"],
            "DISABLED",
        )
        self.assertFalse(
            status["safety"]["automatic_network_scans"]
        )
        self.assertFalse(
            status["safety"]["transactions_enabled"]
        )

    def test_enabled_monitoring_does_not_start_discovery(self):
        config = make_config()
        config["liquidation"]["monitoring_enabled"] = True
        self.write_config(config)

        platform = Platform(self.config_path)
        status = platform.get_status()

        self.assertEqual(
            status["components"]["borrower_discovery"],
            "ENABLED_BUT_NOT_STARTED",
        )
        self.assertFalse(
            status["safety"]["automatic_network_scans"]
        )

    def test_rejects_live_trading_with_paper_mode(self):
        config = make_config()
        config["trading"]["enabled"] = True
        self.write_config(config)

        with self.assertRaises(ValueError):
            Platform(self.config_path).load_config()

    def test_rejects_liquidation_execution(self):
        config = make_config()
        config["liquidation"]["execution_enabled"] = True
        self.write_config(config)

        with self.assertRaises(ValueError):
            Platform(self.config_path).load_config()

    def test_rejects_wallet_connections(self):
        config = make_config()
        config["security"]["wallet_connections_enabled"] = True
        self.write_config(config)

        with self.assertRaises(ValueError):
            Platform(self.config_path).load_config()

    def test_rejects_missing_configuration_section(self):
        config = make_config()
        del config["logging"]
        self.write_config(config)

        with self.assertRaises(ValueError):
            Platform(self.config_path).load_config()

    def test_rejects_missing_configuration_file(self):
        platform = Platform(self.config_path)

        with self.assertRaises(FileNotFoundError):
            platform.load_config()


if __name__ == "__main__":
    unittest.main()
