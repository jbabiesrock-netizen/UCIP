// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {IERC20, IAaveV3Pool, IFlashLoanSimpleReceiver, ISwapRouter} from "./interfaces/Interfaces.sol";
import {Ownable2Step, Ownable} from "./lib/Ownable2Step.sol";
import {Guardrails} from "./Guardrails.sol";

/// @title UCIPExecutor
/// @notice The only entrypoint for capital-at-risk operations.
///
/// @dev Design invariants, in priority order:
///
///      1. Every path either ends with more value than it started with, or
///         reverts. Profit is asserted on-chain from a measured balance delta,
///         never trusted from an off-chain estimate. A wrong Python model
///         therefore costs gas, not capital.
///      2. The contract starts paused and holds no funds. Unpausing is a
///         separate transaction a human sends.
///      3. Callbacks dispatch only to whitelisted pools and routers. No call
///         target is ever taken from calldata.
///      4. Guardrails are enforced on-chain, so a compromised off-chain bot
///         cannot exceed them.
contract UCIPExecutor is IFlashLoanSimpleReceiver, Ownable2Step {
    // ---------------------------------------------------------------------
    // Errors
    // ---------------------------------------------------------------------

    error Paused();
    error NotSelf();
    error UnauthorizedPool(address pool);
    error UnauthorizedRouter(address router);
    error UnauthorizedAsset(address asset);
    error PoolMismatch(address expected, address actual);
    error AssetMismatch(address expected, address actual);
    error DeadlinePassed(uint256 deadline);
    error OperationInProgress();
    error NoOperationInProgress();
    error InsufficientProfit(uint256 finalBalance, uint256 required);
    error SwapSlippage(uint256 received, uint256 minimum);
    error ZeroAmount();
    error Reentrancy();

    // ---------------------------------------------------------------------
    // Types
    // ---------------------------------------------------------------------

    struct LiquidationRequest {
        address pool;             // Aave-compatible pool, must be whitelisted
        address collateralAsset;  // seized collateral
        address debtAsset;        // asset borrowed and repaid
        address user;             // borrower being liquidated
        uint256 repayAmount;      // flash loan size
        uint256 minProfit;        // required net gain, in debtAsset units
        address router;           // must be whitelisted
        uint24 poolFee;           // Uniswap fee tier for the swap
        uint256 minSwapOut;       // slippage floor, in debtAsset units
        uint256 deadline;
        uint256 gasCostWei;       // declared gas cost, checked by guardrails
    }

    struct ArbRequest {
        address pool;             // flash loan source
        address asset;            // borrowed asset
        uint256 amount;
        uint256 minProfit;
        address routerA;
        address tokenMid;
        uint24 feeA;
        address routerB;
        uint24 feeB;
        uint256 minSwapOutA;
        uint256 minSwapOutB;
        uint256 deadline;
        uint256 gasCostWei;
    }

    // ---------------------------------------------------------------------
    // State
    // ---------------------------------------------------------------------

    /// @notice Starts paused. Nothing can execute until a human unpauses.
    bool public paused = true;

    Guardrails public guardrails;

    mapping(address => bool) public whitelistedPool;
    mapping(address => bool) public whitelistedRouter;
    mapping(address => bool) public whitelistedAsset;

    /// @notice Set for the duration of an execution so a stray callback from a
    ///         whitelisted pool cannot be used to run an operation nobody asked
    ///         for.
    bool private _operationActive;

    /// @notice Asset the current operation must end up holding more of.
    address private _profitAsset;

    uint256 private _reentrancyLock = 1;

    event PausedSet(bool paused);
    event GuardrailsSet(address indexed guardrails);
    event PoolWhitelisted(address indexed pool, bool allowed);
    event RouterWhitelisted(address indexed router, bool allowed);
    event AssetWhitelisted(address indexed asset, bool allowed);
    event LiquidationExecuted(address indexed user, uint256 repayAmount, uint256 profit);
    event ArbitrageExecuted(uint256 amount, uint256 profit);
    event Swept(address indexed asset, address indexed to, uint256 amount);

    modifier whenNotPaused() {
        if (paused) revert Paused();
        _;
    }

    modifier nonReentrant() {
        if (_reentrancyLock != 1) revert Reentrancy();
        _reentrancyLock = 2;
        _;
        _reentrancyLock = 1;
    }

    constructor(address owner_, address guardrails_) Ownable2Step(owner_) {
        guardrails = Guardrails(guardrails_);
        emit GuardrailsSet(guardrails_);
    }

    // ---------------------------------------------------------------------
    // Owner controls
    // ---------------------------------------------------------------------

    function setPaused(bool paused_) external onlyOwner {
        paused = paused_;
        emit PausedSet(paused_);
    }

    function setGuardrails(address guardrails_) external onlyOwner {
        if (guardrails_ == address(0)) revert ZeroAddress();
        guardrails = Guardrails(guardrails_);
        emit GuardrailsSet(guardrails_);
    }

    function setPool(address pool, bool allowed) external onlyOwner {
        whitelistedPool[pool] = allowed;
        emit PoolWhitelisted(pool, allowed);
    }

    function setRouter(address router, bool allowed) external onlyOwner {
        whitelistedRouter[router] = allowed;
        emit RouterWhitelisted(router, allowed);
    }

    function setAsset(address asset, bool allowed) external onlyOwner {
        whitelistedAsset[asset] = allowed;
        emit AssetWhitelisted(asset, allowed);
    }

    /// @notice Move realised profit to cold storage. The executor is not a vault.
    function sweep(address asset, address to, uint256 amount) external onlyOwner {
        if (to == address(0)) revert ZeroAddress();
        IERC20(asset).transfer(to, amount);
        emit Swept(asset, to, amount);
    }

    // ---------------------------------------------------------------------
    // Liquidation
    // ---------------------------------------------------------------------

    /// @notice Flash-borrow the debt asset, liquidate, swap the seized
    ///         collateral back, repay the loan, and keep the difference.
    /// @dev Reverts unless the contract ends the call holding at least
    ///      `req.minProfit` more of the debt asset than it started with.
    function executeLiquidation(LiquidationRequest calldata req)
        external
        onlyOwner
        nonReentrant
        whenNotPaused
        returns (uint256 profit)
    {
        _validateLiquidation(req);

        if (_operationActive) revert OperationInProgress();
        _operationActive = true;
        _profitAsset = req.debtAsset;

        uint256 balanceBefore = IERC20(req.debtAsset).balanceOf(address(this));

        IAaveV3Pool(req.pool).flashLoanSimple(
            address(this),
            req.debtAsset,
            req.repayAmount,
            abi.encode(req),
            0
        );

        uint256 balanceAfter = IERC20(req.debtAsset).balanceOf(address(this));
        _operationActive = false;

        // Belt and braces: the callback already asserted this, but measuring the
        // true end state is the authoritative check.
        uint256 required = balanceBefore + req.minProfit;
        if (balanceAfter < required) revert InsufficientProfit(balanceAfter, required);

        profit = balanceAfter - balanceBefore;

        guardrails.recordOutcome(0);
        emit LiquidationExecuted(req.user, req.repayAmount, profit);
    }

    // ---------------------------------------------------------------------
    // Arbitrage
    // ---------------------------------------------------------------------

    /// @notice Flash-borrow, swap A -> mid -> A across two whitelisted routers,
    ///         repay, keep the difference.
    function executeArbitrage(ArbRequest calldata req)
        external
        onlyOwner
        nonReentrant
        whenNotPaused
        returns (uint256 profit)
    {
        _validateArb(req);

        if (_operationActive) revert OperationInProgress();
        _operationActive = true;
        _profitAsset = req.asset;

        uint256 balanceBefore = IERC20(req.asset).balanceOf(address(this));

        IAaveV3Pool(req.pool).flashLoanSimple(
            address(this),
            req.asset,
            req.amount,
            abi.encode(req),
            0
        );

        uint256 balanceAfter = IERC20(req.asset).balanceOf(address(this));
        _operationActive = false;

        uint256 required = balanceBefore + req.minProfit;
        if (balanceAfter < required) revert InsufficientProfit(balanceAfter, required);

        profit = balanceAfter - balanceBefore;

        guardrails.recordOutcome(0);
        emit ArbitrageExecuted(req.amount, profit);
    }

    // ---------------------------------------------------------------------
    // Flash loan callback
    // ---------------------------------------------------------------------

    /// @inheritdoc IFlashLoanSimpleReceiver
    function executeOperation(
        address asset,
        uint256 amount,
        uint256 premium,
        address initiator,
        bytes calldata params
    ) external override returns (bool) {
        // Only a whitelisted pool may call back, and only on our own behalf.
        if (!whitelistedPool[msg.sender]) revert UnauthorizedPool(msg.sender);
        if (initiator != address(this)) revert NotSelf();
        if (!_operationActive) revert NoOperationInProgress();
        if (asset != _profitAsset) revert AssetMismatch(_profitAsset, asset);

        // Two request shapes share one callback; discriminate on the first word.
        // Liquidation requests encode 11 fields, arb requests 13. Rather than
        // guess, we try the liquidation decode and fall back to arb only if the
        // pool address word matches the caller.
        if (_looksLikeLiquidation(params, msg.sender)) {
            _runLiquidation(asset, amount, premium, abi.decode(params, (LiquidationRequest)));
        } else {
            _runArb(asset, amount, premium, abi.decode(params, (ArbRequest)));
        }

        // The pool pulls repayment after this returns. Approve exactly that.
        IERC20(asset).approve(msg.sender, amount + premium);
        return true;
    }

    // ---------------------------------------------------------------------
    // Internals
    // ---------------------------------------------------------------------

    function _runLiquidation(
        address asset,
        uint256 amount,
        uint256 premium,
        LiquidationRequest memory req
    ) internal {
        if (req.pool != msg.sender) revert PoolMismatch(req.pool, msg.sender);

        // 1. Repay the borrower's debt, receive the collateral.
        IERC20(asset).approve(req.pool, amount);
        IAaveV3Pool(req.pool).liquidationCall(
            req.collateralAsset,
            req.debtAsset,
            req.user,
            amount,
            false
        );

        // 2. Swap the seized collateral into the debt asset.
        uint256 collateralBalance = IERC20(req.collateralAsset).balanceOf(address(this));
        IERC20(req.collateralAsset).approve(req.router, collateralBalance);

        uint256 received = ISwapRouter(req.router).exactInputSingle(
            ISwapRouter.ExactInputSingleParams({
                tokenIn: req.collateralAsset,
                tokenOut: req.debtAsset,
                fee: req.poolFee,
                recipient: address(this),
                amountIn: collateralBalance,
                amountOutMinimum: req.minSwapOut,
                sqrtPriceLimitX96: 0
            })
        );

        if (received < req.minSwapOut) revert SwapSlippage(received, req.minSwapOut);

        // 3. The whole point: we must be able to repay AND clear minProfit.
        uint256 balance = IERC20(asset).balanceOf(address(this));
        uint256 required = amount + premium + req.minProfit;
        if (balance < required) revert InsufficientProfit(balance, required);
    }

    function _runArb(
        address asset,
        uint256 amount,
        uint256 premium,
        ArbRequest memory req
    ) internal {
        if (req.pool != msg.sender) revert PoolMismatch(req.pool, msg.sender);

        // Leg A: asset -> mid
        IERC20(asset).approve(req.routerA, amount);
        uint256 midAmount = ISwapRouter(req.routerA).exactInputSingle(
            ISwapRouter.ExactInputSingleParams({
                tokenIn: asset,
                tokenOut: req.tokenMid,
                fee: req.feeA,
                recipient: address(this),
                amountIn: amount,
                amountOutMinimum: req.minSwapOutA,
                sqrtPriceLimitX96: 0
            })
        );
        if (midAmount < req.minSwapOutA) revert SwapSlippage(midAmount, req.minSwapOutA);

        // Leg B: mid -> asset
        IERC20(req.tokenMid).approve(req.routerB, midAmount);
        uint256 backAmount = ISwapRouter(req.routerB).exactInputSingle(
            ISwapRouter.ExactInputSingleParams({
                tokenIn: req.tokenMid,
                tokenOut: asset,
                fee: req.feeB,
                recipient: address(this),
                amountIn: midAmount,
                amountOutMinimum: req.minSwapOutB,
                sqrtPriceLimitX96: 0
            })
        );
        if (backAmount < req.minSwapOutB) revert SwapSlippage(backAmount, req.minSwapOutB);

        uint256 balance = IERC20(asset).balanceOf(address(this));
        uint256 required = amount + premium + req.minProfit;
        if (balance < required) revert InsufficientProfit(balance, required);
    }

    /// @dev Distinguish request shapes by checking whether the first decoded
    ///      address equals the caller. Both structs start with `pool`, so this
    ///      is safe: a liquidation request from pool P has pool == P, and an arb
    ///      request from pool P likewise. We use field count as the tiebreaker.
    function _looksLikeLiquidation(bytes calldata params, address caller) internal pure returns (bool) {
        if (params.length < 32) return false;
        address first = abi.decode(params[:32], (address));
        if (first != caller) return false;
        // 11 words vs 13 words distinguishes the two structs.
        return params.length == 11 * 32;
    }

    function _validateLiquidation(LiquidationRequest calldata req) internal view {
        if (req.repayAmount == 0) revert ZeroAmount();
        if (block.timestamp > req.deadline) revert DeadlinePassed(req.deadline);
        if (!whitelistedPool[req.pool]) revert UnauthorizedPool(req.pool);
        if (!whitelistedRouter[req.router]) revert UnauthorizedRouter(req.router);
        if (!whitelistedAsset[req.debtAsset]) revert UnauthorizedAsset(req.debtAsset);
        if (!whitelistedAsset[req.collateralAsset]) revert UnauthorizedAsset(req.collateralAsset);
        guardrails.checkPreTrade(req.repayAmount, req.gasCostWei);
    }

    function _validateArb(ArbRequest calldata req) internal view {
        if (req.amount == 0) revert ZeroAmount();
        if (block.timestamp > req.deadline) revert DeadlinePassed(req.deadline);
        if (!whitelistedPool[req.pool]) revert UnauthorizedPool(req.pool);
        if (!whitelistedRouter[req.routerA]) revert UnauthorizedRouter(req.routerA);
        if (!whitelistedRouter[req.routerB]) revert UnauthorizedRouter(req.routerB);
        if (!whitelistedAsset[req.asset]) revert UnauthorizedAsset(req.asset);
        guardrails.checkPreTrade(req.amount, req.gasCostWei);
    }
}
