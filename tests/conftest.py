import logging
import os

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
logging.disable(logging.WARNING)

import pytest  # noqa: E402

from app.core import state  # noqa: E402
from app.core.faults import FAULTS  # noqa: E402
from app.db import Base, engine, init_db, session_scope  # noqa: E402
from app.ingest.loader import load_baseline  # noqa: E402


@pytest.fixture()
def db():
    """Fresh in-memory DB with the baseline loaded; faults cleared."""
    for k in FAULTS:
        FAULTS[k] = False
    Base.metadata.drop_all(engine)
    init_db()
    with session_scope() as s:
        load_baseline(s)
    state.bump("test")
    with session_scope() as s:
        yield s
    for k in FAULTS:
        FAULTS[k] = False


def by_dma(queue):
    return {i["dma_id"]: i for i in queue}
