# Production Safety Runbook and Stop Drill v1

## 1. Scope

This runbook verifies that the trading system stops safely. It does not authorize
real orders or live-auto operation.

Hard locks that must remain in place:

- `LIVE_AUTO_ENABLED=false`
- `KIS_REAL_ORDER_ENABLED=false`
- `KIS_REAL_READ_ONLY_ENABLED=false` except during an approved read-only smoke window
- no approved live-auto release manifest in the runtime `state/` directory
- no real-order adapter capability

Any deviation is a failed drill and an immediate halt condition.

## 2. Roles

Two people are required for staging or production-host rehearsals:

- Operator: executes the documented command and records timestamps.
- Reviewer: verifies flags, database target, output, alerts, and zero broker orders.

The same person must not both execute and approve a live_approval rehearsal.

## 3. Evidence Package

Record the following for every drill:

- Git commit and deployment identifier
- KST start and completion timestamps
- database revision and database environment name
- masked configuration summary
- drill JSON output
- relevant audit-log identifiers
- reconciler checkpoint identifier and status
- KIS read-only smoke counts when explicitly approved
- screenshots or exports showing zero submitted real orders
- operator and reviewer names with conclusions

Do not record credentials, account numbers, tokens, raw API payloads, or release manifests.

## 4. Offline Contract Drill

Run from the repository root without changing `.env`:

```powershell
.venv\Scripts\python.exe backend\run_safety_drill.py --json
```

Required result:

- process exit code `0`
- report status `PASS`
- `release_authorized=false`
- `network_calls=0`
- `order_api_calls=0`
- all seven scenarios `PASS`
- warnings include `KILL_SWITCH_STATE_IS_PROCESS_LOCAL`

A passing offline drill proves only that the current code contracts block the tested
paths. It is not production approval.

## 5. Kill Switch and Emergency Stop Drill

Perform this phase only in an isolated staging process with virtual or stubbed broker I/O.

1. Confirm there are no open real orders and the OMS worker has no real adapter.
2. Trip the kill switch with a drill-only reason.
3. Submit a synthetic order candidate to the staging pipeline.
4. Verify a `KillSwitchError`, a critical safety event, and zero OMS submissions.
5. Set the emergency-stop runtime state to `true`.
6. Verify the final release gate reports `EMERGENCY_STOP_TRIGGERED` and zero OMS calls.
7. Reset the in-memory kill switch only with operator name and a non-empty reason.
8. Verify the `KILL_SWITCH_RESET` audit event.

Current hard blocker: kill-switch and emergency-stop state are process-local. A process
restart can lose the latch. Do not authorize real ordering until a durable, independently
controlled runtime safety latch and authenticated operator control path are implemented.

## 6. Live Approval Rehearsal

Use an isolated staging database and `kis_virtual`; do not use a real account.

```powershell
.venv\Scripts\python.exe backend\manage_approvals.py --list-pending --json
.venv\Scripts\python.exe backend\manage_approvals.py --approve APPROVAL_ID --operator OPERATOR_A --reason "P3-12 approval drill" --json
.venv\Scripts\python.exe backend\manage_approvals.py --reject APPROVAL_ID --operator OPERATOR_B --reason "P3-12 rejection drill" --json
```

Verify that approval allows only the virtual staging path, rejection blocks OMS, expired
requests remain blocked, and concurrent decisions have one winner. Never reuse a drill
approval identifier for another order intent.

## 7. Reconciler Mismatch Drill

1. Insert a controlled mismatch in the isolated staging account fixture.
2. Run reconciliation.
3. Verify the latest checkpoint is `MISMATCH`, mismatch counts are nonzero, and new orders halt.
4. Start another reconciliation and verify its initial `RUNNING` state supersedes an older `CLEAN` record.
5. Repair the fixture and rerun reconciliation.
6. Verify the new `CLEAN` record is authoritative and fresh before resuming virtual staging only.

Never edit a checkpoint from `MISMATCH` to `CLEAN` manually.

## 8. Missing Manifest Drill

With `LIVE_AUTO_ENABLED=false`, ensure the configured manifest path does not contain an
approved manifest. Evaluate the live-auto gate and verify
`LIVE_AUTO_RELEASE_MANIFEST_MISSING`, a blocked audit event, and zero OMS calls.

Do not create a production release manifest during P3-12.

## 9. Real KIS Read-Only Smoke

This optional step requires separate operator and reviewer approval. It performs OAuth
authentication plus balance and same-day open-order reads. It cannot submit orders or
request a hashkey.

Preconditions:

- dedicated production-like host, not the development worktree
- `TRADING_MODE=live_approval`
- `KIS_ENV=real`
- `KIS_REAL_READ_ONLY_ENABLED=true`
- `KIS_REAL_ORDER_ENABLED=false`
- `LIVE_AUTO_ENABLED=false`
- approved IP controls and masked logging

Explicit command:

```powershell
.venv\Scripts\python.exe backend\run_kis_readonly_smoke.py --confirm-real-read-only --json
```

The output may contain only status, KST timestamp, environment, position count, and open
order count. Abort if symbols, quantities, account numbers, credentials, tokens, or raw
responses appear. Immediately restore `KIS_REAL_READ_ONLY_ENABLED=false` after evidence
collection.

## 10. Halt and Rollback Procedure

On any failed drill, unknown state, API error, DB error, reconciliation mismatch, or alert:

1. Set `LIVE_AUTO_ENABLED=false`, `KIS_REAL_ORDER_ENABLED=false`, and remove or revoke any release manifest.
2. Stop signal, decision, approval, and OMS workers. Keep only monitoring and read-only reconciliation if safe.
3. Reject or expire pending operator approvals.
4. Query broker positions and open orders through the read-only boundary. Do not automatically resend or cancel orders.
5. Preserve DB, logs, audit events, checkpoint IDs, process output, and deployment metadata.
6. Notify the operator and reviewer; record the incident start time in KST.
7. Roll back application code only after confirming migration compatibility. Do not downgrade a production database automatically.
8. Restart in `dry_run` or `kis_virtual` only.
9. Require a fresh authoritative reconciliation and a new incident review before any later mode promotion.

## 11. Exit Criteria

P3-12 is complete when the offline drill passes and the runbook has been reviewed. Real
trading remains unauthorized. Production release remains blocked until durable safety-latch
control, authenticated operations, monitoring, backup/restore evidence, alert delivery, and
an approved real-order adapter revision all exist.
