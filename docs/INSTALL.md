# Installation and deployment

## 1. Server layout

| Item | Value |
|---|---|
| Server | Ubuntu 26.04, SSH `theiox@14.98.31.75` port 2222 (key auth) |
| Bench | `~/helpdesk-bench` — Frappe v15.127.1, Helpdesk 1.32.0, telephony, `sibbc_helpdesk`, `sibbc_servicedesk` |
| Sites on this bench | `erp.sibbc.org` (this system, DB `erpservicedesk`), `onlinesupport.sibbc.org` (student helpdesk, **not** part of this project) |
| Process manager | systemd unit `helpdesk-bench.service` (`bench start`: web 8001, socketio 9001, redis 13001/11001, worker, scheduler) |
| Web server | nginx `/etc/nginx/conf.d/erp-sibbc.conf` (proxies to the bench), Let's Encrypt certificate (auto-renew) |
| Other bench (untouched) | `~/frappe-bench` — ERP `online.sibbc.org` |

The bench is **shared** with onlinesupport.sibbc.org. Never run `bench migrate`, `bench build`
or `bench update` without `--site erp.sibbc.org` / `--app sibbc_servicedesk`.

## 2. First installation (already done on 2026-11-30)

Run as `theiox` (needs sudo for DB user, nginx, certificate):

```bash
bash ~/helpdesk-admin/erp/setup-erp-site.sh
```

The script (in the repo under `deploy/admin/`) is re-runnable and:
1. creates a temporary MariaDB account limited to the `erpservicedesk` database (random password, dropped afterwards);
2. `bench new-site erp.sibbc.org --install-app telephony --install-app helpdesk` (asks for the new Administrator password);
3. `bench --site erp.sibbc.org install-app sibbc_servicedesk` (seeds departments, teams, calendar, SLA and escalation rules, categories, settings);
4. installs the nginx vhost, obtains the certificate, switches to HTTPS;
5. optionally installs `/etc/sudoers.d/theiox-helpdesk-restart` (lets `theiox` run only `sudo systemctl restart helpdesk-bench`).

The app itself was installed into the bench with `bench get-app` from a local clone. **Adding or
removing any app on this bench restarts every bench process** (onlinesupport included, ~12 s):
do that off-hours.

## 3. Source code and deploying updates

| | Location |
|---|---|
| Development repository | `C:\SIBBC-Helpdesk\sibbc_servicedesk` (git, branch `main`) |
| Server bare repository | `~/git/sibbc_servicedesk.git` (remote `server`) |
| Installed copy | `~/helpdesk-bench/apps/sibbc_servicedesk` (remote `upstream` → bare repo) |

Deploy a change:

```bash
# on the development machine
git push server main
# on the server
cd ~/helpdesk-bench/apps/sibbc_servicedesk && git pull upstream main
cd ~/helpdesk-bench && bench --site erp.sibbc.org migrate
```

Notes:
- `git pull` makes the bench's development web server (`bench serve`) reload for 2–3 s; this
  briefly affects onlinesupport.sibbc.org as well. Batch deployments.
- Python changes used by background jobs are picked up by new jobs automatically. After changing
  `hooks.py` scheduler entries, `migrate` re-registers the jobs.
- Only if workers misbehave: `sudo systemctl restart helpdesk-bench` (restarts onlinesupport too).
- DocTypes are generated: edit `tools/gen_doctypes.py`, bump `MODIFIED`, regenerate (see
  `tools/README.md`). Reports, number cards, charts and workspaces: `tools/gen_reports.py`.

## 4. Rollback

```bash
cd ~/helpdesk-bench/apps/sibbc_servicedesk
git log --oneline | head          # find the last good commit
git checkout <commit> -- .        # or: git reset --hard <commit> (discards local edits)
cd ~/helpdesk-bench && bench --site erp.sibbc.org migrate
```

If a migration changed data, restore the pre-deployment backup (OPERATIONS.md §2).
Take a backup before every deployment: `bench --site erp.sibbc.org backup --with-files`.

## 5. Site configuration

`sites/erp.sibbc.org/site_config.json` (mode 600). Relevant keys: `db_name`, `host_name`
(`https://erp.sibbc.org`), `developer_mode` (0 in production — standard records sync from the
app's files), `allow_tests` (needed only to run the test suites; see TEST_REPORT.md §1).
