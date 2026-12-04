"""The queue cache must notice writes made by another process (the CLI next to a running API).

Simulated by disabling state.bump() during the write, which is exactly what a separate process looks
like to the API: the database changes but this process's version counter does not.
"""
from app.core import state
from app.fusion.ranker import build_queue
from app.scenarios import replay as scen


def _dhn(q):
    return next(i for i in q if i["dma_id"] == "DMA-DHN-003")


def test_cli_replay_from_another_process_refreshes_cached_queue(db, monkeypatch):
    before = _dhn(build_queue())
    assert before["next_step"] != "field_verify"
    monkeypatch.setattr(state, "bump", lambda reason="": state.version())  # "other process": no bump here
    scen.replay(db, "B")
    db.commit()
    after = _dhn(build_queue())
    assert after["next_step"] == "field_verify" and after["confidence"] <= 0.40


def test_cached_queue_is_reused_when_nothing_changed(db):
    from app.core.metrics import QUEUE_CACHE
    build_queue()
    hits = QUEUE_CACHE.labels(result="hit")._value.get()
    build_queue()
    assert QUEUE_CACHE.labels(result="hit")._value.get() == hits + 1
