"""Quick concurrency smoke test for GET /api/queue (Person B runs the real Locust test).
   python -m scripts.smoke_load http://127.0.0.1:8000 50 2000"""
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

base, users, total = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
for _ in range(60):
    try:
        if httpx.get(base + "/health", timeout=2).status_code == 200:
            break
    except httpx.HTTPError:
        time.sleep(0.5)
lat, errors = [], 0


def one(_):
    t = time.perf_counter()
    try:
        r = client.get("/api/queue")
        ok = r.status_code == 200 and len(r.json()) == 8
    except httpx.HTTPError:
        ok = False
    return time.perf_counter() - t, ok


with httpx.Client(base_url=base, timeout=10, limits=httpx.Limits(max_connections=users)) as client:
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=users) as ex:
        for dt, ok in ex.map(one, range(total)):
            lat.append(dt * 1000)
            errors += not ok
    wall = time.perf_counter() - t0
lat.sort()
print(f"GET /api/queue  users={users} requests={total} errors={errors} ({100 * errors / total:.2f}%)")
print(f"throughput {total / wall:.0f} req/s | p50 {statistics.median(lat):.1f} ms | p95 {lat[int(0.95 * len(lat))]:.1f} ms | "
      f"p99 {lat[int(0.99 * len(lat))]:.1f} ms | max {lat[-1]:.1f} ms")
