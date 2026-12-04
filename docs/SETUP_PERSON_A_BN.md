# Person A: সেটআপ ও চালানোর গাইড (Windows)

## ক. এই PC-তে যা আগে থেকেই আছে (যাচাই করা, 2026-12-04)

| টুল | ভার্সন | অবস্থা |
|---|---|---|
| Python | 3.14.7 (ডিফল্ট) + **3.13.3** | ✅ venv বানানো হয়েছে 3.13 দিয়ে (3.14 খুব নতুন, কিছু প্যাকেজের wheel নাও থাকতে পারে) |
| Git | 2.47.1 | ✅ |
| Docker Desktop | 27.5.1, Compose v2.32.4 | ⚠️ install করা আছে কিন্তু **চালু নেই**; WSL2 backend (docker-desktop distro) ঠিক আছে |
| Node / npm | 24.19 / 11.17 | ✅ (আমাদের দরকার নেই) |
| VS Code | 1.148 | ✅ |
| RAM | ~8 GB, 1 CPU socket | ⚠️ Docker-কে ৩–৪ GB-এর বেশি দেবেন না |

## খ. যা ডাউনলোড বা ঠিক করতে হবে

1. **Docker Desktop চালু করুন:** Start মেনু → Docker Desktop → নিচে সবুজ "Engine running" না আসা পর্যন্ত অপেক্ষা করুন।
   - Settings → Resources → Memory **4 GB**, CPU 2 (৮ GB RAM-এ এর বেশি দিলে PC ধীর হবে)।
   - যাচাই: `docker info` চালালে error আসবে না।
2. **Base image আগেই নামিয়ে রাখুন** (হ্যাকাথনের Wi-Fi ধীর হতে পারে):
   `docker pull python:3.12-slim`
3. **VS Code extension:** Python (ms-python.python), Pylance, এবং চাইলে "Thunder Client" (API টেস্ট করার জন্য)।
4. আর কিছু ডাউনলোড লাগবে না। সব Python প্যাকেজ `.venv`-এ install করা আছে (`requirements.txt`)।

## গ. প্রথমবার সেটআপ (নতুন মেশিনে বা B-র repo-তে)

```powershell
cd D:\hackathon\Final\wlp-platform
py -3.13 -m venv .venv                          # একবারই
.\.venv\Scripts\Activate.ps1                    # প্রতিবার নতুন terminal-এ
# "running scripts is disabled" error এলে একবার:  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## ঘ. যাচাই: সব ঠিক আছে কি না (প্রায় ১ মিনিট)

```powershell
python -m pytest -q                      # প্রত্যাশিত: 111 passed (A-র 72 + B-র platform/UI/cache 39)
python -m scripts.validate_models        # প্রত্যাশিত: real rows ok=True; scenario checks 11/11; robustness ok=True
python -m app.cli load                   # baseline + generated history লোড
python -m app.cli invalid-test           # প্রত্যাশিত: rejected 6, accepted 0
python -m app.cli queue                  # র‍্যাংক করা queue (GUL-014 #1, MDP-007 #2)
```

## ঙ. API চালানো (B-র UI ছাড়াই)

```powershell
uvicorn app.main:app --reload --port 8000
```

ব্রাউজারে খুলুন:

- http://localhost:8000/docs: Swagger, সব endpoint এখান থেকে চালানো যায়
- http://localhost:8000/api/queue
- http://localhost:8000/api/status
- http://localhost:8000/metrics

## চ. Scenario রিহার্সাল (ডেমোর জন্য)

```powershell
python -m app.cli reset
python -m app.cli replay B ; python -m app.cli queue       # DHN-003 -> 10 raw / 6 copy / 3 incident, field_verify, conf 0.40
python -m app.cli reset
python -m app.cli replay C ; python -m app.cli queue       # GUL/MDP conf 0.69 -> 0.35/0.30, rank একই থাকে (frozen), degraded
python -m app.cli reset
python -m app.cli replay B C ; python -m app.cli queue     # টাই হলে দুটো একসাথে
```

একই কাজ API দিয়ে: `POST /api/scenarios/B/replay`, `POST /api/reset`।

Resilience দেখাতে: `POST /api/admin/faults` এ `{"role":"reports","down":true}` পাঠান। কোনো role বন্ধ হলে বাকিগুলো দিয়ে fuse হবে। `{"role":"fusion","down":true}` পাঠালে fallback ranker চালু হবে। `{"role":"db","down":true}` পাঠালে cached snapshot দেখাবে।

## ছ. ছোট load পরীক্ষা (আসল Locust test B করবে)

```powershell
# এক terminal-এ:  uvicorn app.main:app --port 8000
python -m scripts.smoke_load http://127.0.0.1:8000 50 2000
```

এই PC-তে মাপা ফল: 0 error, 598 req/s, p50 74 ms, p95 149 ms, p99 195 ms।

## জ. B-র repo-তে আপনার কোড মেলানো

> **২০২৬-১২-০৪: merge সম্পন্ন।** A আর B-র কোড এখন একসাথে `D:\hackathon\Final\wlp-platform`-এ আছে, দুজনের কাজ এই ফোল্ডারেই হবে।
> নিচের ধাপগুলো শুধু রেফারেন্সের জন্য রাখা হলো।

1. B-র repo clone করুন। তারপর `INTEGRATION_A_B.md`-এর "A owns" তালিকার ফোল্ডার ও ফাইলগুলো কপি করুন।
2. B-র `app/db.py`, `faults.py`, `metrics.py`, `cases/service.py`, `main.py` রাখুন, আমার stub দিয়ে ওভাররাইট করবেন না। শুধু মিলিয়ে নিন নাম ও signature একই আছে কি না।
3. `python -m pytest -q` চালান। সব পাস করলে merge ঠিক আছে।
4. `models/*.joblib` আর `data/*.db` commit করবেন না (`.gitignore`-এ আছে)। `data/generated/dma_metrics_history.csv` **commit করবেন**।

## ঝ. কিছু পরিবর্তন করলে

| কী বদলালেন | এরপর চালান |
|---|---|
| role বা fusion-এর কোনো সংখ্যা | `python -m pytest -q` → `python -m scripts.validate_models` → `python -m scripts.export_mocks` (B-কে নতুন mock পাঠান) |
| generator | `python -m app.cli regenerate-history` → `python -m app.cli train` |
| contract-এ নতুন field | `docs/schemas/queue.schema.json` আর `docs/api_contract.md` আপডেট করুন, B-কে জানান |
