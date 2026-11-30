"""Known-answer tests for the dependency-free Keccak-256 implementation.

These pin the exact digests that Ethereum depends on. If the permutation is
ever edited incorrectly, these fail immediately rather than silently producing
wrong function selectors (which would make every `eth_call` return garbage or
revert).
"""

import pytest

from core.keccak import event_topic, function_selector, keccak256


class TestKeccak256KnownAnswers:
    @pytest.mark.parametrize(
        "data,expected",
        [
            # Empty string — the canonical Keccak-256 of nothing.
            (b"", "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"),
            (b"abc", "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45"),
            (
                b"The quick brown fox jumps over the lazy dog",
                "4d741b6f1eb29cb2a9b9911c82f56fa8d73b04959d3d9d222895df6c0b28aa15",
            ),
        ],
    )
    def test_matches_reference_digest(self, data, expected):
        assert keccak256(data).hex() == expected

    def test_digest_is_32_bytes(self):
        assert len(keccak256(b"anything")) == 32

    def test_differs_from_sha3_256(self):
        """Ethereum uses original Keccak (0x01 padding), not the SHA3 standard."""
        import hashlib

        assert keccak256(b"abc") != hashlib.sha3_256(b"abc").digest()

    def test_input_longer_than_one_block(self):
        """Absorption must span multiple 136-byte blocks."""
        assert len(keccak256(b"x" * 500)) == 32
        assert keccak256(b"x" * 500) != keccak256(b"x" * 501)

    def test_accepts_bytearray(self):
        assert keccak256(bytearray(b"abc")) == keccak256(b"abc")

    def test_rejects_str(self):
        with pytest.raises(TypeError):
            keccak256("abc")


class TestFunctionSelector:
    @pytest.mark.parametrize(
        "signature,expected",
        [
            ("getUserAccountData(address)", "0xbf92857c"),
            ("transfer(address,uint256)", "0xa9059cbb"),
            ("balanceOf(address)", "0x70a08231"),
            ("approve(address,uint256)", "0x095ea7b3"),
            ("liquidationCall(address,address,address,uint256,bool)", "0x00a718a9"),
            ("flashLoanSimple(address,address,uint256,bytes,uint16)", "0x42b0b77c"),
            ("FLASHLOAN_PREMIUM_TOTAL()", "0x074b2e43"),
        ],
    )
    def test_matches_published_selector(self, signature, expected):
        assert function_selector(signature) == expected

    def test_is_ten_hex_characters(self):
        selector = function_selector("getUserAccountData(address)")
        assert len(selector) == 10
        assert selector.startswith("0x")

    def test_rejects_non_signature(self):
        with pytest.raises(ValueError):
            function_selector("not a signature")

    def test_rejects_empty(self):
        with pytest.raises(ValueError):
            function_selector("")

    def test_rejects_non_str(self):
        with pytest.raises(TypeError):
            function_selector(b"transfer(address,uint256)")


class TestEventTopic:
    def test_transfer_topic(self):
        assert event_topic("Transfer(address,address,uint256)") == (
            "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
        )

    def test_topic_is_66_hex_characters(self):
        topic = event_topic("Borrow(address,address,address,uint256,uint8,uint256,uint16)")
        assert len(topic) == 66

    def test_rejects_non_signature(self):
        with pytest.raises(ValueError):
            event_topic("nonsense")


class TestVerifierUsesLocalSelector:
    """The verifier must never ask the node to hash for it."""

    def test_no_web3_sha3_call_in_source(self):
        from pathlib import Path

        import engines.liquidation.health_factor_verifier as verifier

        source = Path(verifier.__file__).read_text()
        # The method name may appear in prose comments, but it must never be
        # passed as a string argument to rpc_call.
        assert '"web3_sha3"' not in source and "'web3_sha3'" not in source, (
            "web3_sha3 is a legacy non-standard method that Monad does not "
            "implement; selectors must be computed locally."
        )

    def test_rpc_methods_are_restricted_to_read_only_calls(self):
        """Only chain-id, block-number and eth_call may ever be issued."""
        from pathlib import Path

        import engines.liquidation.health_factor_verifier as verifier

        source = Path(verifier.__file__).read_text()
        for forbidden in (
            "eth_sendRawTransaction",
            "eth_sendTransaction",
            "eth_signTransaction",
            "eth_accounts",
            "personal_",
        ):
            assert forbidden not in source, f"read-only verifier must not reference {forbidden}"

    def test_selector_constant_is_correct(self):
        import engines.liquidation.health_factor_verifier as verifier

        assert verifier.GET_USER_ACCOUNT_DATA_SELECTOR == "0xbf92857c"
