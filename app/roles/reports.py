"""ROLE 3 - Citizen reports NLP (Bangla / English / Banglish).

Pipeline: normalise -> detect language -> map to DMA (hint > landmark > text alias > fuzzy > geo)
-> intent lexicon -> near-duplicate clustering (explicit duplicate_of + char n-gram TF-IDF cosine
within a time window) -> channel-weighted, recency-decayed evidence score per DMA.
A viral post counts once: clusters, not raw posts, drive the score; social media is down-weighted.
Report text is never logged.
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field

import numpy as np
from rapidfuzz import fuzz
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models as M
from app.config import REPORT_HALF_LIFE_H, REPORT_WINDOW_H
from app.roles.base import RoleResult, clip01
from app.timeutil import hours_between

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
BN_RANGE = re.compile(r"[ঀ-৿]")
LATIN = re.compile(r"[A-Za-z]")
BANGLISH_TOKENS = {"pani", "kom", "nai", "nei", "matro", "chap", "ashe", "ase", "jol", "ekdom", "bondho", "ache",
                   "kichu", "ekhon", "shudhu"}
BROAD_ALIASES = {"mohammadpur", "মোহাম্মদপুর", "dhanmondi", "ধানমন্ডি", "mirpur", "মিরপুর", "uttara", "উত্তরা"}
CHANNEL_W = {"app": 1.0, "call_center": 1.0, "ward_booth": 0.9, "social": 0.5}
INTENT_LEXICON = [
    ("waterlogging", ["জলাবদ্ধতা", "জলজট", "waterlog", "flooded", "flood"]),
    ("leak_visible", ["লিক", "leak", "burst", "ফাটা", "pipe fata", "pipe fete"]),
    ("no_water", ["পানি নেই", "পানি আসে না", "no water", "dry", "pani nai", "pani nei", "pani ashe na"]),
    ("low_pressure", ["চাপ", "pressure", "pani kom", " kom", "trickle", "matro", "কম"]),
]
INTENT_W = {"low_pressure": 1.0, "no_water": 1.0, "leak_visible": 1.0, "waterlogging": 0.3, "vague": 0.5}
DUP_COSINE = 0.80
DUP_WINDOW_MIN = 120
INCIDENT_WINDOW_MIN = 120     # copy clusters with the same (DMA, intent) within 2 h = one incident


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "").translate(BN_DIGITS).lower()
    t = t.replace("ঁ", "")                     # chandrabindu: বেড়িবাঁধ == বেড়িবাধ
    t = re.sub(r"[-_/.,!?;:()\"'|]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def detect_language(text: str) -> str:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "en"
    bn = sum(bool(BN_RANGE.match(c)) for c in letters) / len(letters)
    if bn >= 0.7:
        return "bn"
    if bn > 0.1:
        return "mixed"
    tokens = set(normalize(text).split())
    return "banglish" if tokens & BANGLISH_TOKENS else "en"


def classify_intent(norm: str) -> tuple[str, bool]:
    padded = f" {norm} "
    hits = [name for name, kws in INTENT_LEXICON if any(k in padded for k in kws)]
    if not hits:
        return "vague", False
    ambiguous = "waterlogging" in hits and len(hits) > 1
    primary = next((h for h in hits if h != "waterlogging"), hits[0])
    return primary, ambiguous


@dataclass
class Gazetteer:
    alias_to_dma: dict[str, set] = field(default_factory=dict)
    landmark_to_dma: dict[str, str] = field(default_factory=dict)
    centroids: dict[str, tuple[float, float]] = field(default_factory=dict)

    @classmethod
    def load(cls, session: Session) -> "Gazetteer":
        g = cls()
        for lm in session.scalars(select(M.Landmark)).all():
            g.landmark_to_dma[normalize(lm.landmark)] = lm.dma_id
            for a in [lm.landmark, *lm.aliases.split("|")]:
                a_n = normalize(a)
                if a_n:
                    g.alias_to_dma.setdefault(a_n, set()).add(lm.dma_id)
        for d in session.scalars(select(M.Dma)).all():
            g.centroids[d.dma_id] = (d.centroid_lat, d.centroid_lon)
        return g


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def map_to_dma(rep: M.Report, norm: str, gz: Gazetteer, known: set[str]) -> tuple[str | None, str, bool, str | None]:
    """Returns (dma_id, method, needs_review, note)."""
    text_dmas: set[str] = set()
    best_len, broad_only = 0, True
    for alias, dmas in gz.alias_to_dma.items():
        if alias and alias in norm:
            if len(alias) > best_len:
                text_dmas, best_len = set(dmas), len(alias)
                broad_only = alias in BROAD_ALIASES
            elif len(alias) == best_len:
                text_dmas |= dmas
    lm_dma = gz.landmark_to_dma.get(normalize(rep.landmark)) if rep.landmark else None
    if lm_dma is None and rep.landmark:
        lm_dma = next(iter(gz.alias_to_dma.get(normalize(rep.landmark), [])), None)

    if rep.dma_id_hint and rep.dma_id_hint in known:
        other = lm_dma or (next(iter(text_dmas)) if len(text_dmas) == 1 else None)
        if other and other != rep.dma_id_hint:
            return rep.dma_id_hint, "hint", True, f"hint {rep.dma_id_hint} disagrees with landmark/text ({other})"
        return rep.dma_id_hint, "hint", False, None
    if lm_dma:
        return lm_dma, "landmark", False, None
    if len(text_dmas) == 1:
        d = next(iter(text_dmas))
        return d, "text_alias", broad_only, ("broad area name only" if broad_only else None)
    if len(text_dmas) > 1:
        return None, "ambiguous", True, f"text matches several DMAs: {sorted(text_dmas)}"
    best = (None, 0.0)
    for alias, dmas in gz.alias_to_dma.items():
        if len(alias) >= 5:
            s = fuzz.partial_ratio(alias, norm)
            if s > best[1] and len(dmas) == 1:
                best = (next(iter(dmas)), s)
    if best[0] and best[1] >= 90:
        return best[0], "fuzzy", True, f"fuzzy alias match {best[1]:.0f}"
    if rep.lat is not None and rep.lon is not None:
        d, dist = min(((k, haversine_m(rep.lat, rep.lon, *c)) for k, c in gz.centroids.items()), key=lambda x: x[1])
        if dist <= 1500:
            return d, "geo", dist > 800, f"nearest centroid {dist:.0f} m"
    return None, "unmapped", True, "no hint, landmark, alias or coordinates matched"


class _UF:
    def __init__(self, items):
        self.p = {i: i for i in items}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)   # earliest id is the cluster root


def analyze(session: Session, as_of: str) -> list[dict]:
    """Annotate every report up to as_of (used by the role and by the DMA detail page)."""
    reps = session.scalars(select(M.Report).where(M.Report.ts <= as_of).order_by(M.Report.ts)).all()
    if not reps:
        return []
    gz = Gazetteer.load(session)
    known = set(gz.centroids)
    rows = []
    for r in reps:
        norm = normalize(r.text)
        dma, method, review, note = map_to_dma(r, norm, gz, known)
        intent, ambiguous = classify_intent(norm)
        lang = detect_language(r.text)
        rows.append({"report_id": r.report_id, "ts": r.ts, "channel": r.channel, "text": r.text,
                     "language": r.language, "language_detected": lang,
                     "language_mismatch": not (lang == r.language or (lang == "banglish" and r.language == "mixed")),
                     "dma_id": dma, "mapping_method": method, "needs_review": review, "mapping_note": note,
                     "intent": intent, "intent_ambiguous": ambiguous, "duplicate_of": r.duplicate_of, "_norm": norm})
    # ---- near-duplicate clustering ---------------------------------------------------------
    ids = [r["report_id"] for r in rows]
    uf = _UF(ids)
    by_id = {r["report_id"]: r for r in rows}
    for r in rows:
        if r["duplicate_of"] and r["duplicate_of"] in by_id:
            uf.union(r["report_id"], r["duplicate_of"])
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), min_df=1)
    mat = vec.fit_transform([r["_norm"] or r["report_id"] for r in rows])
    sim = cosine_similarity(mat)
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            a, b = rows[i], rows[j]
            if a["dma_id"] != b["dma_id"] or a["dma_id"] is None:
                continue
            if abs(hours_between(a["ts"], b["ts"])) * 60 <= DUP_WINDOW_MIN and sim[i, j] >= DUP_COSINE:
                uf.union(a["report_id"], b["report_id"])
    for r in rows:
        r["cluster_id"] = uf.find(r["report_id"])
        r["is_duplicate"] = r["cluster_id"] != r["report_id"]
        r.pop("_norm")
    _assign_incidents(rows)
    return rows


def _assign_incidents(rows: list[dict]) -> None:
    """Second dedup layer, script-independent: copy clusters that share (DMA, primary intent) and start
    within INCIDENT_WINDOW_MIN of the previous cluster form one incident. TF-IDF cannot match a Bangla post
    with its English translation (cosine ~0.06), but both map to the same DMA and intent."""
    clusters: dict[str, list[dict]] = {}
    for r in rows:
        clusters.setdefault(r["cluster_id"], []).append(r)
    open_inc: dict[tuple, tuple[str, str]] = {}          # (dma, intent) -> (incident_id, last cluster start)
    for cid, members in sorted(clusters.items(), key=lambda kv: min(m["ts"] for m in kv[1])):
        root = min(members, key=lambda m: m["ts"])
        start = root["ts"]
        key = (root["dma_id"], root["intent"])
        cur = open_inc.get(key)
        if root["dma_id"] is not None and cur and hours_between(cur[1], start) * 60 <= INCIDENT_WINDOW_MIN:
            inc = cur[0]
        else:
            inc = cid
        open_inc[key] = (inc, start)
        for m in members:
            m["incident_id"] = inc


def run(session: Session, dma_ids: list[str], as_of: str) -> tuple[dict[str, RoleResult], list[dict]]:
    rows = analyze(session, as_of)
    out: dict[str, RoleResult] = {}
    for dma_id in dma_ids:
        res = RoleResult()
        recent = [r for r in rows if r["dma_id"] == dma_id and 0 <= hours_between(r["ts"], as_of) <= REPORT_WINDOW_H]
        last_ts = max((r["ts"] for r in rows if r["dma_id"] == dma_id), default=None)
        if not recent:
            res.score, res.confidence = 0.0, 0.6
            res.signals = {"reports_raw_24h": 0, "reports_distinct_24h": 0, "reports_incidents_24h": 0,
                           "reports_raw_6h": 0,
                           "social_share": None, "reports_last_ts": last_ts}
            res.evidence.append(f"No citizen reports in the last {REPORT_WINDOW_H} h")
            out[dma_id] = res
            continue
        clusters: dict[str, list[dict]] = {}
        incidents: dict[str, list[dict]] = {}
        for r in recent:
            clusters.setdefault(r["cluster_id"], []).append(r)
            incidents.setdefault(r["incident_id"], []).append(r)
        weight = 0.0
        for members in incidents.values():
            ch_w = max(CHANNEL_W.get(m["channel"], 0.5) for m in members)
            in_w = max(0.5 if m["intent_ambiguous"] else INTENT_W.get(m["intent"], 0.5) for m in members)
            age = min(hours_between(m["ts"], as_of) for m in members)
            n_distinct = len({m["cluster_id"] for m in members})
            breadth = min(1 + 0.3 * (n_distinct - 1), 2.0)   # independent voices add, but saturate
            weight += ch_w * in_w * 0.5 ** (age / REPORT_HALF_LIFE_H) * breadth
        res.score = round(clip01(1 - math.exp(-weight / 2.5)), 3)
        raw6 = sum(1 for r in recent if hours_between(r["ts"], as_of) <= 6)
        social = sum(1 for r in recent if r["channel"] == "social") / len(recent)
        review = sum(1 for r in recent if r["needs_review"]) / len(recent)
        biggest = max(clusters.values(), key=len)
        res.signals = {"reports_raw_24h": len(recent), "reports_distinct_24h": len(clusters),
                       "reports_incidents_24h": len(incidents), "reports_raw_6h": raw6,
                       "social_share": round(social, 2), "reports_last_ts": last_ts}
        if len(clusters) >= 2 or raw6 >= 3:
            res.patterns.append("report_cluster")
        span_min = (hours_between(min(r["ts"] for r in recent), max(r["ts"] for r in recent))) * 60
        res.evidence.append(f"{len(recent)} reports in {REPORT_WINDOW_H} h ({raw6} in last 6 h) -> "
                            f"{len(clusters)} distinct after copy dedup -> {len(incidents)} incident(s) by (DMA, intent, 2 h), "
                            f"spread over {span_min:.0f} min")
        chans = {}
        for r in recent:
            chans[r["channel"]] = chans.get(r["channel"], 0) + 1
        res.evidence.append("Channels: " + ", ".join(f"{k} {v}" for k, v in sorted(chans.items(), key=lambda x: -x[1])))
        if len(biggest) >= 3:
            res.evidence.append(f"Largest cluster: {len(biggest)} near-identical posts (root {biggest[0]['cluster_id']}) counted once")
        intents = {}
        for r in recent:
            intents[r["intent"]] = intents.get(r["intent"], 0) + 1
        res.evidence.append("Intent: " + ", ".join(f"{k} {v}" for k, v in sorted(intents.items(), key=lambda x: -x[1])))
        no_hint = [r for r in recent if r["mapping_method"] != "hint"]
        if no_hint:
            res.evidence.append(f"{len(no_hint)} report(s) had no dma_id_hint; mapped via "
                                + ", ".join(sorted({r['mapping_method'] for r in no_hint})))
        mism = [r for r in recent if r["language_mismatch"]]
        if mism:
            res.evidence.append(f"{len(mism)} language label(s) corrected by detector "
                                f"(e.g. {mism[0]['report_id']}: '{mism[0]['language']}' -> '{mism[0]['language_detected']}')")
        if social > 0.6:
            res.caveats.append(f"{100 * social:.0f}% of reports are social media posts: unverified, viral copies discounted")
        if review > 0:
            res.caveats.append(f"{sum(1 for r in recent if r['needs_review'])} report(s) mapped with low certainty (needs review)")
        amb = [r["report_id"] for r in recent if r["intent_ambiguous"]]
        if amb:
            res.caveats.append(f"Ambiguous intent (waterlogging vs supply) in {', '.join(amb)}")
        res.confidence = round(max(0.2, min(0.9, 0.85 - 0.35 * social - 0.25 * review)), 3)
        out[dma_id] = res
    return out, rows
