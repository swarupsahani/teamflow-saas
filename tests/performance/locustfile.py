"""Locust load test for TeamFlow SaaS.

Target acceptance criteria at 200 concurrent users:
- Cached dashboard reads p95 < 250 ms
- Writes (POST /api/v1/projects, /api/v1/tasks) p95 < 600 ms

Run:
    locust -f tests/performance/locustfile.py --host https://localhost:8443 \
        --users 200 --spawn-rate 20 --run-time 2m --headless --csv locust_stats
"""

from __future__ import annotations

import os
import uuid

from locust import HttpUser, between, task


class TeamFlowUser(HttpUser):
    wait_time = between(0.2, 1.0)
    verify_ssl = False

    def on_start(self) -> None:
        email = os.getenv("LOADTEST_EMAIL", "owner@kiit-demo.example")
        password = os.getenv("LOADTEST_PASSWORD", "DemoPass123!")
        resp = self.client.post(
            "/api/auth/login/",
            json={"email": email, "password": password},
            verify=self.verify_ssl,
            name="POST /api/auth/login/",
        )
        if resp.status_code == 200:
            self.token = resp.json()["tokens"]["access_token"]
            self.headers = {"Authorization": f"Bearer {self.token}"}
        else:
            self.headers = {}

    @task(5)
    def read_dashboard_stats(self) -> None:
        if not self.headers:
            return
        self.client.get(
            "/api/dashboard/stats/",
            headers=self.headers,
            verify=self.verify_ssl,
            name="GET /api/dashboard/stats/ (cached)",
        )

    @task(3)
    def list_projects_v1(self) -> None:
        if not self.headers:
            return
        self.client.get(
            "/api/v1/projects?limit=20&sort=-created_at",
            headers=self.headers,
            verify=self.verify_ssl,
            name="GET /api/v1/projects",
        )

    @task(1)
    def create_project_v1_idempotent(self) -> None:
        if not self.headers:
            return
        key = str(uuid.uuid4())
        self.client.post(
            "/api/v1/projects",
            json={"name": f"LT Project {key[:8]}", "description": "loadtest", "status": "active"},
            headers={**self.headers, "Idempotency-Key": key},
            verify=self.verify_ssl,
            name="POST /api/v1/projects",
        )
