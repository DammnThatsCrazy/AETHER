"""
Aether Agent Layer — Celery Application
Configures the Celery app with Redis broker, priority queues,
task routing, and retry policies.

Usage:
    # Start worker:
    celery -A task_queue.celery_app worker -l info -Q discovery,enrichment,default

    # Start beat scheduler:
    celery -A task_queue.celery_app beat -l info
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger("aether.queue")

# Jobs import from this directory when they run. The celery command has it on the
# import path only while the app loads, then removes one entry for it; adding
# another, even when one is present, leaves it there for the jobs.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Broker / backend URLs (default to local Redis)
BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")

# ---------------------------------------------------------------------------
# Celery app factory (lazy — only imports Celery if available)
# ---------------------------------------------------------------------------

_celery_app = None
_CELERY_AVAILABLE = False

try:
    from celery import Celery

    _celery_app = Celery(
        "aether_agent",
        broker=BROKER_URL,
        backend=RESULT_BACKEND,
        # Without this the worker starts but rejects every job as unregistered.
        include=["task_queue.tasks"],
    )

    _celery_app.conf.update(
        # Serialization
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",

        # Timezone
        timezone="UTC",
        enable_utc=True,

        # Priority queues (0 = highest)
        task_queue_max_priority=10,
        task_default_priority=5,

        # Routing: all production controller queues are explicitly routable.
        task_routes={
            "task_queue.tasks.execute_discovery_task": {"queue": "discovery"},
            "task_queue.tasks.execute_enrichment_task": {"queue": "enrichment"},
            "task_queue.tasks.execute_verification_task": {"queue": "verification"},
            "task_queue.tasks.execute_commit_task": {"queue": "commit"},
            "task_queue.tasks.execute_recovery_task": {"queue": "recovery"},
            "task_queue.tasks.execute_task": {"queue": "default"},
            # Backend worker bridge dispatches this by name with an explicit
            # per-envelope queue; this entry is the fallback when no queue is
            # given (e.g. manual/apply_async without routing).
            "aether.agent.execute_objective_step": {"queue": "default"},
        },

        # Default queue
        task_default_queue="default",

        # Retry / dead-letter / hosted worker safety defaults
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        task_track_started=True,
        task_time_limit=int(os.getenv("CELERY_TASK_TIME_LIMIT", "900")),
        task_soft_time_limit=int(os.getenv("CELERY_TASK_SOFT_TIME_LIMIT", "840")),
        task_default_retry_delay=int(os.getenv("CELERY_RETRY_DELAY", "30")),
        task_publish_retry=True,
        task_publish_retry_policy={"max_retries": 3, "interval_start": 1, "interval_step": 2, "interval_max": 10},
        worker_prefetch_multiplier=4,
        worker_send_task_events=True,
        task_send_sent_event=True,
        broker_transport_options={
            "visibility_timeout": int(os.getenv("CELERY_VISIBILITY_TIMEOUT", "3600")),
            "queue_order_strategy": "priority",
        },

        # Result expiry (24 hours)
        result_expires=86400,

        # Concurrency
        worker_concurrency=int(os.getenv("CELERY_CONCURRENCY", "8")),
    )

    _CELERY_AVAILABLE = True
    logger.info("Celery configured (broker=%s)", BROKER_URL)

except ImportError:
    logger.info(
        "Celery not installed — falling back to in-memory queue. "
        "Install with: pip install celery[redis]"
    )


def get_celery_app() -> "Celery | None":
    """Return the Celery app instance, or None if Celery is not installed."""
    return _celery_app


def is_celery_available() -> bool:
    return _CELERY_AVAILABLE
