// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {Ownable2Step, Ownable} from "./lib/Ownable2Step.sol";

/// @title On-chain caps for the UCIP executor.
/// @notice These live on-chain on purpose. A compromised off-chain bot can
///         ask the executor to do something stupid, but it cannot ask it to
///         exceed these numbers. That is the difference between "I hope the
///         bot behaves" and "the bot is structurally unable to misbehave".
contract Guardrails is Ownable2Step {
    error EmergencyStopped();
    error PositionTooLarge(uint256 requested, uint256 max);
    error GasTooExpensive(uint256 gasCost, uint256 max);
    error DailyLossExceeded(uint256 loss, uint256 max);
    error CooldownActive(uint256 readyAt);
    error NotExecutor();

    /// @notice Only this address may record outcomes.
    address public executor;

    /// @notice Hard stop. Independent of the executor's own pause flag so a
    ///         single compromised key cannot clear both.
    bool public emergencyStopped;

    /// @notice Largest single position, in the debt asset's native units.
    uint256 public maxPosition;

    /// @notice Largest gas spend per transaction, in wei.
    uint256 public maxGasPerTx;

    /// @notice Largest cumulative realised loss per UTC day, in wei.
    uint256 public maxDailyLoss;

    /// @notice Minimum seconds between submissions.
    uint256 public cooldownSeconds;

    uint256 public dayStart;
    uint256 public realisedLossToday;
    uint256 public lastExecutionAt;

    event CapsUpdated(uint256 maxPosition, uint256 maxGasPerTx, uint256 maxDailyLoss, uint256 cooldown);
    event EmergencyStopSet(bool stopped);
    event ExecutorSet(address indexed executor);
    event LossRecorded(uint256 amount, uint256 lossToday);

    modifier onlyExecutor() {
        if (msg.sender != executor) revert NotExecutor();
        _;
    }

    constructor(
        address owner_,
        uint256 maxPosition_,
        uint256 maxGasPerTx_,
        uint256 maxDailyLoss_,
        uint256 cooldownSeconds_
    ) Ownable2Step(owner_) {
        maxPosition = maxPosition_;
        maxGasPerTx = maxGasPerTx_;
        maxDailyLoss = maxDailyLoss_;
        cooldownSeconds = cooldownSeconds_;
        dayStart = _today();
        emit CapsUpdated(maxPosition_, maxGasPerTx_, maxDailyLoss_, cooldownSeconds_);
    }

    function setExecutor(address executor_) external onlyOwner {
        executor = executor_;
        emit ExecutorSet(executor_);
    }

    function setCaps(
        uint256 maxPosition_,
        uint256 maxGasPerTx_,
        uint256 maxDailyLoss_,
        uint256 cooldownSeconds_
    ) external onlyOwner {
        maxPosition = maxPosition_;
        maxGasPerTx = maxGasPerTx_;
        maxDailyLoss = maxDailyLoss_;
        cooldownSeconds = cooldownSeconds_;
        emit CapsUpdated(maxPosition_, maxGasPerTx_, maxDailyLoss_, cooldownSeconds_);
    }

    function setEmergencyStop(bool stopped) external onlyOwner {
        emergencyStopped = stopped;
        emit EmergencyStopSet(stopped);
    }

    /// @notice Called by the executor before it does anything.
    function checkPreTrade(uint256 positionSize, uint256 gasCost) external view {
        if (emergencyStopped) revert EmergencyStopped();
        if (positionSize > maxPosition) revert PositionTooLarge(positionSize, maxPosition);
        if (gasCost > maxGasPerTx) revert GasTooExpensive(gasCost, maxGasPerTx);
        // A cooldown only makes sense between executions. Before the first one
        // `lastExecutionAt` is zero, and enforcing the cooldown from deployment
        // would block the very first trade for no reason.
        if (lastExecutionAt != 0 && block.timestamp < lastExecutionAt + cooldownSeconds) {
            revert CooldownActive(lastExecutionAt + cooldownSeconds);
        }
        uint256 lossSoFar = _rolloverAndRead();
        if (lossSoFar > maxDailyLoss) revert DailyLossExceeded(lossSoFar, maxDailyLoss);
    }

    /// @notice Called by the executor after a transaction settles.
    /// @param loss Realised loss in wei; zero when the trade made money.
    function recordOutcome(uint256 loss) external onlyExecutor {
        _rollover();
        lastExecutionAt = block.timestamp;
        if (loss > 0) {
            realisedLossToday += loss;
            emit LossRecorded(loss, realisedLossToday);
        }
    }

    function lossToday() external view returns (uint256) {
        if (_today() != dayStart) return 0;
        return realisedLossToday;
    }

    function _today() internal view returns (uint256) {
        return block.timestamp / 1 days;
    }

    function _rollover() internal {
        if (_today() != dayStart) {
            dayStart = _today();
            realisedLossToday = 0;
        }
    }

    function _rolloverAndRead() internal view returns (uint256) {
        if (_today() != dayStart) return 0;
        return realisedLossToday;
    }
}
