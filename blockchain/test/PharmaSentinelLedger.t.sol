// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

import {PharmaSentinelLedger} from "../contracts/PharmaSentinelLedger.sol";

/// Minimal Foundry cheatcode interface (no forge-std / no git dependency needed).
interface Vm {
    struct Log {
        bytes32[] topics;
        bytes data;
        address emitter;
    }

    function prank(address) external;
    function startPrank(address) external;
    function stopPrank() external;
    function expectRevert(bytes calldata) external;
    function expectRevert(bytes4) external;
    function expectRevert() external;
    function warp(uint256) external;
    function roll(uint256) external;
    function recordLogs() external;
    function getRecordedLogs() external returns (Log[] memory);
}

contract PharmaSentinelLedgerTest {
    bool public IS_TEST = true;
    Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    PharmaSentinelLedger ledger;
    address constant WRITER = address(0xA11CE);
    address constant STRANGER = address(0xBAD);
    address constant SECOND_WRITER = address(0xB0B);

    bytes32 constant TOPIC = keccak256("LifecycleEventAnchored(bytes32,uint64,uint16,bytes32,bytes32,uint64,uint8,uint16,address)");

    function setUp() public {
        vm.warp(1_800_000_000);
        vm.roll(100);
        ledger = new PharmaSentinelLedger(WRITER);
    }

    // ---------------------------------------------------------------- helpers
    function _ev(uint64 seq, string memory key) internal view returns (PharmaSentinelLedger.EventInput memory e) {
        e.eventId = keccak256(abi.encodePacked("evt:", key));
        e.sequence = seq;
        e.eventType = 1;
        e.schemaVersion = 1;
        e.origin = 1;
        e.payloadHash = keccak256(abi.encodePacked("payload:", key));
        e.entityRef = keccak256(abi.encodePacked("BATCH:", key));
        e.operationTime = uint64(block.timestamp) - 10;
    }

    function _assert(bool ok, string memory why) internal pure {
        require(ok, why);
    }

    // ---------------------------------------------------------------- authorised writer
    function testAuthorizedWriterAnchors() public {
        PharmaSentinelLedger.EventInput memory e = _ev(1, "a");
        vm.prank(WRITER);
        ledger.anchorEvent(e);
        _assert(ledger.eventCount() == 1, "count");
        _assert(ledger.exists(e.eventId), "exists");
        PharmaSentinelLedger.EventRecord memory r = ledger.getEvent(e.eventId);
        _assert(r.payloadHash == e.payloadHash, "hash");
        _assert(r.entityRef == e.entityRef, "entity");
        _assert(r.sequence == 1 && r.eventType == 1 && r.schemaVersion == 1 && r.origin == 1, "meta");
        _assert(r.operationTime == e.operationTime, "optime");
        _assert(r.anchoredAt == block.timestamp && r.blockNumber == block.number, "anchor time");
        _assert(r.writer == WRITER, "writer");
        _assert(ledger.eventIdAt(1) == e.eventId, "index");
        _assert(ledger.matches(e.eventId, e.payloadHash), "matches");
        _assert(!ledger.matches(e.eventId, keccak256("other")), "mismatch detected");
    }

    function testUnauthorizedWriterRefused() public {
        PharmaSentinelLedger.EventInput memory e = _ev(1, "a");
        vm.prank(STRANGER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.NotWriter.selector, STRANGER));
        ledger.anchorEvent(e);
        _assert(ledger.eventCount() == 0, "nothing stored");
    }

    function testOnlyAdminManagesWriters() public {
        vm.prank(STRANGER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.NotAdmin.selector, STRANGER));
        ledger.setWriter(STRANGER, true);
        // The writer itself is not the admin either.
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.NotAdmin.selector, WRITER));
        ledger.setWriter(SECOND_WRITER, true);
        ledger.setWriter(SECOND_WRITER, true); // admin = this test contract
        _assert(ledger.isWriter(SECOND_WRITER), "added");
        ledger.setWriter(WRITER, false);
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.NotWriter.selector, WRITER));
        ledger.anchorEvent(_ev(1, "x"));
    }

    // ---------------------------------------------------------------- duplicates / append-only
    function testDuplicateEventRejected() public {
        PharmaSentinelLedger.EventInput memory e = _ev(1, "a");
        vm.prank(WRITER);
        ledger.anchorEvent(e);
        PharmaSentinelLedger.EventInput memory again = _ev(2, "a"); // same eventId, next sequence
        again.payloadHash = keccak256("tampered");
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.DuplicateEvent.selector, e.eventId));
        ledger.anchorEvent(again);
        // The original commitment is unchanged (append-only).
        _assert(ledger.getEvent(e.eventId).payloadHash == e.payloadHash, "unchanged");
        _assert(ledger.eventCount() == 1, "count");
    }

    function testAppendOnlyNoMutation() public {
        vm.startPrank(WRITER);
        ledger.anchorEvent(_ev(1, "a"));
        ledger.anchorEvent(_ev(2, "b"));
        vm.stopPrank();
        bytes32 h1 = ledger.getEvent(_ev(1, "a").eventId).payloadHash;
        // Re-submitting event "a" (any sequence) never overwrites it.
        PharmaSentinelLedger.EventInput memory e = _ev(3, "a");
        e.payloadHash = keccak256("changed");
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.DuplicateEvent.selector, e.eventId));
        ledger.anchorEvent(e);
        _assert(ledger.getEvent(_ev(1, "a").eventId).payloadHash == h1, "still original");
        // Admin rights do not allow editing either: there is no edit/delete function at all.
        _assert(ledger.eventCount() == 2, "count");
    }

    // ---------------------------------------------------------------- ordering
    function testLifecycleOrderingEnforced() public {
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.OutOfOrder.selector, uint64(1), uint64(2)));
        ledger.anchorEvent(_ev(2, "b"));
        vm.startPrank(WRITER);
        ledger.anchorEvent(_ev(1, "a"));
        ledger.anchorEvent(_ev(2, "b"));
        vm.stopPrank();
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.OutOfOrder.selector, uint64(3), uint64(5)));
        ledger.anchorEvent(_ev(5, "e"));
        _assert(ledger.eventIdAt(2) == _ev(2, "b").eventId, "order kept");
    }

    function testIndependentEventsKeepTheirOwnData() public {
        PharmaSentinelLedger.EventInput memory a = _ev(1, "batch-A");
        PharmaSentinelLedger.EventInput memory b = _ev(2, "batch-B");
        b.eventType = 12;
        vm.startPrank(WRITER);
        ledger.anchorEvent(a);
        ledger.anchorEvent(b);
        vm.stopPrank();
        PharmaSentinelLedger.EventRecord memory ra = ledger.getEvent(a.eventId);
        PharmaSentinelLedger.EventRecord memory rb = ledger.getEvent(b.eventId);
        _assert(ra.entityRef != rb.entityRef && ra.payloadHash != rb.payloadHash, "independent");
        _assert(ra.eventType == 1 && rb.eventType == 12, "types");
    }

    // ---------------------------------------------------------------- batch anchoring
    function testBatchAnchoringIsAtomic() public {
        PharmaSentinelLedger.EventInput[] memory es = new PharmaSentinelLedger.EventInput[](3);
        es[0] = _ev(1, "a");
        es[1] = _ev(2, "b");
        es[2] = _ev(2, "c"); // wrong sequence -> whole call reverts
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.OutOfOrder.selector, uint64(3), uint64(2)));
        ledger.anchorEvents(es);
        _assert(ledger.eventCount() == 0, "nothing partially stored");
        es[2] = _ev(3, "c");
        vm.prank(WRITER);
        ledger.anchorEvents(es);
        _assert(ledger.eventCount() == 3, "all stored");
    }

    function testBatchLimits() public {
        PharmaSentinelLedger.EventInput[] memory none = new PharmaSentinelLedger.EventInput[](0);
        vm.prank(WRITER);
        vm.expectRevert(PharmaSentinelLedger.EmptyBatch.selector);
        ledger.anchorEvents(none);
        PharmaSentinelLedger.EventInput[] memory big = new PharmaSentinelLedger.EventInput[](41);
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.BatchTooLarge.selector, uint256(41)));
        ledger.anchorEvents(big);
    }

    // ---------------------------------------------------------------- invalid inputs
    function _expectInvalid(PharmaSentinelLedger.EventInput memory e, string memory reason) internal {
        vm.prank(WRITER);
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.InvalidInput.selector, reason));
        ledger.anchorEvent(e);
    }

    function testInvalidInputsRejected() public {
        PharmaSentinelLedger.EventInput memory e = _ev(1, "a");
        e.eventId = bytes32(0);
        _expectInvalid(e, "eventId is zero");
        e = _ev(1, "a");
        e.payloadHash = bytes32(0);
        _expectInvalid(e, "payloadHash is zero");
        e = _ev(1, "a");
        e.entityRef = bytes32(0);
        _expectInvalid(e, "entityRef is zero");
        e = _ev(1, "a");
        e.eventType = 0;
        _expectInvalid(e, "eventType out of range");
        e = _ev(1, "a");
        e.eventType = 14;
        _expectInvalid(e, "eventType out of range");
        e = _ev(1, "a");
        e.schemaVersion = 0;
        _expectInvalid(e, "schemaVersion is zero");
        e = _ev(1, "a");
        e.origin = 0;
        _expectInvalid(e, "origin out of range");
        e = _ev(1, "a");
        e.origin = 4;
        _expectInvalid(e, "origin out of range");
        e = _ev(1, "a");
        e.operationTime = 0;
        _expectInvalid(e, "operationTime is zero");
        e = _ev(1, "a");
        e.operationTime = uint64(block.timestamp) + 301;
        _expectInvalid(e, "operationTime in future");
        _assert(ledger.eventCount() == 0, "nothing stored");
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.InvalidInput.selector, "unknown event"));
        ledger.getEvent(keccak256("nope"));
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.InvalidInput.selector, "sequence out of range"));
        ledger.eventIdAt(1);
    }

    function testZeroWriterRejected() public {
        vm.expectRevert(abi.encodeWithSelector(PharmaSentinelLedger.InvalidInput.selector, "writer is zero"));
        new PharmaSentinelLedger(address(0));
    }

    function testHistoricalOriginsAccepted() public {
        PharmaSentinelLedger.EventInput memory retro = _ev(1, "old");
        retro.origin = 2;
        retro.operationTime = 1_700_000_000; // long ago – original timestamp preserved
        PharmaSentinelLedger.EventInput memory base = _ev(2, "base");
        base.origin = 3;
        base.eventType = 13;
        vm.startPrank(WRITER);
        ledger.anchorEvent(retro);
        ledger.anchorEvent(base);
        vm.stopPrank();
        PharmaSentinelLedger.EventRecord memory r = ledger.getEvent(retro.eventId);
        _assert(r.origin == 2 && r.operationTime == 1_700_000_000 && r.anchoredAt == block.timestamp, "retro");
        _assert(ledger.getEvent(base.eventId).eventType == 13, "baseline");
    }

    // ---------------------------------------------------------------- logs
    function testEmitsLifecycleLog() public {
        PharmaSentinelLedger.EventInput memory e = _ev(1, "log");
        e.eventType = 7;
        vm.recordLogs();
        vm.prank(WRITER);
        ledger.anchorEvent(e);
        Vm.Log[] memory logs = vm.getRecordedLogs();
        _assert(logs.length == 1, "one log");
        Vm.Log memory l = logs[0];
        _assert(l.emitter == address(ledger), "emitter");
        _assert(l.topics.length == 4, "topics");
        _assert(l.topics[0] == TOPIC, "signature");
        _assert(l.topics[1] == e.eventId, "eventId topic");
        _assert(uint256(l.topics[2]) == 1, "sequence topic");
        _assert(uint256(l.topics[3]) == 7, "type topic");
        (bytes32 ph, bytes32 er, uint64 ot, uint8 origin, uint16 sv, address w) =
            abi.decode(l.data, (bytes32, bytes32, uint64, uint8, uint16, address));
        _assert(ph == e.payloadHash && er == e.entityRef && ot == e.operationTime, "data");
        _assert(origin == 1 && sv == 1 && w == WRITER, "data2");
    }

    function testNoValueAccepted() public {
        // The contract has no payable function and no receive/fallback: sending value fails.
        (bool ok,) = address(ledger).call{value: 1}("");
        _assert(!ok, "no ether accepted");
    }

    receive() external payable {}
}
