// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @title CrowdTrustAudit
/// @notice CrowdTrust's audit trail on Sepolia (system design 4.1.8, table 4.7): one event per closed
///         history entry, and one per day for the Merkle root of that day's entries alone. The
///         contract keeps no storage (decision 0002, D6): events are the cheapest record, and a check
///         only needs to read them, by postKey or by day. Only the recorder, the hosted service's
///         signing address, may write; otherwise anyone could add records no reader could tell apart.
contract CrowdTrustAudit {
    struct Record {
        bytes32 postKey; // the post's pseudonym: 32 random bytes, linked to the post only in the database
        uint8 trustIndex; // the Trust Index after the change, 0-100
        uint8 machineScore; // the machine score M at that time, 0-100
        uint32 realVotes; // the vote totals at that time; never the voters
        uint32 fakeVotes;
        uint8 cause; // 1 first_check, 2 votes, 3 fact_check, 4 correction
        uint64 at; // Unix seconds, UTC
        bytes32 entryHash; // SHA-256 of the entry's canonical form (RFC 8785)
    }

    event ScoreRecorded(
        bytes32 indexed postKey,
        uint8 trustIndex,
        uint8 machineScore,
        uint32 realVotes,
        uint32 fakeVotes,
        uint8 cause,
        uint64 at,
        bytes32 entryHash
    );

    /// @param day YYYYMMDD in Asia/Kuala_Lumpur, the day whose entries the tree holds
    /// @param entryCount how many entries that day has; 0 for a day without any
    /// @param merkleRoot the RFC 6962 root of that day's tree; SHA-256 of nothing for an empty day
    event DayRecorded(uint32 indexed day, uint32 entryCount, bytes32 merkleRoot);

    address public immutable recorder;

    constructor(address recorder_) {
        require(recorder_ != address(0), "recorder is zero");
        recorder = recorder_;
    }

    modifier onlyRecorder() {
        require(msg.sender == recorder, "not the recorder");
        _;
    }

    /// @notice One ScoreRecorded per record. The batch size is the caller's; CrowdTrust sends 100 at most.
    function recordBatch(Record[] calldata records) external onlyRecorder {
        for (uint256 i = 0; i < records.length; i++) {
            Record calldata r = records[i];
            emit ScoreRecorded(
                r.postKey, r.trustIndex, r.machineScore, r.realVotes, r.fakeVotes, r.cause, r.at, r.entryHash
            );
        }
    }

    /// @notice One day's Merkle root, over that day's entries alone (FR-HS-7).
    function recordDay(uint32 day, uint32 entryCount, bytes32 merkleRoot) external onlyRecorder {
        emit DayRecorded(day, entryCount, merkleRoot);
    }
}
