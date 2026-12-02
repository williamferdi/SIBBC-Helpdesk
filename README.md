# sibbc_servicedesk

Custom Frappe app for **erp.sibbc.org**: a centralized multi-department Helpdesk
(IT, Civil, Maintenance, Printing, Media, Payments) built on standard Frappe Helpdesk.

- Lives in the existing `~/helpdesk-bench` (Frappe v15, Helpdesk 1.32) on the server,
  installed **only** on `erp.sibbc.org`. Helpdesk core is not modified; other sites are not touched.
- `sibbc_servicedesk/engine/` — pure-Python working-hours engine (`working_hours.py`) and
  interval algebra (`intervals.py`, no double counting); `calendar_loader.py` adapts it to Frappe.
- `sibbc_servicedesk/service_desk/doctype/` — DocTypes, generated from `tools/gen_doctypes.py`.
- `sibbc_servicedesk/setup/install.py` — idempotent, create-only seeding (roles, calendar,
  departments + HD Teams, SLA rules, categories, settings).
- `deploy/admin/` — steps that need DNS/sudo/MariaDB root (site creation, nginx, TLS).
- `docs/` — installation, administrator and user guides, technical documentation, test report, operations.

## Tests

Engine tests need only Python 3.10+:

```bash
python -m unittest sibbc_servicedesk.tests.test_working_hours
```

Full suite on the site: `bench --site erp.sibbc.org run-tests --app sibbc_servicedesk --skip-test-records`
(always skip Frappe's sample records: they include a fake default e-mail account that stops the
site's real e-mail while the tests run; see docs/TEST_REPORT.md).

## Spec note

Several working-hour examples in the specification (§3, §6.2, §7.3, §19) do not match its
own 09:00–17:00 calendar (e.g. Mon 16:00 → Tue 11:00 is 3 h, not 4 h; Mon 10:00 → Tue 15:00
is 13 h, not 12 h). The engine follows the calendar; the tests document each discrepancy.

**Decision (2026-11-30, project owner):** follow the configured calendar. The spec's example
figures are treated as arithmetic errors; acceptance tests use the calendar-correct values
(3 h, 3 h, 13 h, 5 h; approval delay 9 h for a 4 h SLA).

## Deploy (from the development machine)

```bash
git push server main     # bare repo ~/git/sibbc_servicedesk.git on the server
ssh sibbcs 'cd ~/helpdesk-bench/apps/sibbc_servicedesk && git pull && cd ~/helpdesk-bench && bench --site erp.sibbc.org migrate'
```
