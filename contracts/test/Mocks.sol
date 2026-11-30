// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {IERC20, IAaveV3Pool, ISwapRouter} from "../src/interfaces/Interfaces.sol";

/// @notice Minimal ERC20 with open minting, for tests only.
contract MockERC20 is IERC20 {
    string public name;
    string public symbol;
    uint8 public immutable _decimals;
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    constructor(string memory n, string memory s, uint8 d) {
        name = n;
        symbol = s;
        _decimals = d;
    }

    function decimals() external view returns (uint8) {
        return _decimals;
    }

    function mint(address to, uint256 amount) external {
        balanceOf[to] += amount;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        return true;
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        require(balanceOf[msg.sender] >= amount, "insufficient");
        balanceOf[msg.sender] -= amount;
        balanceOf[to] += amount;
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        require(balanceOf[from] >= amount, "insufficient");
        require(allowance[from][msg.sender] >= amount, "not approved");
        allowance[from][msg.sender] -= amount;
        balanceOf[from] -= amount;
        balanceOf[to] += amount;
        return true;
    }
}

/// @notice Aave-shaped pool that lends, lets the receiver liquidate, and pulls
///         repayment. Configurable premium so tests can prove the fee is
///         accounted for.
contract MockAavePool {
    uint128 public premiumBps;
    /// @notice Collateral handed to the liquidator per unit of debt repaid.
    uint256 public collateralPerDebt = 1.05e18;

    constructor(uint128 premiumBps_) {
        premiumBps = premiumBps_;
    }

    function setCollateralPerDebt(uint256 v) external {
        collateralPerDebt = v;
    }

    function FLASHLOAN_PREMIUM_TOTAL() external view returns (uint128) {
        return premiumBps;
    }

    function flashLoanSimple(
        address receiver,
        address asset,
        uint256 amount,
        bytes calldata params,
        uint16
    ) external {
        // Fund the receiver.
        MockERC20(asset).mint(receiver, amount);
        uint256 premium = (amount * premiumBps) / 10_000;

        require(
            IFlashLoanSimpleReceiver(receiver).executeOperation(
                asset, amount, premium, receiver, params
            ),
            "callback failed"
        );

        // Pull repayment.
        MockERC20(asset).transferFrom(receiver, address(this), amount + premium);
    }

    function liquidationCall(
        address collateralAsset,
        address debtAsset,
        address,
        uint256 debtToCover,
        bool
    ) external {
        // Burn the debt the liquidator repaid.
        MockERC20(debtAsset).transferFrom(msg.sender, address(this), debtToCover);
        // Hand over collateral at the configured bonus.
        uint256 collateralOut = (debtToCover * collateralPerDebt) / 1e18;
        MockERC20(collateralAsset).mint(msg.sender, collateralOut);
    }
}

interface IFlashLoanSimpleReceiver {
    function executeOperation(
        address asset,
        uint256 amount,
        uint256 premium,
        address initiator,
        bytes calldata params
    ) external returns (bool);
}

/// @notice Router that swaps at a fixed rate, so tests can dial profit up and
///         down deterministically.
contract MockRouter is ISwapRouter {
    /// @notice Output per unit of input, scaled 1e18.
    uint256 public rate = 1e18;

    function setRate(uint256 r) external {
        rate = r;
    }

    function exactInputSingle(ExactInputSingleParams calldata p)
        external
        returns (uint256 amountOut)
    {
        require(p.amountIn >= p.amountOutMinimum, "slippage");
        MockERC20(p.tokenIn).transferFrom(msg.sender, address(this), p.amountIn);
        amountOut = (p.amountIn * rate) / 1e18;
        require(amountOut >= p.amountOutMinimum, "slippage");
        MockERC20(p.tokenOut).mint(p.recipient, amountOut);
    }
}
