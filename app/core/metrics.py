"""Prometheus metrics, exposed at /metrics with the HTTP metrics (owner: Person B).

The nrw_* names are imported by Person A's ingest/roles/fusion code: keep names and labels.
"""
from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

# ---- used by Person A ----
INGEST_ROWS = Counter("nrw_ingest_rows_total", "Rows seen by ingest", ["entity", "source", "result"])
ROLE_RUNS = Counter("nrw_role_runs_total", "Intelligence role executions", ["role", "status"])
ROLE_LATENCY = Histogram("nrw_role_latency_seconds", "Role execution time", ["role"])
QUEUE_BUILD_LATENCY = Histogram("nrw_queue_build_seconds", "Full queue (roles+fusion+rank) build time")
QUEUE_CACHE = Counter("nrw_queue_cache_total", "Queue cache lookups", ["result"])
FUSION_DECISIONS = Counter("nrw_fusion_decisions_total", "Fusion decisions emitted", ["next_step", "review_required"])
QUEUE_REVIEW_REQUIRED = Gauge("nrw_queue_review_required", "Queue items needing human review")
FALLBACK_ACTIVE = Gauge("nrw_fallback_active", "1 when the fallback ranker produced the queue")
PRESSURE_FEED_DELAY = Gauge("nrw_pressure_feed_delay_minutes", "Minutes since last live pressure reading", ["dma_id"])
SCENARIO_REPLAYS = Counter("nrw_scenario_replays_total", "Scenario replays", ["scenario"])

# ---- Person B ----
CASE_EVENTS = Counter("nrw_case_events_total", "Case workflow actions", ["action"])
AUDIT_EVENTS = Counter("nrw_audit_events_total", "Audit rows written", ["entity_type", "action"])
ROLE_FAULT = Gauge("nrw_fault_active", "1 if a role/dependency is forced down for the resilience demo", ["role"])
