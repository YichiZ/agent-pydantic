"""Intake agent: ingests phone and Gmail events and resolves each one's tenant. `celery -A agents.wip.archive.intake_v0 ...`
finds the Celery app here."""

from agents.wip.archive.intake_v0.celery_app import app

__all__ = ['app']
