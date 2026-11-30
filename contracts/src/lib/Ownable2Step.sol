// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

/// @title Minimal two-step ownership transfer.
/// @notice Written in-tree rather than pulled from a dependency, because the
///         whole point of this suite is that it is small enough to read in one
///         sitting. Two-step transfer matters here: a typo in the owner address
///         must not be able to orphan the contract that holds the gas budget.
abstract contract Ownable {
    error NotOwner();
    error NotPendingOwner();
    error ZeroAddress();

    address public owner;
    address public pendingOwner;

    event OwnershipTransferStarted(address indexed previous, address indexed next);
    event OwnershipTransferred(address indexed previous, address indexed next);

    constructor(address initialOwner) {
        if (initialOwner == address(0)) revert ZeroAddress();
        owner = initialOwner;
        emit OwnershipTransferred(address(0), initialOwner);
    }

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotOwner();
        _;
    }

    function transferOwnership(address next) external onlyOwner {
        if (next == address(0)) revert ZeroAddress();
        pendingOwner = next;
        emit OwnershipTransferStarted(owner, next);
    }

    function acceptOwnership() external {
        if (msg.sender != pendingOwner) revert NotPendingOwner();
        address previous = owner;
        owner = pendingOwner;
        pendingOwner = address(0);
        emit OwnershipTransferred(previous, owner);
    }
}

/// @notice Ownership transfer that requires the new owner to accept.
abstract contract Ownable2Step is Ownable {
    constructor(address initialOwner) Ownable(initialOwner) {}
}
