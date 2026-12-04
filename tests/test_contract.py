import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from app.config import ROOT
from app.core.faults import set_fault
from app.fusion.ranker import build_queue
from app.fusion.status import build_status
from app.scenarios.replay import replay

SCHEMAS = ROOT / "docs" / "schemas"


def _validate(schema_file, payload, ref=None):
    schema = json.loads((SCHEMAS / schema_file).read_text(encoding="utf-8"))
    if ref:
        schema = {**schema["$defs"][ref], "$defs": schema["$defs"]}
    errs = list(Draft202012Validator(schema).iter_errors(payload))
    assert not errs, [f"{list(e.path)}: {e.message}" for e in errs[:5]]


@pytest.mark.parametrize("setup", [[], ["A"], ["B"], ["C"], ["D"], ["E"], ["B", "C"], ["fault:reports"], ["fault:fusion"]])
def test_queue_matches_contract(db, setup):
    for x in setup:
        set_fault(x[6:], True) if x.startswith("fault:") else replay(db, x)
    q = build_queue(db, use_cache=False)
    _validate("queue.schema.json", q)
    assert [i["rank"] for i in q] == list(range(1, len(q) + 1))


def test_status_matches_contract(db):
    replay(db, "C")
    _validate("status.schema.json", build_status(db))


def test_replay_result_matches_contract(db):
    _validate("scenarios.schema.json", replay(db, "B"), ref="ReplayResult")


@pytest.mark.parametrize("path", sorted((ROOT / "mock").glob("mock_queue*.json")))
def test_mock_files_match_contract(path: Path):
    _validate("queue.schema.json", json.loads(path.read_text(encoding="utf-8")))
