"""Command line interface (documented ingest path for the judges).

  python -m app.cli load                 create tables + load baseline (idempotent)
  python -m app.cli reset                wipe and reload baseline
  python -m app.cli replay B [C ...]     replay scenario(s)
  python -m app.cli queue [--top 8] [--json] [--dma DMA-GUL-014]
  python -m app.cli invalid-test         ingest samples/invalid_ingest.csv -> all rows rejected + logged
  python -m app.cli rejections           list rejected rows with reasons
  python -m app.cli holdout              apply holdout_injection.csv and show the result
  python -m app.cli status               banners / roles / counts
  python -m app.cli train                retrain the temporal decision tree
  python -m app.cli regenerate-history   rewrite data/generated/dma_metrics_history.csv (seeded)
"""
from __future__ import annotations

import argparse
import json
import logging
import sys


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("load"); sub.add_parser("reset"); sub.add_parser("invalid-test"); sub.add_parser("rejections")
    sub.add_parser("holdout"); sub.add_parser("status"); sub.add_parser("train"); sub.add_parser("regenerate-history")
    r = sub.add_parser("replay"); r.add_argument("scenarios", nargs="+")
    q = sub.add_parser("queue"); q.add_argument("--top", type=int, default=8); q.add_argument("--json", action="store_true")
    q.add_argument("--dma")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.ERROR)

    from app.bootstrap import ensure_loaded, reset_all
    from app.db import session_scope
    out: object
    if a.cmd == "load":
        out = ensure_loaded()
    elif a.cmd == "reset":
        out = reset_all()
    elif a.cmd == "train":
        from app.roles.temporal import train_tree
        clf = train_tree()
        out = {"trained": True, "classes": list(clf.classes_), "depth": int(clf.get_depth())}
    elif a.cmd == "regenerate-history":
        from app.ingest.loader import ensure_generated_history
        with session_scope() as s:
            out = {"written": str(ensure_generated_history(s, regenerate=True))}
    else:
        ensure_loaded()
        if a.cmd == "replay":
            from app.scenarios.replay import replay
            out = []
            for sid in a.scenarios:
                with session_scope() as s:
                    out.append(replay(s, sid))
        elif a.cmd == "invalid-test":
            from app.ingest.loader import run_invalid_ingest_test
            with session_scope() as s:
                out = run_invalid_ingest_test(s)
        elif a.cmd == "rejections":
            from app.api.intel import rejections
            out = rejections()
        elif a.cmd == "holdout":
            from app.api.intel import holdout
            out = holdout()
        elif a.cmd == "status":
            from app.api.intel import get_status
            out = get_status()
        elif a.cmd == "queue":
            from app.fusion.ranker import build_queue
            items = build_queue()
            if a.dma:
                items = [i for i in items if i["dma_id"] == a.dma]
            items = items[: a.top]
            if not a.json:
                for i in items:
                    print(f"#{i['rank']:<2} {i['dma_id']:<12} prio {i['priority_score']:.3f}  conf {i['confidence']:.2f} "
                          f"({i['confidence_band']:<6}) review={str(i['review_required']):<5} {i['next_step']:<19} "
                          f"crew={i['dispatchable_crew'] or '-':<8} {i['headline']}")
                    for c in i["conflicts"]:
                        print(f"      CONFLICT: {c}")
                return 0
            out = items
    print(json.dumps(out, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
