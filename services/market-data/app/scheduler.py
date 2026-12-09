import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from libs.common import log_json, new_correlation_id, reset_correlation_id, set_correlation_id

from . import db, service
from .config import SERVICE_NAME

logger = logging.getLogger(SERVICE_NAME)


async def _daily_sync_job() -> None:
    token = set_correlation_id(f"cron-{new_correlation_id()}")
    try:
        await service.sync_watched_symbols(db.pool)
    except Exception as exc:
        log_json(logger, logging.ERROR, "eccezione nel job giornaliero", error=str(exc))
    finally:
        reset_correlation_id(token)


def create_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="Europe/Rome")
    # Chiusura NYSE alle 16:00 NY (22:00 Italia), raccolta alle 22:20
    scheduler.add_job(
        _daily_sync_job,
        trigger=CronTrigger(day_of_week="mon-fri", hour=22, minute=20, timezone="Europe/Rome"),
        id="daily_ohlcv_sync",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    return scheduler
