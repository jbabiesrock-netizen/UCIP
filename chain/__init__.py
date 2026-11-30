"""Chain abstraction layer.

Everything that used to be a hardcoded literal — chain id, pool address,
network label, explorer, native symbol, block time — lives here.

Adding a chain is a registry entry, not a fork.
"""

from chain.registry import (
    ChainConfig,
    UnknownChainError,
    get_chain,
    list_chains,
    resolve_chain,
)

__all__ = [
    "ChainConfig",
    "UnknownChainError",
    "get_chain",
    "list_chains",
    "resolve_chain",
]
