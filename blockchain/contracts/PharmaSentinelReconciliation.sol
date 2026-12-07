// SPDX-License-Identifier: MIT
pragma solidity 0.8.30;

/// @title PharmaSentinelReconciliation – append-only INVENTORY RECONCILIATION evidence (Stage 11 companion contract)
/// @notice Companion to the deployed PharmaSentinelLedger (which is NOT changed or redeployed). The original contract
///         accepts lifecycle event types 1..13 only and has no type for an authorised permanent-loss disposition, so
///         reusing an unrelated type would misrepresent the evidence. This contract records ONLY reconciliation
///         dispositions on the SAME development chain, with its own sequence, writer list and deployment manifest.
/// @dev Same interface and trust model as PharmaSentinelLedger: Keccak-256 payload hash + non-personal entity
///      reference + ordering metadata; the backend holds the only writer key; no tokens, payments or value
///      transfers; zero gas price; anchored records can never be edited or deleted.
///      Event types: 1 = CARTON_LOSS_DISPOSITION (an authorised demo regulator recorded an outstanding carton as
///      permanently unaccounted for – an accounting disposition, not a statement about the physical medicine).
contract PharmaSentinelReconciliation {
    /// Highest valid event type (1 = carton loss disposition).
    uint16 public constant MAX_EVENT_TYPE = 1;
    /// Maximum events in one anchorEvents() call (bounded gas per transaction).
    uint256 public constant MAX_BATCH = 40;
    /// Operation timestamps may be at most this far in the future (clock skew allowance).
    uint64 public constant MAX_FUTURE_SKEW = 300;

    /// origin: 1 = native Stage 8 event, 2 = retrospectively anchored historical event,
    ///         3 = current-state baseline checkpoint.
    uint8 public constant ORIGIN_NATIVE = 1;
    uint8 public constant ORIGIN_RETROSPECTIVE = 2;
    uint8 public constant ORIGIN_BASELINE = 3;

    struct EventInput {
        bytes32 eventId;        // deterministic ID computed by the backend
        uint64 sequence;        // must be exactly eventCount() + 1
        uint16 eventType;       // 1..MAX_EVENT_TYPE
        uint16 schemaVersion;   // canonical payload schema version (>= 1)
        uint8 origin;           // ORIGIN_*
        bytes32 payloadHash;    // keccak256 of the canonical payload bytes
        bytes32 entityRef;      // keccak256 of a public business reference (never personal data)
        uint64 operationTime;   // original business-operation time (unix seconds, UTC)
    }

    struct EventRecord {
        bytes32 payloadHash;
        bytes32 entityRef;
        uint64 sequence;
        uint64 operationTime;
        uint64 anchoredAt;      // block timestamp when anchored
        uint64 blockNumber;
        uint16 eventType;
        uint16 schemaVersion;
        uint8 origin;
        address writer;
    }

    address public admin;
    mapping(address => bool) public isWriter;

    mapping(bytes32 => EventRecord) private _events;
    bytes32[] private _eventIds; // _eventIds[sequence - 1]

    event LifecycleEventAnchored(
        bytes32 indexed eventId,
        uint64 indexed sequence,
        uint16 indexed eventType,
        bytes32 payloadHash,
        bytes32 entityRef,
        uint64 operationTime,
        uint8 origin,
        uint16 schemaVersion,
        address writer
    );
    event WriterUpdated(address indexed writer, bool allowed, address indexed by);
    event AdminTransferred(address indexed previousAdmin, address indexed newAdmin);

    error NotAdmin(address caller);
    error NotWriter(address caller);
    error DuplicateEvent(bytes32 eventId);
    error OutOfOrder(uint64 expected, uint64 provided);
    error InvalidInput(string reason);
    error EmptyBatch();
    error BatchTooLarge(uint256 size);

    modifier onlyAdmin() {
        if (msg.sender != admin) revert NotAdmin(msg.sender);
        _;
    }

    modifier onlyWriter() {
        if (!isWriter[msg.sender]) revert NotWriter(msg.sender);
        _;
    }

    constructor(address initialWriter) {
        if (initialWriter == address(0)) revert InvalidInput("writer is zero");
        admin = msg.sender;
        isWriter[initialWriter] = true;
        emit AdminTransferred(address(0), msg.sender);
        emit WriterUpdated(initialWriter, true, msg.sender);
    }

    // ------------------------------------------------------------------ administration

    function setWriter(address writer, bool allowed) external onlyAdmin {
        if (writer == address(0)) revert InvalidInput("writer is zero");
        // forge-lint: disable-next-line(missing-events-access-control) – WriterUpdated is emitted below
        isWriter[writer] = allowed;
        emit WriterUpdated(writer, allowed, msg.sender);
    }

    function transferAdmin(address newAdmin) external onlyAdmin {
        if (newAdmin == address(0)) revert InvalidInput("admin is zero");
        emit AdminTransferred(admin, newAdmin);
        admin = newAdmin;
    }

    // ------------------------------------------------------------------ anchoring

    function anchorEvent(EventInput calldata e) external onlyWriter {
        _anchor(e);
    }

    function anchorEvents(EventInput[] calldata es) external onlyWriter {
        uint256 n = es.length;
        if (n == 0) revert EmptyBatch();
        if (n > MAX_BATCH) revert BatchTooLarge(n);
        for (uint256 i = 0; i < n; i++) {
            _anchor(es[i]);
        }
    }

    /// Lint review (Stage 8): reverts inside the anchorEvents loop are intentional – a batch is
    /// all-or-nothing. block.timestamp is only a sanity bound for operation times (our own validators).
    /// uint64 casts cannot truncate: block numbers / timestamps / array lengths stay far below 2^64.
    function _anchor(EventInput calldata e) private {
        if (e.eventId == bytes32(0)) revert InvalidInput("eventId is zero");
        if (e.payloadHash == bytes32(0)) revert InvalidInput("payloadHash is zero");
        if (e.entityRef == bytes32(0)) revert InvalidInput("entityRef is zero");
        if (e.eventType == 0 || e.eventType > MAX_EVENT_TYPE) revert InvalidInput("eventType out of range");
        if (e.schemaVersion == 0) revert InvalidInput("schemaVersion is zero");
        if (e.origin < ORIGIN_NATIVE || e.origin > ORIGIN_BASELINE) revert InvalidInput("origin out of range");
        if (e.operationTime == 0) revert InvalidInput("operationTime is zero");
        // forge-lint: disable-next-line(unsafe-typecast,block-timestamp)
        if (e.operationTime > uint64(block.timestamp) + MAX_FUTURE_SKEW) revert InvalidInput("operationTime in future");
        if (_events[e.eventId].sequence != 0) revert DuplicateEvent(e.eventId);
        // forge-lint: disable-next-line(unsafe-typecast)
        uint64 expected = uint64(_eventIds.length) + 1;
        if (e.sequence != expected) revert OutOfOrder(expected, e.sequence);

        _events[e.eventId] = EventRecord({
            payloadHash: e.payloadHash,
            entityRef: e.entityRef,
            sequence: e.sequence,
            operationTime: e.operationTime,
            // forge-lint: disable-next-line(unsafe-typecast)
            anchoredAt: uint64(block.timestamp),
            // forge-lint: disable-next-line(unsafe-typecast)
            blockNumber: uint64(block.number),
            eventType: e.eventType,
            schemaVersion: e.schemaVersion,
            origin: e.origin,
            writer: msg.sender
        });
        _eventIds.push(e.eventId);
        emit LifecycleEventAnchored(
            e.eventId, e.sequence, e.eventType, e.payloadHash, e.entityRef, e.operationTime, e.origin,
            e.schemaVersion, msg.sender
        );
    }

    // ------------------------------------------------------------------ reads

    function eventCount() external view returns (uint64) {
        // forge-lint: disable-next-line(unsafe-typecast)
        return uint64(_eventIds.length);
    }

    function exists(bytes32 eventId) external view returns (bool) {
        return _events[eventId].sequence != 0;
    }

    function getEvent(bytes32 eventId) external view returns (EventRecord memory) {
        EventRecord memory r = _events[eventId];
        if (r.sequence == 0) revert InvalidInput("unknown event");
        return r;
    }

    function eventIdAt(uint64 sequence) external view returns (bytes32) {
        if (sequence == 0 || sequence > _eventIds.length) revert InvalidInput("sequence out of range");
        return _eventIds[sequence - 1];
    }

    /// Convenience check used by the verifier: true only when the event exists AND the hash matches.
    function matches(bytes32 eventId, bytes32 payloadHash) external view returns (bool) {
        EventRecord storage r = _events[eventId];
        return r.sequence != 0 && r.payloadHash == payloadHash;
    }
}
