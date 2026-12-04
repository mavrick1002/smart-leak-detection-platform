import ast
import json
import re

from app.config import ROOT
from app.fusion.ranker import build_queue
from app.scenarios.replay import replay

BANNED = re.compile(r"\b(theft|thief|illegal|fraud|stolen|culprit|guilty)\b", re.I)


def _code_mentions(path, name):
    """True if `name` appears in code (attribute, string constant, name) - docstrings/comments ignored."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))
                  and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == name:
            return True
        if isinstance(node, ast.Name) and node.id == name:
            return True
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and name in node.value \
                and id(node) not in docstrings:
            return True
    return False


def test_ground_truth_tag_never_used_in_ranking_code():
    for folder in ("roles", "fusion"):
        for py in (ROOT / "app" / folder).glob("*.py"):
            assert not _code_mentions(py, "ground_truth_tag"), py


def test_never_auto_dispatch_and_safe_wording(db):
    for s in ("A", "B", "C", "D", "E"):
        replay(db, s)
    q = build_queue(db, use_cache=False)
    assert all(i["auto_dispatch"] is False for i in q)
    assert not BANNED.search(json.dumps(q, ensure_ascii=False))


def test_low_confidence_always_needs_review(db):
    for s in ("B", "C"):
        replay(db, s)
    for i in build_queue(db, use_cache=False):
        if i["confidence"] < 0.6:
            assert i["review_required"]
