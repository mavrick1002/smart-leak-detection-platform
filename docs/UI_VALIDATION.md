# Operator UI: validation against the rulebook

`pytest tests/test_ui_rulebook.py` starts the real merged API (intelligence + platform) on a spare port
with its own database, replays the real scenarios through the API, renders every Streamlit page headlessly
and asserts what the operator sees (21 tests). `tests/test_ui_logic.py` unit-tests the display rules (5 tests).

| Rulebook | Requirement | Where in the UI | Check |
|---|---|---|---|
| §6, §14 | Ranked queue with visible factors | Cards in rank order; quiet DMAs in a table | `test_s6_ranked_queue_in_rank_order` |
| §6, §3 | Explicit factors; trade-offs easy to understand | Per-role factors + additive "Why this rank" ledger | `test_s6_two_plus_risk_patterns_and_explicit_ledger` |
| §7 | ≥ 3 roles identifiable; null factor = n/a | Role name + status on every card | `test_s7_four_roles_named_on_every_card`, `test_s10_role_down_surfaces_gap` |
| §7 | Confidence / review_required | Confidence metric, review banner | `test_s7_confidence_and_review_banner` |
| §7 | Fusion conflict visible | Red "Conflict" box next to the score | `test_s7_fusion_conflict_shown` |
| §8 | Evidence, impact, SLA, next step, caveat, freshness | Card body | `test_s8_evidence_impact_sla_next_step_caveat` |
| §8 | Alternatives, human decisions, Bangla alert | Expanders | `test_s8_alternatives_human_decisions_and_bangla_alert` |
| §1 | Crew limits | Capacity line; Cases crew load and capacity check | `test_s1_crew_limits_and_quiet_table`, `test_s4_…` |
| Contract rule 4 | Status banners on top of every page | `show_banners()` | `test_s14_status_banners_on_top` |
| §3 | Never high confidence on stale input | UI cap at 0.50 + forced review | `test_ui_logic.py::test_rulebook_s3_…` |
| §9 C | Per-DMA degraded mode, timestamps | Stale badge, rank frozen since, delay minutes | `test_s9_scenario_c_per_dma_degraded_mode` |
| §9 B | Report flood, verification first | Conflict, field verification, Bangla alert counts, rank ≥ 3 | `test_s9_scenario_b_report_flood_verification_first` |
| §9 E | Case closed in audit, rank refresh | Case → resolved, WO closed | `test_s9_scenario_e_case_sync_visible` |
| §10 | Role down / fusion down / DB down / API down | Banners, fallback marks, read-only | `test_s10_*` |
| §3, §4, §16 | Owner, sent to, status, transition, audit | Cases page; queue card shows the case | `test_s4_case_owner_sent_to_status_audit_and_crew_load` |
| §12, §8 | Generated rows labelled; billing explained; no ground truth | DMA Detail | `test_s12_dma_detail_…`, `test_s9b_dma_detail_…` |
| §6 | Map | Map page | `test_map_renders` |
| §9, §10, §12 | Replay, reset, invalid test, faults, rejected rows | System page | `test_s9_s10_system_page_controls_and_rejections` |
| §15 | Safe wording on every page and table | All pages after scenarios A + B | `test_s15_safe_wording_on_all_pages` |

## Overview page and design system (added 2026-12-04)

| Rule | Where | Check |
|---|---|---|
| Landing page: one primary action, live proof, FAQ, no invented facts | `ui/pages/0_Overview.py` (every number is live from the API or a measured project result) | `test_overview_landing_page_uses_live_data_and_one_primary_action` |
| Copy: no hyphens in sentences, no banned filler words | Overview copy | `test_overview_static_copy_has_no_hyphens_in_sentences`, wording test |
| Safe wording also on the Overview page | All pages | `test_s15_safe_wording_on_all_pages` (caught and removed an FAQ question that used a banned word) |
| Navigation entry renders | `ui/main.py` (`st.navigation`) | `test_navigation_entry_point_renders` |
| 390 px mobile: no horizontal overflow; tagline words light up one by one | Overview and Queue | Checked in headless Edge on the Docker UI (15 of 15 words lit; no overflow at 1440 px or 390 px) |
| Operator flows still work after the redesign | Browser, clicked | `scripts/e2e_browser_flows.py`: 17 of 17 |
