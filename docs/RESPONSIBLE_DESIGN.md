# Responsible design: human review boundaries

The platform is decision support for a control room. It ranks what to **investigate**; people decide
what to **do**.

## What the system never does

| Never | How it is enforced |
|---|---|
| Dispatch a crew by itself | `auto_dispatch` is always `false`; a crew is assigned only through a human case action. `dispatchable_crew` is a suggestion |
| Assign on weak evidence without a person checking | The case API refuses `assign` when confidence < 0.60 unless the request carries a human review confirmation; the UI asks for it explicitly |
| Show high confidence on stale or missing data | Fusion caps confidence (stale ≤ 0.45, offline ≤ 0.30, generated baseline ≤ medium); the UI independently caps any stale item at 0.50 and forces review |
| Treat a viral post as the truth | Reports are de-duplicated into incidents; social posts are discounted; reports without SCADA support give `field_verify` (verification first) with low confidence |
| Change billing or service, or operate valves | No such endpoint or integration exists |
| Accuse anyone | No theft or illegal-use verdicts. `illegal_connection_review` is shown only as "review category, not a finding". An automated test fails if any page shows "theft", "illegal", "fraud" or "confirmed leak" |
| Invent numbers in text | The Bangla alert is a fixed template over the item's own fields and lists the fields it cites; no LLM is used |
| Use validation labels in production | `ground_truth_tag` is stored but never read by roles or fusion and never shown in the UI; the decision tree is trained on a separate synthetic dataset |

## What humans still decide (shown on every queue item)

- Whether to send a crew, and which one (the coordinator).
- Whether to excavate (only after an acoustic survey).
- Whether a signal is a false positive (the NRW analyst, with a written note that goes into the audit).
- When a case is closed: a closed work order only moves the case to `resolved`; a coordinator closes it.

## Accountability

- Every case has an owner (accountable role) and a sent-to (crew), a status and a full audit trail
  (who, when, from → to, note), exportable as CSV.
- Work-order updates and scenario replays are in the same audit table.
- Fusion decisions, ingest rejections, role failures and fault toggles are logged as JSON events.

## Wording

Only cautious wording is used: "suspected loss", "needs verification", "unusual pattern".
Conflicts and caveats are shown next to the score, not hidden.

## Privacy and hygiene

- Synthetic data only. Phone numbers and e-mails are redacted from logs and from stored rejected rows.
- Citizen report text is not written to logs (report IDs only).
- No secrets in the code; optional settings come from `.env` (not committed).
- All API input is validated (Pydantic models, DMA-ID pattern, schema checks on ingest).

## Known false positives and limits

- Billing batches raise metered consumption without inflow: classified as a data artifact, not a leak (Scenario A).
- Heat-driven demand raises consumption and inflow together with flat night flow: not a leak on its own (Scenario D shows both).
- Most of the 28-day baseline is generated history (see `DATA_NOTE.md`), so confidence is capped at medium.
- Fault toggles have no authentication (demo only); a production deployment needs access control on `/api/admin/*`.
