# Transaction and Capability Contract

## Effects

- `move`: same registered root only; no overwrite; directory rename semantics; catalog path updated.
- `copy`: same registered root only; no overwrite; APFS zero-byte `clonefile` Copy-on-Write when supported on macOS (fallback to `shutil.copy2`); SHA-256 verified; new file identity cataloged; source retained.
- `quarantine`: engine-controlled private state directory; no caller-selected absolute path; SHA-256 recorded; source catalog record marked quarantined.
- `trash`: native macOS Trash recycling (`~/.Trash`); file moved safely to user Trash; catalog marked `trashed` and purged from FTS; requires explicit single-use `--effect trash` capability.

There is no raw unrecoverable deletion (`rm -rf`). Deletions are strictly mediated via reversible `trash` or `quarantine`. Undoing a trash action restores the file from the Trash back to its original location, verifies content SHA-256 fidelity, marks it `active`, and restores it to the FTS index. Undoing a copy removes only the unchanged destination created by that recorded transaction.

## Authority sequence

1. Compile and inspect the proposal.
2. Run preflight against current paths, metadata, content hashes when known, collisions, and catalog occupancy.
3. After explicit human approval, create a capability with the exact plan hash and reviewed effects.
4. Apply using the returned `approval_id` and matching actor.

The capability also binds the root, item ceiling, byte ceiling, and expiration. It is consumed once. A plan hash alone is not execution authority.

## Journaling and locks

Execution acquires one lock for the affected root. It creates the transaction and all pending operation rows before mutation. Each completed operation records destination identity and SHA-256. Completed or wholly failed transactions release the lock; partial transactions retain it for inspection.

Use `transaction-recovery TRANSACTION_ID` to compare journal state with source and destination existence. Use `transaction-undo TRANSACTION_ID --approve TRANSACTION_ID` only after reviewing that report. Undo refuses changed destinations.
