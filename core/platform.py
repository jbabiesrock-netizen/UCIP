import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_FILE = PROJECT_ROOT / "config" / "settings.json"


class Platform:
    """Central coordinator for the Unified Crypto Intelligence Platform."""

    def __init__(self, config_path=CONFIG_FILE):
        self.config_path = Path(config_path)
        self.config = None

    def load_config(self):
        if not self.config_path.exists():
            raise FileNotFoundError(
                f"Configuration file not found: {self.config_path}"
            )

        with self.config_path.open("r", encoding="utf-8") as file:
            self.config = json.load(file)

        self.validate_config()
        return self.config

    def validate_config(self):
        if not isinstance(self.config, dict):
            raise ValueError("Configuration must be a JSON object.")

        required_sections = (
            "project",
            "trading",
            "liquidation",
            "security",
            "logging",
        )

        for section in required_sections:
            if not isinstance(self.config.get(section), dict):
                raise ValueError(
                    f"Missing or invalid configuration section: {section}"
                )

        trading = self.config["trading"]
        liquidation = self.config["liquidation"]
        security = self.config["security"]

        if not isinstance(trading.get("enabled"), bool):
            raise ValueError("trading.enabled must be true or false.")

        if not isinstance(trading.get("paper_trading"), bool):
            raise ValueError("trading.paper_trading must be true or false.")

        if not isinstance(liquidation.get("monitoring_enabled"), bool):
            raise ValueError(
                "liquidation.monitoring_enabled must be true or false."
            )

        if not isinstance(liquidation.get("execution_enabled"), bool):
            raise ValueError(
                "liquidation.execution_enabled must be true or false."
            )

        if not isinstance(security.get("wallet_connections_enabled"), bool):
            raise ValueError(
                "security.wallet_connections_enabled must be true or false."
            )

        if not isinstance(security.get("private_keys_required"), bool):
            raise ValueError(
                "security.private_keys_required must be true or false."
            )

        if trading["enabled"] and trading["paper_trading"]:
            raise ValueError(
                "Live trading and paper trading cannot both be enabled."
            )

        if liquidation["execution_enabled"]:
            raise ValueError(
                "Liquidation execution is not supported by this platform startup."
            )

        if security["wallet_connections_enabled"]:
            raise ValueError(
                "Wallet connections are not supported by this platform startup."
            )

        if security["private_keys_required"]:
            raise ValueError(
                "Private-key requirements are not supported by this platform startup."
            )

    def get_status(self):
        if self.config is None:
            self.load_config()

        trading = self.config["trading"]
        liquidation = self.config["liquidation"]

        trading_status = (
            "PAPER_MODE"
            if trading["paper_trading"]
            else "LIVE_TRADING_DISABLED"
        )

        if trading["enabled"]:
            trading_status = "LIVE_TRADING_BLOCKED"

        return {
            "platform": self.config["project"]["name"],
            "version": self.config["project"]["version"],
            "environment": self.config["project"]["environment"],
            "components": {
                "platform_core": "READY",
                "trading": trading_status,
                "reserve_analytics": "AWAITING_SNAPSHOT",
                "borrower_discovery": (
                    "ENABLED_BUT_NOT_STARTED"
                    if liquidation["monitoring_enabled"]
                    else "DISABLED"
                ),
                "health_factor_verifier": "AWAITING_EXPLICIT_WALLET_INPUT",
                "liquidation_execution": "DISABLED",
            },
            "safety": {
                "automatic_network_scans": False,
                "wallet_connections": False,
                "private_keys_required": False,
                "transactions_enabled": False,
            },
        }

    def print_status(self):
        status = self.get_status()

        print("=" * 60)
        print(status["platform"])
        print("=" * 60)
        print(f"Version: {status['version']}")
        print(f"Environment: {status['environment']}")

        print("\nCOMPONENT STATUS")
        print("-" * 60)

        for component, state in status["components"].items():
            print(f"{component.replace('_', ' ').title()}: {state}")

        print("\nSAFETY STATUS")
        print("-" * 60)

        for control, enabled in status["safety"].items():
            print(f"{control.replace('_', ' ').title()}: {enabled}")

        print("\nPlatform initialized successfully.")
        print("No network scans or transactions were started.")

        return status
