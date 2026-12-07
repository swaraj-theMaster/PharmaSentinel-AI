// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {PharmaSentinelReconciliation} from "../contracts/PharmaSentinelReconciliation.sol";

/// Minimal Foundry cheatcode interface (no forge-std / no git dependency needed).
interface Vm2 {
    function prank(address) external;
    function expectRevert(bytes calldata) external;
    function expectRevert() external;
    function warp(uint256) external;
    function roll(uint256) external;
}

/// Stage 11: the companion reconciliation contract (carton loss dispositions only).
contract PharmaSentinelReconciliationTest {
    bool public IS_TEST = true;
    Vm2 constant vm = Vm2(address(uint160(uint256(keccak256("hevm cheat code")))));

    PharmaSentinelReconciliation rec;
    address constant WRITER = address(0xA11CE);
    address constant STRANGER = address(0xBAD);

    function setUp() public {
        vm.warp(1_800_000_000);
        vm.roll(100);
        rec = new PharmaSentinelReconciliation(WRITER);
    }

    function _ev(uint64 seq, string memory key) internal view returns (PharmaSentinelReconciliation.EventInput memory e) {
        e.eventId = keccak256(abi.encodePacked("loss:", key));
        e.sequence = seq;
        e.eventType = 1;
        e.schemaVersion = 1;
        e.origin = 1;
        e.payloadHash = keccak256(abi.encodePacked("payload:", key));
        e.entityRef = keccak256(abi.encodePacked("PACKAGE:", key));
        e.operationTime = uint64(block.timestamp) - 10;
    }

    function _assert(bool ok, string memory why) internal pure {
        require(ok, why);
    }

    function testOnlyLossDispositionTypeAccepted() public {
        _assert(rec.MAX_EVENT_TYPE() == 1, "one event type");
        PharmaSentinelReconciliation.EventInput memory e = _ev(1, "a");
        vm.prank(WRITER);
        rec.anchorEvent(e);
        _assert(rec.eventCount() == 1 && rec.matches(e.eventId, e.payloadHash), "anchored");
        PharmaSentinelReconciliation.EventInput memory bad = _ev(2, "b");
        bad.eventType = 2;   // a lifecycle type of the original ledger is NOT accepted here
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelReconciliation.InvalidInput.selector, "eventType out of range"));
        rec.anchorEvent(bad);
    }

    function testUnauthorizedWriterRefused() public {
        PharmaSentinelReconciliation.EventInput memory e = _ev(1, "a");
        vm.prank(STRANGER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelReconciliation.NotWriter.selector, STRANGER));
        rec.anchorEvent(e);
        _assert(rec.eventCount() == 0, "nothing stored");
    }

    function testDuplicateDispositionRejected() public {
        PharmaSentinelReconciliation.EventInput memory e = _ev(1, "a");
        vm.prank(WRITER);
        rec.anchorEvent(e);
        e.sequence = 2;
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelReconciliation.DuplicateEvent.selector, e.eventId));
        rec.anchorEvent(e);
        _assert(rec.eventCount() == 1, "still one");
    }

    function testSequenceAndAppendOnly() public {
        PharmaSentinelReconciliation.EventInput memory e = _ev(2, "a");
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelReconciliation.OutOfOrder.selector, uint64(1), uint64(2)));
        rec.anchorEvent(e);
        e.sequence = 1;
        vm.prank(WRITER);
        rec.anchorEvent(e);
        PharmaSentinelReconciliation.EventRecord memory r = rec.getEvent(e.eventId);
        _assert(r.payloadHash == e.payloadHash && r.sequence == 1 && r.writer == WRITER, "record kept");
        _assert(rec.eventIdAt(1) == e.eventId, "index");
    }

    function testNoValueAccepted() public {
        (bool ok,) = address(rec).call{value: 1}("");
        _assert(!ok, "plain value transfer refused");
    }
}
