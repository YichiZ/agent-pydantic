"""Intake agent: ingests phone and Gmail events and resolves each one's tenant. `celery -A agents.intake ...`
finds the Celery app here."""

from agents.intake.celery_app import app

__all__ = ['app']
