# Admin prerequisites for erp.sibbc.org (need DNS / sudo / MariaDB root)

The new site lives in the **existing** `~/helpdesk-bench` (same processes, ports
8001/9001, redis 13001/11001). Nothing here edits `frappe-bench`, `online.sibbc.org`,
`onlinesupport.sibbc.org`, or any existing nginx file. Read each file before running it.
Copies of these files are placed on the server in `~/helpdesk-admin/erp/`.

**Shortcut:** `bash ~/helpdesk-admin/erp/setup-erp-site.sh` performs steps 2–6 in one go (re-runnable);
it asks only for your sudo password and the new site's Administrator password.

| # | Task | File / command | Who |
|---|------|----------------|-----|
| 1 | DNS A record `erp.sibbc.org` -> `14.98.31.75` (same IP as `onlinesupport.sibbc.org`) | DNS panel | DNS admin |
| 2 | Temporary MariaDB installer account limited to the database `erpservicedesk` | `01-erp-installer-user.sql` (instructions inside) | sudo |
| 3 | Create the site as `theiox` (both passwords typed by a person, never pasted into chat) | see **Create the site** below | site owner |
| 4 | Drop the temporary installer account | `sudo mariadb -e "DROP USER 'erp_installer'@'localhost'"` | sudo |
| 5 | nginx vhost (HTTP + ACME), certificate, then HTTPS vhost | `02-nginx-erp.sibbc.org.conf`, `certbot`, `02b-nginx-erp.sibbc.org-tls.conf` | sudo |
| 6 | (Optional) let `theiox` restart only the helpdesk bench unit after deploys | `03-sudoers-helpdesk-restart` | sudo |
| 7 | (Later) support mailbox IMAP/SMTP for email-to-ticket, entered in the site's Email Account form | Helpdesk admin UI | mail admin |

## Create the site (step 3)

```bash
cd ~/helpdesk-bench
bench new-site erp.sibbc.org \
  --db-name erpservicedesk \
  --mariadb-root-username erp_installer \
  --install-app telephony --install-app helpdesk
# prompts: 1) the temporary installer password from step 2  2) the new site's Administrator password
bench --site erp.sibbc.org install-app sibbc_servicedesk
bench --site erp.sibbc.org set-config developer_mode 1     # during build-out only
chmod 600 sites/erp.sibbc.org/site_config.json
```

Never run `bench migrate`/`bench build` without `--site erp.sibbc.org` / `--app sibbc_servicedesk`
for this project.

## Restart note

Python/hook changes for background workers and the scheduler need
`sudo systemctl restart helpdesk-bench`. This briefly restarts `onlinesupport.sibbc.org`
too (shared bench) — do it off-hours.

**Adding a new app to this bench restarts everything.** On 2026-11-30 22:15 IST, `bench get-app
sibbc_servicedesk` added the app to `sites/apps.txt` while `bench start` was running. The
already-running scheduler then failed to import the new (editable-installed) module, exited, and
honcho stopped every process. systemd restarted the unit 12 s later. onlinesupport.sibbc.org
was unavailable for about 12 s. Plan any future `get-app` / `remove-app` off-hours.
Normal code updates (`git pull` in an installed app) do not trigger this.
