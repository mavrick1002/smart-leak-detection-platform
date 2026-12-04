"""Schema-driven validation: CSV strings -> typed dict -> Data_Pack JSON-schema check -> semantic checks.

Every rejected row gets human-readable reasons, e.g.
  "metered_consumption_kl: -50.0 is less than the minimum of 0"
  "dma_id: 'DMA-XXX-999' not found in dma_master"
"""
from __future__ import annotations

import json
from functools import lru_cache

from jsonschema import Draft202012Validator

from app.config import SCHEMAS
from app.timeutil import canon

ENTITY_SCHEMA = {
    "dma_master": "dma_master.schema.json",
    "dma_metrics": "dma_metrics.schema.json",
    "citizen_reports": "citizen_reports.schema.json",
    "work_orders": "work_orders.schema.json",
    "pressure_events": "pressure_events.schema.json",
    "critical_sites": "critical_sites.schema.json",
    "crews": "crews.schema.json",
    "landmark_gazetteer": "landmark_gazetteer.schema.json",
    "pressure_feed_status": "pressure_feed_status.schema.json",
    "work_order_update": "work_order_update.schema.json",
}
TS_FIELDS = {"ts", "opened_at", "ts_start", "ts_end", "shift_start", "shift_end", "closed_at", "last_live_at"}
NULL_TOKENS = {"", "null", "none", "nan", "NULL", "None"}
# entities whose dma_id must exist in dma_master
DMA_REF_ENTITIES = {"dma_metrics", "work_orders", "pressure_events", "critical_sites", "landmark_gazetteer"}


@lru_cache(maxsize=None)
def schema_for(entity: str) -> dict:
    with open(SCHEMAS / ENTITY_SCHEMA[entity], encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=None)
def _validator(entity: str) -> Draft202012Validator:
    return Draft202012Validator(schema_for(entity))


def _types(spec: dict) -> list[str]:
    t = spec.get("type")
    if t is None:
        return ["enum"] if "enum" in spec else []
    return t if isinstance(t, list) else [t]


def coerce_row(entity: str, raw: dict) -> tuple[dict, list[str]]:
    """Convert CSV strings to the types declared in the entity's schema. Returns (typed, errors)."""
    schema = schema_for(entity)
    props = schema.get("properties", {})
    required = set(schema.get("required", []))
    out: dict = {}
    errors: list[str] = []
    for key, value in raw.items():
        if key is None:
            errors.append("row has more columns than the header")
            continue
        spec = props.get(key)
        if spec is None:
            continue  # unknown CSV column: ignored (documented)
        sval = value.strip() if isinstance(value, str) else value
        types = _types(spec)
        if isinstance(sval, str) and sval in NULL_TOKENS and key != "data_quality_flags":
            if key in required:
                errors.append(f"{key}: required field is empty")
            else:
                out[key] = None
            continue
        try:
            if "array" in types:
                if isinstance(sval, list):
                    out[key] = sval
                else:
                    tokens = [t.strip() for t in str(sval or "").split("|") if t.strip()]
                    out[key] = tokens or ["ok"]
            elif "integer" in types:
                f = float(sval)
                if not f.is_integer():
                    raise ValueError
                out[key] = int(f)
            elif "number" in types:
                out[key] = float(sval)
            else:
                out[key] = sval
        except (TypeError, ValueError):
            errors.append(f"{key}: {value!r} is not a valid {types[0] if types else 'value'}")
            continue
        if key in TS_FIELDS and out.get(key) is not None:
            try:
                out[key] = canon(out[key])
            except (TypeError, ValueError):
                errors.append(f"{key}: {value!r} is not a valid UTC ISO-8601 timestamp")
                out.pop(key, None)
    return out, errors


def validate_row(entity: str, raw: dict, known_dmas: set[str] | None = None) -> tuple[dict | None, list[str]]:
    typed, errors = coerce_row(entity, raw)
    if not errors:
        for err in sorted(_validator(entity).iter_errors(typed), key=lambda e: list(e.path)):
            where = ".".join(str(p) for p in err.path) or "row"
            errors.append(f"{where}: {err.message}")
    if known_dmas is not None and entity in DMA_REF_ENTITIES:
        dma = typed.get("dma_id")
        if dma and dma not in known_dmas:
            errors.append(f"dma_id: {dma!r} not found in dma_master")
    if entity == "dma_metrics" and not errors:
        inflow = typed.get("inflow_kl")
        if inflow is not None and typed["night_flow_kl_h"] >= inflow / 24.0 and "billing_batch" not in typed["data_quality_flags"]:
            errors.append("night_flow_kl_h must stay below average hourly inflow (inflow_kl/24)")
    if entity == "citizen_reports" and typed.get("dma_id_hint") and known_dmas is not None:
        if typed["dma_id_hint"] not in known_dmas:
            typed["dma_id_hint"] = None  # unknown hint -> treat as missing, resolved by NLP mapping
    return (None, errors) if errors else (typed, [])
