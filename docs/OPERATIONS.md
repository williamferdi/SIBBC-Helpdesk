# Operations: backup, recovery, maintenance

## 1. Backups

Existing cron (user `theiox`) on the shared bench:

| Schedule | Command | Covers erp.sibbc.org? |
|---|---|---|
| every 6 h | `bench --site all backup` | yes — database only |
| 02:30 daily | `bench --site onlinesupport.sibbc.org backup --with-files` + 14-day retention | no |

**Recommended addition** (database + attachments for erp, 14-day retention), via `crontab -e`:

```
45 2 * * * cd /home/theiox/helpdesk-bench && /home/theiox/.local/bin/bench --site erp.sibbc.org backup --with-files >> /home/theiox/helpdesk-bench/logs/backup.log 2>&1 && find /home/theiox/helpdesk-bench/sites/erp.sibbc.org/private/backups -type f -mtime +14 -delete # erp nightly full backup
```

Backups are written to `~/helpdesk-bench/sites/erp.sibbc.org/private/backups/`. Copy them off
the server regularly (a disk failure loses both the site and its backups).

Before every deployment: `bench --site erp.sibbc.org backup --with-files`.

## 2. Recovery

```bash
cd ~/helpdesk-bench
ls sites/erp.sibbc.org/private/backups/          # pick the set (database .sql.gz, files .tar)
bench --site erp.sibbc.org restore sites/erp.sibbc.org/private/backups/<db>.sql.gz \
  --with-public-files sites/erp.sibbc.org/private/backups/<public>.tar \
  --with-private-files sites/erp.sibbc.org/private/backups/<private>.tar
bench --site erp.sibbc.org migrate
```

`restore` needs MariaDB root credentials (unix-socket root on this server: use a temporary
account as in `deploy/admin/01-erp-installer-user.sql`). Test a restore on a scratch site at
least once.

## 3. Monitoring

| What | Where |
|---|---|
| Scheduler on for the site | `bench --site erp.sibbc.org doctor`; System Settings → Enable Scheduler |
| Escalation job | *Scheduled Job Log* for `sibbc_servicedesk.services.escalation.run` (every 15 min) |
| Errors | *Error Log* (titles start "Service Desk: …" for our code) |
| Notifications / e-mail | *Email Queue* (failed sends), *Notification Log* |
| Bench processes | `systemctl status helpdesk-bench`; `~/helpdesk-bench/logs/bench-start.log` |
| Certificate | auto-renewed by certbot; `sudo certbot certificates` |

Known pre-existing noise (not this app): `helpdesk.search.build_index` errors (Redis lacks the
RediSearch module) on both helpdesk sites.

## 4. Maintenance

- **Calendar**: add next year's holidays to *SIBBC Standard* before year end.
- **Escalation log / timer events** grow with use; archive or delete Escalation Logs older than a
  retention period you choose (they are notifications history; timer events are audit — keep).
- **Helpdesk upgrades** affect onlinesupport.sibbc.org too (shared bench): test first, upgrade
  off-hours, then `bench --site erp.sibbc.org migrate` and run the test suites.
- **Running tests** on the live site: suites roll back and purge their data (users `sd.test.*`,
  tickets "SD …"). After any interrupted run:
  `bench --site erp.sibbc.org execute sibbc_servicedesk.tests.utils.purge_and_commit`.
  A separate test site is recommended (needs one DB-admin step).

## 5. Troubleshooting

| Symptom | Check |
|---|---|
| Portal ticket not reaching a team | category set? department has an HD Team? team has members? |
| Tickets not auto-assigned | team members exist (empty teams keep their rule disabled) |
| Figures look stale | scheduler enabled? last escalation run? "Recalculate Times" on a stage |
| Clarification not marked answered | reply came from the requester's e-mail / portal account (`requested_from`) |
| Cannot resolve ticket | open stages / approvals / clarifications / activities → finish them or approve a Closure Exception |
| Requester cannot reply in portal | user has the HD Customer role (saved Employee Profile grants it) |
