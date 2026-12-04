"""Load test for the prioritization API (the documented load-test path).

Run (API must be up):
  locust -f loadtest/locustfile.py --headless -u 50 -r 10 -t 2m \
         --host http://127.0.0.1:8000 --csv loadtest/results/run --html loadtest/results/run.html

Mix: what an operator console does: poll the ranked queue (most), status banners, health, case list.
"""
from locust import HttpUser, between, task


class Operator(HttpUser):
    wait_time = between(0.5, 2)

    @task(6)
    def queue(self):
        self.client.get("/api/queue")

    @task(2)
    def status(self):
        self.client.get("/api/status")

    @task(1)
    def cases(self):
        self.client.get("/api/cases")

    @task(1)
    def health(self):
        self.client.get("/health")
