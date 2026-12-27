"""Idempotent seed script creating two realistic demo tenants for local evaluation.

Demo tenants (LOCAL DEVELOPMENT ONLY — never use these credentials in production):
  1. KIIT Software Solutions   — owner@kiit-demo.example / DemoPass123!
  2. Odisha Tech Solutions     — owner@odisha-demo.example / DemoPass123!
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django  # noqa: E402

django.setup()

from apps.comments.services import CommentService  # noqa: E402
from apps.identity.services import AuthService  # noqa: E402
from apps.projects.services import ProjectService  # noqa: E402
from apps.tasks.services import TaskService  # noqa: E402
from apps.tenancy.models import RoleName, Tenant  # noqa: E402
from apps.tenancy.repositories import MembershipRepository  # noqa: E402
from apps.tenancy.services import TenancyService  # noqa: E402

DEMO_PASSWORD = "DemoPass123!"

SEED_DATA = [
    {
        "company_name": "KIIT Software Solutions",
        "slug": "kiit-software",
        "email": "owner@kiit-demo.example",
        "full_name": "Aarav Panda",
        "plan": "pro",
        "projects": [
            ("Campus Portal Revamp", "Modernize student and faculty portal APIs."),
            ("Placement Tracker", "Track MCA placement drives and interview rounds."),
        ],
    },
    {
        "company_name": "Odisha Tech Solutions",
        "slug": "odisha-tech",
        "email": "owner@odisha-demo.example",
        "full_name": "Priya Mohanty",
        "plan": "business",
        "projects": [
            ("Smart Transit API", "Real-time bus tracking and ticketing backend."),
            ("Civic Helpdesk", "Citizen complaint triage and SLA dashboard."),
        ],
    },
]


def seed() -> None:
    for item in SEED_DATA:
        existing = Tenant.objects.filter(slug=item["slug"]).first()
        if existing is not None:
            print(f"[skip] Tenant '{item['slug']}' already exists (id={existing.id}).")
            continue

        tenant, user, _membership = TenancyService.signup_tenant(
            company_name=item["company_name"],
            slug=item["slug"],
            email=item["email"],
            full_name=item["full_name"],
            password=DEMO_PASSWORD,
            plan=item["plan"],
        )
        print(f"[created] Tenant '{tenant.name}' (slug={tenant.slug}, id={tenant.id})")

        for proj_name, proj_desc in item["projects"]:
            project = ProjectService.create_project(
                tenant_id=tenant.id,
                actor=user,
                name=proj_name,
                description=proj_desc,
                status="active",
            )
            task = TaskService.create_task(
                tenant_id=tenant.id,
                actor=user,
                project_id=project.id,
                title=f"Design schema for {proj_name}",
                description="Document ERD, indexes, and RLS tenant isolation rules.",
                assignee_id=user.id,
                status="open",
                priority="high",
            )
            CommentService.create_comment(
                tenant_id=tenant.id,
                actor=user,
                task_id=task.id,
                content="Initial architectural draft ready for review.",
            )

        client, raw_secret = AuthService.create_oauth_client(
            tenant_id=tenant.id,
            actor=user,
            name=f"{tenant.slug}-integration",
            scopes=[
                "projects:read",
                "projects:write",
                "tasks:read",
                "tasks:write",
                "comments:read",
                "comments:write",
            ],
        )
        print(
            f"  OAuth2 client created: client_id={client.client_id} "
            f"client_secret={raw_secret} (save locally for testing)"
        )
        print(f"  Login: {item['email']} / {DEMO_PASSWORD}")
        assert MembershipRepository.get_for_user(tenant.id, user.id).role.name == RoleName.OWNER


if __name__ == "__main__":
    seed()
