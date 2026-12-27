from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class SharedBase(DeclarativeBase):
    """Declarative base for Django-owned tables mapped read/write by FastAPI.

    Alembic does NOT manage or migrate tables attached to SharedBase.
    """


class OwnedBase(DeclarativeBase):
    """Declarative base for FastAPI-owned operational tables managed by Alembic."""
