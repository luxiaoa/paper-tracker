"""Built-in scheduler so the tracker can run unattended (定时启动).

Two modes, no external dependency:

* daily at a fixed ``HH:MM`` (``SCHEDULE_TIME``), or
* every N hours (``SCHEDULE_INTERVAL_HOURS`` > 0).

For production you may instead prefer the OS scheduler (cron / Windows Task
Scheduler) calling ``python run.py --once`` — see the README.
"""

import logging
import time
from datetime import datetime, timedelta
from typing import Callable


def _seconds_until_daily(schedule_time: str) -> float:
    hour, minute = [int(x) for x in schedule_time.split(":")]
    now = datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def run_scheduled(run_fn: Callable[[], None], schedule_time: str, interval_hours: int) -> None:
    if interval_hours and interval_hours > 0:
        logging.info("Scheduler: running every %d hour(s). Press Ctrl+C to stop.", interval_hours)
        while True:
            _safe_run(run_fn)
            logging.info("Sleeping %d hour(s) until next run...", interval_hours)
            time.sleep(interval_hours * 3600)
    else:
        logging.info("Scheduler: running daily at %s. Press Ctrl+C to stop.", schedule_time)
        while True:
            wait = _seconds_until_daily(schedule_time)
            next_run = datetime.now() + timedelta(seconds=wait)
            logging.info("Next run at %s (in %.1f hours).", next_run.strftime("%Y-%m-%d %H:%M"), wait / 3600)
            time.sleep(wait)
            _safe_run(run_fn)


def _safe_run(run_fn: Callable[[], None]) -> None:
    try:
        run_fn()
    except Exception as e:
        # Never let a single failed run kill the long-running scheduler.
        logging.exception("Scheduled run failed: %s", e)
