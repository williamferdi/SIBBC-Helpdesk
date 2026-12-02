# Test report

**Run:** 2026-12-01 00:02 IST on erp.sibbc.org (Frappe v15.127.1, Helpdesk 1.32.0), commit on `main`.
**Result: 86 tests, 86 passed.**

| Suite (`sibbc_servicedesk/tests/`) | Tests | Result | Covers |
|---|---:|---|---|
| test_working_hours | 30 | OK | calendar engine, deadlines, DST, intervals (pure Python) |
| test_ticket_integration | 10 | OK | routing, SLA deadlines, Helpdesk SLA sync, closure guard, reopen |
| test_workflow_stages | 9 | OK | stages, transfers, handovers, returns, activities, confirmation |
| test_approvals_clarifications | 12 | OK | approvals, clarifications, pause rules, escalations |
| test_reports | 10 | OK | all 42 reports and 29 cards run; figures; scope; amount hiding |
| test_permissions | 6 | OK | document-level and field-level permissions, unauthorised actions |
| test_acceptance | 9 | OK | spec §20 final acceptance scenario end-to-end |

Run them:

```bash
cd ~/helpdesk-bench
for m in test_working_hours test_ticket_integration test_workflow_stages test_approvals_clarifications \
         test_reports test_permissions test_acceptance test_inbound_mail; do
  bench --site erp.sibbc.org run-tests --skip-test-records --module sibbc_servicedesk.tests.$m
done
```

**Always pass `--skip-test-records`.** Without it Frappe's runner inserts its sample records,
including a fake e-mail account saved as *default outgoing*. That clears the flag on the real
HelpDesk account, and every e-mail on the live site fails for as long as the run lasts (seen on
2026-12-02). The suites create their own data and do not need the sample records. As a safety
net the purge restores the default outgoing account afterwards.

Every suite inherits `ServiceDeskTestCase`: e-mail muted, commits blocked, rollback and purge of
test markers afterwards (also when setup fails). Frappe suppresses Version rows in tests; the
acceptance suite re-enables them to verify the audit trail as in production.

## 1. Spec §19 mandatory acceptance tests → evidence

Working hours follow the configured calendar (decision 2026-11-30); where the specification's
figure differs, the calendar-correct figure is asserted and the spec figure noted.

### Working-hours tests
| Requirement | Test | Asserted |
|---|---|---|
| Mon 10:00 → Mon 15:00 = 5 h | test_working_hours.test_same_day | 5 h |
| Mon 16:00 → Tue 11:00 (spec 4 h) | test_overnight | 3 h |
| Fri 16:00 → Mon 11:00 (spec 4 h) | test_over_weekend | 3 h |
| Before 9 AM starts at 9 AM | test_before_nine_starts_at_nine | ✓ |
| After 5 PM resumes next working day | test_after_five_resumes_next_day | ✓ |
| Holidays and weekends excluded | test_holiday_excluded, test_weekend_only_is_zero | ✓ |
| Configured breaks excluded | test_break_excluded | ✓ |
| (timezone / DST handling, §3) | TestTimeZones (3 tests) | ✓ |

### Approval tests
| Requirement | Test | Asserted |
|---|---|---|
| Mon 10:00 → Tue 15:00 (spec 12 h) | test_approval_timing_delay_and_not_charged_to_department | 13 h pending |
| SLA breach calculated correctly | same | 9 h delay vs 4 h SLA, Breached |
| Returned / resubmitted keep history | test_return_and_resubmit_keep_history | original unchanged, linked resubmission |
| Not charged to the processing department | same | stage execution 2 h (15 h − 13 h wait), delay owned by Approver |

### Department transfer tests
| Requirement | Test |
|---|---|
| Media → Printing → Requester under one ticket ID | test_media_to_printing_to_requester; test_acceptance.test_one_ticket_id_throughout |
| Each department its own stage record | same (2 stages, Initial + Transfer handovers) |
| Transfer acceptance time correct | same (120 min overnight); acceptance 390 min in §20 scenario |
| Queue and execution separately | same (queue 120 / execution 120 / paused 60) |
| Handover and requester confirmation times | same (handover 120, confirmation 180 / 210) |
| Unaccepted transfers trigger escalation | test_unaccepted_transfer_escalates_and_records_delay; test_acceptance.test_delays_and_escalation |
| Repeated transfers / rework visible in reports | test_reject_transfer_returns_work; Repeated Transfer and Rework Report (test_every_report_runs) |

### Requester clarification tests
| Requirement | Test | Asserted |
|---|---|---|
| Mon 14:00 → Tue 11:00 (spec 4 h) | test_clarification_working_hours | 5 h |
| Fri 16:00 → Mon 11:00 (spec 4 h) | same | 3 h |
| Pending age updates automatically | test_multiple_cycles_and_pending_age | 3 h after refresh |
| Multiple cycles separately recorded | same | 2 records, Pause/Resume ×2 |
| Agent notified on requester response | test_portal_reply_answers_clarification_and_notifies_agent | Notification Log |
| Requester waiting separately reported | test_pause_rule_follows_configuration; Dependency Delay Report | Delay Log "Requester" |
| SLA pause/resume follows configuration | test_pause_rule_follows_configuration | 3 h vs 6 h execution |

### General integrity and security tests
| Requirement | Test |
|---|---|
| Original ticket ID unchanged | test_acceptance.test_one_ticket_id_throughout |
| Reopened tickets retain history | test_resolution_metrics_close_and_reopen (Reopen Log + new rework stage) |
| Overlapping intervals not double-counted | test_overlaps_not_double_counted; test_reports.test_delays_counted_once (8 h sum, 6 h net) |
| Unauthorised departments cannot access records | test_permissions.test_other_department_cannot_read; test_reports.test_coordinator_sees_only_own_department |
| Only authorised approvers can approve | test_only_authorised_approvers; test_permissions.test_unauthorised_actions_rejected |
| Every change auditable | test_acceptance.test_audit_history (Version rows; status history) |
| Mandatory stages prevent unauthorised closure | test_open_stage_blocks_closure; test_pending_approval_blocks_closure; test_closure_guard_and_exception |

## 2. Spec §20 final acceptance demonstration

`tests/test_acceptance.py` runs `demo.build` (timeline in `demo.py`): portal request → Media
(2 activities, a clarification, a financial approval) → transfer to Printing accepted late
(escalation + automatic delay) → printing activity over estimate → final handover → requester
confirmation with rating. Asserted:

| Item | Value |
|---|---|
| Ticket ID | one ID on all 2 stages, 2 handovers, 3 activities, approval, clarification |
| Media stage | acceptance 30 min, queue 30, execution 270 (510 − 240 excluded waits), handover 390 |
| Printing stage | acceptance 390 (Breached, 150 min department delay), queue 30, execution 285 |
| Approval / clarification | 120 min each, both within SLA |
| Activities | 120, 120, 270 (over its 4 h estimate) |
| Ticket | confirmation 210 min; resolution 1260 net (1500 gross − 240), SLA Met; rating 5/5 |
| Delays | Requester 120 (external), Approver 120, Department Coordinator 150 (escalation, closed) |
| Escalation | "Transfer not accepted - coordinator" sent to the Printing coordinator |
| Reports | Multi-Department History "Media → Printing"; stage register; dependency delays |
| Audit | Version history for ticket, stages, approval, clarification; ticket status trail |

## 3. Load test

`bench --site erp.sibbc.org execute sibbc_servicedesk.tests.load.run --kwargs "{'n': 300}"`
(rolled back; 4 vCPU / 7.2 GB server shared with other sites):

| Measure | Result |
|---|---|
| Create a ticket (Helpdesk + routing + stage) | 484 ms average |
| Workflow actions on 300 tickets (accept/start/approval/clarification/transfer) | 115 s |
| Escalation run incl. refresh (375 stages, 150 pending items) | 10.7 s (every 15 min) |
| All 42 reports | 1.85 s total; slowest Open and Pending 0.69 s |
| All 29 dashboard cards | 0.07 s |

## 4. Defects found and fixed during testing

| Found by | Defect | Fix |
|---|---|---|
| install | calendar cache used `frappe.local.__dict__` | attribute access |
| install | HD Team requires members | teams seeded empty |
| Phase 2 tests | empty team's round-robin rule crashed ticket saves | rules without users kept disabled |
| Phase 2 tests | Float NOT NULL on reopen | reset to 0 |
| Phase 3 migrate | form script insert | `new_doc` + `set_name` |
| Phase 4 tests | resume stamped at "now" instead of answer time | resume at response / decision time |
| Phase 4 tests | **test data committed by e-mail queue; fake SMTP fixtures** | safe test base class, purge; data removed |
| Phase 6 acceptance | **portal tickets lost team routing** (Helpdesk permlevel reset) | keep computed routing; ignore requester-supplied routing/SLA fields |
| Phase 6 acceptance | requester confirmation needs feedback | 1–5 rating + comment captured |
| Phase 6 acceptance | resolution SLA ignored excluded waits | judged on net working time |

## 5. Not covered by automated tests

- Visual check of desk forms, Helpdesk agent UI dropdown and portal button in a browser
  (requires signed-in users).
- Real e-mail round trip (no mailbox configured yet).
- User acceptance testing with SIBBC staff (spec §18 phase 6).
