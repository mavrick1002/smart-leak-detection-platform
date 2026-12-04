"""Bangla operator alert (recommended item in the brief, section 6 / 8).

A fixed template, filled ONLY from fields of the queue item itself: no LLM, no invented readings.
Every field the text quotes is listed in `cites`, so the alert can be checked against the evidence
(brief section 15: generated text must cite evidence fields). Wording stays cautious:
"সম্ভাব্য অপচয়" (suspected loss), "যাচাই প্রয়োজন" (needs verification), "অস্বাভাবিক ধরন" (unusual pattern).
"""
from __future__ import annotations

_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")

BAND_BN = {"high": "উচ্চ", "medium": "মাঝারি", "low": "কম"}
FEED_BN = {"stale": "স্থবির", "offline": "বন্ধ"}
NEXT_STEP_BN = {
    "acoustic_verify": "খননের আগে শব্দ শনাক্তকারী যন্ত্র নিয়ে মাঠে দল পাঠিয়ে পাইপে লিক আছে কি না যাচাই করা",
    "field_verify": "দল পাঠানোর আগে অভিযোগকারীদের ফোন করে বা ওয়ার্ডে খোঁজ নিয়ে অভিযোগগুলো যাচাই করা",
    "meter_audit_review": "মাঠে দল নয়: বিলিং ও মিটার দলের সাথে বসে হিসাবের অস্বাভাবিকতা পর্যালোচনা করা",
    "dma_review": "দল পাঠানোর আগে NRW বিশ্লেষক দিয়ে DMA-র পানির হিসাব পর্যালোচনা করা",
    "monitor": "আপাতত নিয়মিত নজরদারি; বাড়তি পদক্ষেপ দরকার নেই",
}
PATTERN_BN = {
    "night_flow_uplift": "রাতের প্রবাহ বৃদ্ধি (সম্ভাব্য অপচয়)",
    "apparent_loss_widening": "হিসাব-বহির্ভূত পানি বৃদ্ধি",
    "report_cluster": "অভিযোগের গুচ্ছ",
    "report_cluster_unconfirmed": "অভিযোগের গুচ্ছ, কিন্তু মিটারে সমর্থন নেই (যাচাই প্রয়োজন)",
    "pressure_event": "চাপ কমে যাওয়ার ঘটনা",
    "aging_work_order": "দীর্ঘদিন খোলা কাজের আদেশ",
    "billing_artifact": "বিলিং ব্যাচের কারণে হিসাবের অস্বাভাবিকতা (পাইপে ক্ষতির চিহ্ন নয়)",
    "demand_surge": "চাহিদা বৃদ্ধি (যেমন গরমে), অপচয়ের চিহ্ন নয়",
    "stale_data": "পুরনো বা আনুমানিক তথ্য",
}


def bn(x) -> str:
    """Number -> Bangla digits (ints as-is, floats with up to 2 decimals)."""
    if isinstance(x, float):
        x = f"{x:.2f}".rstrip("0").rstrip(".")
    return str(x).translate(_BN_DIGITS)


def build_alert_bn(item: dict) -> dict:
    s, fr = item["signals"], item["data_freshness"]
    parts: list[str] = []
    cites: list[str] = ["dma_name", "dma_id"]
    place = f"{item['dma_name']} ({item['dma_id']})"

    if item.get("fallback"):
        parts.append("সতর্কতা: বিশ্লেষণ মডেল এখন অনুপলব্ধ, তাই শুধু নিয়মভিত্তিক ক্রম দেখানো হচ্ছে।")
        cites.append("fallback")

    pats = [PATTERN_BN[p] for p in item.get("pattern", []) if p in PATTERN_BN]
    if pats:
        parts.append(f"{place}: অস্বাভাবিক ধরন: {', '.join(pats)}।")
        cites.append("pattern")
    else:
        parts.append(f"{place}: কোনো অস্বাভাবিক ধরন পাওয়া যায়নি।")

    raw24 = s.get("reports_raw_24h") or 0
    if raw24:
        inc = s.get("reports_incidents_24h") or s.get("reports_distinct_24h") or 0
        parts.append(f"গত ২৪ ঘণ্টায় {bn(raw24)}টি অভিযোগ এসেছে (গত ৬ ঘণ্টায় {bn(s.get('reports_raw_6h') or 0)}টি); "
                     f"একই লেখার কপি ও একই ঘটনা মিলিয়ে {bn(inc)}টি আলাদা ঘটনা।")
        cites += ["signals.reports_raw_24h", "signals.reports_raw_6h", "signals.reports_incidents_24h"]

    pct = s.get("night_flow_uplift_pct")
    if pct is not None:
        if abs(pct) >= 5:
            parts.append(f"রাতের প্রবাহ ২৮ দিনের স্বাভাবিকের চেয়ে {bn(abs(round(pct)))}% {'বেশি' if pct > 0 else 'কম'}।")
        else:
            parts.append("রাতের প্রবাহ স্বাভাবিক সীমার মধ্যে।")
        cites.append("signals.night_flow_uplift_pct")

    band = s.get("est_loss_band_kl_day")
    if band:
        parts.append(f"আনুমানিক সম্ভাব্য অপচয় দিনে {bn(band[0])}–{bn(band[1])} কিলোলিটার।")
        cites.append("signals.est_loss_band_kl_day")

    n_sites = s.get("critical_sites_within_400m") or 0
    if n_sites and item.get("critical_sites"):
        first = item["critical_sites"][0]["name"]
        parts.append(f"৪০০ মিটারের মধ্যে {bn(n_sites)}টি গুরুত্বপূর্ণ স্থাপনা আছে "
                     f"({'যেমন ' if n_sites > 1 else ''}{first})।")
        cites += ["signals.critical_sites_within_400m", "critical_sites"]

    wo_days = s.get("oldest_open_wo_days")
    if wo_days is not None and wo_days >= 7:
        parts.append(f"একটি কাজের আদেশ {bn(round(wo_days))} দিন ধরে খোলা।")
        cites.append("signals.oldest_open_wo_days")

    degraded = False
    if fr.get("pressure_feed_status") in FEED_BN:
        degraded = True
        delay = fr.get("pressure_delay_min")
        txt = f"চাপ সেন্সরের তথ্য {FEED_BN[fr['pressure_feed_status']]}"
        if delay is not None:
            txt += f", {bn(delay)} মিনিট দেরি"
        txt += "।"
        if fr.get("rank_frozen_at"):
            txt += f" র‍্যাংক {bn(fr['rank_frozen_at'][11:16])} UTC-র শেষ জানা তথ্যে স্থির রাখা হয়েছে।"
            cites.append("data_freshness.rank_frozen_at")
        parts.append(txt)
        cites += ["data_freshness.pressure_feed_status", "data_freshness.pressure_delay_min"]
    if "stale_data" in item.get("pattern", []):
        degraded = True

    parts.append(f"{'তাই ' if degraded else ''}এই মূল্যায়নের ওপর আস্থা {BAND_BN[item['confidence_band']]} "
                 f"({bn(round(item['confidence'], 2))})।")
    cites += ["confidence_band", "confidence"]
    parts.append(f"পরবর্তী নিরাপদ পদক্ষেপ: {NEXT_STEP_BN[item['next_step']]}।")
    cites.append("next_step")
    if item.get("review_required"):
        parts.append("মানুষের পর্যালোচনা প্রয়োজন; সিস্টেম নিজে কোনো দল পাঠায় না।")
        cites.append("review_required")
    return {"text": " ".join(parts), "cites": cites}
