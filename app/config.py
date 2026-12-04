"""Central configuration for Person A's intelligence pipeline (env-overridable, no secrets)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_PACK = Path(os.getenv("NRW_DATA_PACK", ROOT / "Data_Pack"))
SAMPLES = DATA_PACK / "samples"
SCENARIOS = DATA_PACK / "scenarios"
SCHEMAS = DATA_PACK / "schemas"
GENERATED_DIR = Path(os.getenv("NRW_GENERATED_DIR", ROOT / "data" / "generated"))
MODEL_DIR = Path(os.getenv("NRW_MODEL_DIR", ROOT / "models"))

# Operational "now" for the starter pack (evening of 2025-12-01, 00:00 local = 18:00Z).
# The effective as_of is max(DEFAULT_AS_OF, latest ingested timestamp).
DEFAULT_AS_OF = os.getenv("NRW_AS_OF", "2025-12-01T18:00:00Z")

POLICY_VERSION = "fusion-v1.1"
MODEL_VERSION = "temporal-rules-v1+tree-v1"

HISTORY_DAYS = int(os.getenv("NRW_HISTORY_DAYS", "28"))
HISTORY_SEED = int(os.getenv("NRW_HISTORY_SEED", "2025"))
BASELINE_WINDOW_DAYS = 28

REVIEW_THRESHOLD = 0.60          # confidence below this -> review_required
BAND_HIGH = 0.70
BAND_MEDIUM = 0.45
REPORT_WINDOW_H = 24
REPORT_HALF_LIFE_H = 12
CRITICAL_SITE_RADIUS_M = 400

KNOWN_FLAGS = {"ok", "estimated", "stale", "interpolated", "billing_batch"}
