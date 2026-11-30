// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {Test} from "forge-std/Test.sol";
import {UCIPExecutor} from "../src/UCIPExecutor.sol";
import {Guardrails} from "../src/Guardrails.sol";
import {MockERC20, MockAavePool, MockRouter} from "./Mocks.sol";

contract UCIPExecutorTest is Test {
    UCIPExecutor internal exec;
    Guardrails internal guard;
    MockERC20 internal debt;
    MockERC20 internal coll;
    MockAavePool internal pool;
    MockRouter internal router;

    address internal owner = address(0xA11CE);
    address internal attacker = address(0xBAD);
    address internal cold = address(0xC01D);
    address internal borrower = address(0xB0B);

    uint256 internal constant PREMIUM_BPS = 5; // Aave V3: 0.05%

    function setUp() public {
        debt = new MockERC20("USD Coin", "USDC", 6);
        coll = new MockERC20("Wrapped Ether", "WETH", 18);
        pool = new MockAavePool(uint128(PREMIUM_BPS));
        router = new MockRouter();

        guard = new Guardrails(
            owner,
            type(uint256).max, // maxPosition
            type(uint256).max, // maxGasPerTx
            type(uint256).max, // maxDailyLoss
            0                  // cooldown
        );

        exec = new UCIPExecutor(owner, address(guard));

        vm.startPrank(owner);
        guard.setExecutor(address(exec));
        exec.setPool(address(pool), true);
        exec.setRouter(address(router), true);
        exec.setAsset(address(debt), true);
        exec.setAsset(address(coll), true);
        vm.stopPrank();
    }

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------

    function _request(uint256 repay, uint256 minProfit)
        internal
        view
        returns (UCIPExecutor.LiquidationRequest memory)
    {
        return UCIPExecutor.LiquidationRequest({
            pool: address(pool),
            collateralAsset: address(coll),
            debtAsset: address(debt),
            user: borrower,
            repayAmount: repay,
            minProfit: minProfit,
            router: address(router),
            poolFee: 3000,
            minSwapOut: 0,
            deadline: block.timestamp + 1 hours,
            gasCostWei: 0
        });
    }

    function _unpause() internal {
        vm.prank(owner);
        exec.setPaused(false);
    }

    // ------------------------------------------------------------------
    // 1. It starts paused
    // ------------------------------------------------------------------

    function test_StartsPaused() public view {
        assertTrue(exec.paused(), "executor must start paused");
    }

    function test_RevertsWhilePaused() public {
        vm.prank(owner);
        vm.expectRevert(UCIPExecutor.Paused.selector);
        exec.executeLiquidation(_request(1000e18, 1e18));
    }

    // ------------------------------------------------------------------
    // 2. Only the owner can execute
    // ------------------------------------------------------------------

    function test_NonOwnerCannotExecute() public {
        _unpause();
        vm.prank(attacker);
        vm.expectRevert(); // Ownable.NotOwner
        exec.executeLiquidation(_request(1000e18, 1e18));
    }

    // ------------------------------------------------------------------
    // 3. Happy path: profit is measured, not trusted
    // ------------------------------------------------------------------

    function test_LiquidationCapturesProfit() public {
        _unpause();
        uint256 repay = 1000e18;
        uint256 premium = (repay * PREMIUM_BPS) / 10_000;
        uint256 gross = (repay * 5) / 100; // 5% bonus
        uint256 expectedProfit = gross - premium;

        vm.prank(owner);
        uint256 profit = exec.executeLiquidation(_request(repay, expectedProfit));

        assertEq(profit, expectedProfit, "profit must equal measured delta");
        assertEq(debt.balanceOf(address(exec)), expectedProfit, "executor holds the profit");
    }

    // ------------------------------------------------------------------
    // 4. The core guard: an over-optimistic estimate costs gas, not capital
    // ------------------------------------------------------------------

    function test_RevertsWhenProfitBelowMinimum() public {
        _unpause();
        uint256 repay = 1000e18;
        // Ask for more than the trade can possibly produce.
        uint256 impossible = 100e18;

        vm.prank(owner);
        vm.expectRevert(); // InsufficientProfit
        exec.executeLiquidation(_request(repay, impossible));
    }

    function test_ThinBonusReverts() public {
        _unpause();
        // Collateral per debt of 1.001 leaves almost nothing after the premium.
        pool.setCollateralPerDebt(1.001e18);

        vm.prank(owner);
        vm.expectRevert(); // InsufficientProfit
        exec.executeLiquidation(_request(1000e18, 1e18));
    }

    // ------------------------------------------------------------------
    // 5. Whitelists
    // ------------------------------------------------------------------

    function test_UnwhitelistedRouterReverts() public {
        _unpause();
        UCIPExecutor.LiquidationRequest memory req = _request(1000e18, 1e18);
        req.router = address(new MockRouter());

        vm.prank(owner);
        vm.expectRevert();
        exec.executeLiquidation(req);
    }

    function test_UnwhitelistedPoolReverts() public {
        _unpause();
        UCIPExecutor.LiquidationRequest memory req = _request(1000e18, 1e18);
        req.pool = address(new MockAavePool(uint128(PREMIUM_BPS)));

        vm.prank(owner);
        vm.expectRevert();
        exec.executeLiquidation(req);
    }

    function test_UnwhitelistedAssetReverts() public {
        _unpause();
        UCIPExecutor.LiquidationRequest memory req = _request(1000e18, 1e18);
        req.debtAsset = address(new MockERC20("Fake", "FAKE", 18));

        vm.prank(owner);
        vm.expectRevert();
        exec.executeLiquidation(req);
    }

    // ------------------------------------------------------------------
    // 6. Callback cannot be invoked by an outsider
    // ------------------------------------------------------------------

    function test_CallbackRejectsNonPool() public {
        _unpause();
        vm.prank(attacker);
        vm.expectRevert(); // UnauthorizedPool
        exec.executeOperation(address(debt), 1e18, 0, address(exec), abi.encode(_request(1e18, 0)));
    }

    // ------------------------------------------------------------------
    // 7. Deadlines
    // ------------------------------------------------------------------

    function test_ExpiredDeadlineReverts() public {
        _unpause();
        UCIPExecutor.LiquidationRequest memory req = _request(1000e18, 1e18);
        req.deadline = block.timestamp - 1;

        vm.prank(owner);
        vm.expectRevert();
        exec.executeLiquidation(req);
    }

    // ------------------------------------------------------------------
    // 8. Guardrails are enforced on-chain
    // ------------------------------------------------------------------

    function test_MaxPositionEnforced() public {
        vm.prank(owner);
        guard.setCaps(500e18, type(uint256).max, type(uint256).max, 0);
        _unpause();

        vm.prank(owner);
        vm.expectRevert(); // PositionTooLarge
        exec.executeLiquidation(_request(1000e18, 1e18));
    }

    function test_EmergencyStopBlocksEverything() public {
        _unpause();
        vm.prank(owner);
        guard.setEmergencyStop(true);

        vm.prank(owner);
        vm.expectRevert(Guardrails.EmergencyStopped.selector);
        exec.executeLiquidation(_request(1000e18, 1e18));
    }

    function test_CooldownEnforced() public {
        vm.prank(owner);
        guard.setCaps(type(uint256).max, type(uint256).max, type(uint256).max, 60);
        _unpause();

        vm.prank(owner);
        exec.executeLiquidation(_request(1000e18, 1e18));

        vm.prank(owner);
        vm.expectRevert(); // CooldownActive
        exec.executeLiquidation(_request(1000e18, 1e18));
    }

    // ------------------------------------------------------------------
    // 9. Sweep: the executor is not a vault
    // ------------------------------------------------------------------

    function test_SweepMovesProfitOut() public {
        _unpause();
        vm.prank(owner);
        exec.executeLiquidation(_request(1000e18, 1e18));

        uint256 held = debt.balanceOf(address(exec));
        vm.prank(owner);
        exec.sweep(address(debt), cold, held);

        assertEq(debt.balanceOf(cold), held);
        assertEq(debt.balanceOf(address(exec)), 0);
    }

    function test_NonOwnerCannotSweep() public {
        vm.prank(attacker);
        vm.expectRevert();
        exec.sweep(address(debt), attacker, 1);
    }

    // ------------------------------------------------------------------
    // 10. Fuzz the profit boundary
    // ------------------------------------------------------------------

    /// @notice For any loan size and any demanded profit, the contract either
    ///         succeeds and delivers exactly the achievable profit, or reverts.
    ///         It never succeeds while delivering less than it promised.
    function testFuzz_ProfitBoundary(uint256 repay, uint256 minProfit) public {
        repay = bound(repay, 1e18, 1e24);
        uint256 premium = (repay * PREMIUM_BPS) / 10_000;
        uint256 gross = (repay * 5) / 100;
        uint256 maxProfit = gross - premium;

        minProfit = bound(minProfit, 0, maxProfit + 1e18);
        _unpause();

        if (minProfit <= maxProfit) {
            vm.prank(owner);
            uint256 profit = exec.executeLiquidation(_request(repay, minProfit));
            assertEq(profit, maxProfit, "profit must be the achievable amount");
            assertGe(profit, minProfit, "must never deliver less than promised");
        } else {
            vm.prank(owner);
            vm.expectRevert();
            exec.executeLiquidation(_request(repay, minProfit));
        }
    }

    // ------------------------------------------------------------------
    // 11. Arbitrage path
    // ------------------------------------------------------------------

    function test_ArbitrageCapturesProfit() public {
        _unpause();
        MockERC20 mid = new MockERC20("Mid", "MID", 18);
        MockRouter routerB = new MockRouter();
        routerB.setRate(1.02e18); // second leg returns 2% more

        vm.startPrank(owner);
        exec.setRouter(address(routerB), true);
        exec.setAsset(address(mid), true);
        vm.stopPrank();

        uint256 amount = 1000e18;
        uint256 premium = (amount * PREMIUM_BPS) / 10_000;
        uint256 expected = (amount * 2) / 100 - premium;

        UCIPExecutor.ArbRequest memory req = UCIPExecutor.ArbRequest({
            pool: address(pool),
            asset: address(debt),
            amount: amount,
            minProfit: expected,
            routerA: address(router),
            tokenMid: address(mid),
            feeA: 3000,
            routerB: address(routerB),
            feeB: 3000,
            minSwapOutA: 0,
            minSwapOutB: 0,
            deadline: block.timestamp + 1 hours,
            gasCostWei: 0
        });

        vm.prank(owner);
        uint256 profit = exec.executeArbitrage(req);
        assertEq(profit, expected);
    }
}
