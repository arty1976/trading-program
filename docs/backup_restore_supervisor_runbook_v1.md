# Backup, Restore Evidence, and Service Supervisor Runbook v1

## Scope and fixed safety state

This runbook covers P4C backup evidence, isolated restore verification, restart
persistence, and service-manager policy. It does not authorize production trading.

- Keep `LIVE_AUTO_ENABLED=false`.
- Keep `KIS_REAL_ORDER_ENABLED=false`.
- Do not put a database password, Telegram token, or account value on a command line.
- Stop all order-capable workers before a real restore.
- A recorded restore atomically trips the durable `emergency_stop` latch.
- A restore marker accepts only an authoritative real-broker `CLEAN` reconciliation
  completed after the restore time. An older but still-fresh checkpoint is rejected.
- Fresh reconciliation does not reset the latch. An authenticated operator reset is
  still required after evidence review.

## Create backup and restore-dry-run evidence

Set `DATABASE_URL` through the protected process environment. Then choose new paths;
the command refuses to overwrite either artifact.

```powershell
.venv\Scripts\python.exe backend\manage_backup_restore.py `
  --create-verify `
  --backup-path D:\quant-backups\trading-20260622.dump `
  --evidence-path D:\quant-backups\trading-20260622.evidence.json `
  --json
```

For SQLite, the command uses the native online backup API, checks source and backup
integrity, restores into a random temporary SQLite file, and compares table schema,
Alembic revision, and row counts. For PostgreSQL, it uses a custom-format `pg_dump`,
restores into a random temporary database, compares the same evidence, and drops the
temporary database. PostgreSQL verification requires `CREATEDB` and `pg_dump` /
`pg_restore`; set `POSTGRES_BIN` when they are not on `PATH`.

The PASS evidence contains the backup SHA-256, byte size, schema digest, row counts,
Alembic revision, cleanup result, and explicit zero network/order API counts. Copy the
backup and JSON evidence to separate encrypted storage and verify retention there.

## Real restore procedure

Real restoration remains a separately approved maintenance action. The application
does not expose an overwrite-in-place restore command.

1. Enter a quiescent maintenance window and stop every service that writes this
   database, including trading-day, signal, approval, OMS, reconciler, and alert workers.
   External monitoring may remain only when it does not write the target database.
2. Confirm both production release flags are false and preserve the incident/change ID.
3. Re-hash the selected backup and compare it with its evidence JSON.
4. Restore to the approved target using native SQLite or PostgreSQL administration
   tooling. Do not start an order-capable process.
5. Run `alembic upgrade head` against the restored database so revision
   `009_database_restore_events` is present.
6. Record completion using the original PASS evidence:

```powershell
.venv\Scripts\python.exe backend\manage_backup_restore.py `
  --record-restore-completed `
  --evidence-path D:\quant-backups\trading-20260622.evidence.json `
  --operator OPERATOR_ID `
  --confirm-restored-database `
  --json
```

7. Confirm the interlock. It must report `fresh_reconciliation_required=true`, and
   `manage_safety_latches.py --status --json` must show `emergency_stop=TRIPPED`.

```powershell
.venv\Scripts\python.exe backend\manage_backup_restore.py --status --json
```

8. Run a newly started authoritative real-account reconciliation under the separate
   read-only approval procedure. A smoke response alone is not reconciliation evidence.
9. Re-run `--status`; the fresh-reconciliation field may become false only after a
   later zero-mismatch `CLEAN` checkpoint.
10. Review alerts, reconciliation, backup evidence, and the change record. Only then
    may an authenticated operator reset `emergency_stop`. Resetting it earlier does not
    bypass the independent restore marker check.

Any missing table, invalid marker, DB error, stale checkpoint, mismatch, failed alert,
or unknown state is a stop condition.

## Offline restart drill

Run before deploying supervisor changes and retain the optional evidence file:

```powershell
.venv\Scripts\python.exe backend\run_service_supervisor_drill.py `
  --evidence-path reports\p4c-supervisor-drill.json `
  --json
```

The drill uses only a disposable SQLite database. It verifies that `emergency_stop`
and the restore marker survive an engine/process restart, validates locked production
flags, and checks the alert worker policy. It performs no Telegram, KIS, order API, or
service-manager action.

## systemd policy

Reference units live under `deploy/systemd/`.

```bash
sudo install -m 0644 deploy/systemd/quant-alert-worker.service /etc/systemd/system/
sudo install -m 0644 deploy/systemd/quant-alert-worker.timer /etc/systemd/system/
sudo install -m 0644 deploy/systemd/quant-trading-day.service /etc/systemd/system/
sudo install -m 0644 deploy/systemd/quant-trading-day.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now quant-alert-worker.timer
sudo systemctl enable --now quant-trading-day.timer
```

The alert worker is `Type=oneshot`, runs every 60 seconds, and cannot overlap with an
already-active instance. The trading-day unit restarts only on failure. A restart never
authorizes an order: database revision, durable latches, restore reconciliation, alert
delivery readiness, approvals, and the final live gate are checked again.

Do not enable the alert timer until the separately approved real Telegram smoke and
token-in-URL logging review are complete.

## Windows Task Scheduler policy

Copy `deploy/windows/quant-alert-worker-task.xml.example`, replace the service account,
Python path, and working directory, then register it from an elevated maintenance shell:

```powershell
schtasks.exe /Create /TN "QuantInvesting\AlertWorker" /XML .\quant-alert-worker-task.xml /F
schtasks.exe /Query /TN "QuantInvesting\AlertWorker" /V /FO LIST
```

The task repeats every minute, has a 50-second execution limit, and uses `IgnoreNew` to
forbid overlap. Store environment variables in the service account's protected runtime
configuration; never embed secrets in the XML. Use the same stop, restore, marker,
reconciliation, and authenticated-reset sequence above after any service restart.
