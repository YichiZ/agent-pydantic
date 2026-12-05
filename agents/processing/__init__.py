"""Processing agent: ingests phone and Gmail events and resolves each one's tenant. `celery -A agents.processing ...`
finds the Celery app here."""

from agents.processing.celery_app import app

__all__ = ['app']
