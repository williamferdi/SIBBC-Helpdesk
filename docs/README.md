# SIBBC Service Desk — documentation

Centralized multi-department Helpdesk, workflow, SLA and performance monitoring system for
**erp.sibbc.org** (Frappe v15 + Frappe Helpdesk 1.32 + the `sibbc_servicedesk` app).

| Document | For | Contents |
|---|---|---|
| [INSTALL.md](INSTALL.md) | Server administrator | Server layout, installation, deployment of updates, rollback |
| [ADMIN_GUIDE.md](ADMIN_GUIDE.md) | Helpdesk administrator | Departments, people, calendar, SLAs, escalations, permissions, e-mail |
| [USER_GUIDE.md](USER_GUIDE.md) | Requesters, agents, coordinators, approvers, management | Day-to-day use per role |
| [TECHNICAL.md](TECHNICAL.md) | Developers | Architecture, data model, timing definitions, engine, hooks, reports |
| [TEST_REPORT.md](TEST_REPORT.md) | Project owner / QA | 86 tests (all passing), spec §19 / §20 traceability, load test, defects fixed |
| [OPERATIONS.md](OPERATIONS.md) | Server administrator | Backup, recovery, monitoring, maintenance, troubleshooting |
| [SIBBC_Service_Desk_Administrator_Setup_Guide.pdf](SIBBC_Service_Desk_Administrator_Setup_Guide.pdf) | Helpdesk administrator | Step-by-step setup to go-live (PDF, 21 pages; source in admin_setup_guide/) |

Specification: *Master Development Specification — Centralized Multi-Department Helpdesk,
Workflow, SLA and Performance Monitoring System*.

**Decision recorded 2026-11-30:** working time follows the configured calendar
(Mon–Fri 09:00–17:00, Asia/Kolkata). Several worked examples in the specification do not
match that calendar (e.g. Mon 16:00 → Tue 11:00 is 3 h, not 4 h); the system uses the
calendar-correct values. See TECHNICAL.md §4.
