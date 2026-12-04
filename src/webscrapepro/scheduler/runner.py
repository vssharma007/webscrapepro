"""APScheduler integration for per-site scrape intervals and missed-job recovery."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MISSED
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.orm import Session, sessionmaker

from webscrapepro.db.repository import PriceTrackerRepository
from webscrapepro.db.session import session_scope
from webscrapepro.logging_config import get_logger
from webscrapepro.services.tracker import ScrapeCycleResult, TrackingService

logger = get_logger("scheduler.runner")


class ScrapeScheduler:
    """Manages APScheduler recurring scrape jobs per site and recovers missed jobs."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        tracking_service: TrackingService,
        misfire_grace_seconds: int = 300,
    ) -> None:
        self.session_factory = session_factory
        self.tracking_service = tracking_service
        self.misfire_grace_seconds = misfire_grace_seconds
        self.scheduler = BackgroundScheduler(
            job_defaults={
                "coalesce": True,
                "max_instances": 1,
                "misfire_grace_time": misfire_grace_seconds,
            }
        )
        self.scheduler.add_listener(
            self._on_scheduler_event,
            EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED,
        )
        self.event_history: list[dict[str, Any]] = []

    def _on_scheduler_event(self, event) -> None:
        code_map = {
            EVENT_JOB_EXECUTED: "executed",
            EVENT_JOB_ERROR: "error",
            EVENT_JOB_MISSED: "missed",
        }
        status = code_map.get(event.code, "unknown")
        self.event_history.append({"job_id": event.job_id, "status": status})
        if status == "missed":
            logger.warning("APScheduler detected missed job %s; triggering recovery", event.job_id)
        elif status == "error":
            logger.error("APScheduler job %s failed: %s", event.job_id, event.exception)
        else:
            logger.info("APScheduler job %s completed", event.job_id)

    def _run_site_job(self, site_name: str, job_id: str) -> ScrapeCycleResult:
        logger.info("Running scheduled scrape for site %r (%s)", site_name, job_id)
        return self.tracking_service.scrape_site(site_name=site_name, job_id=job_id)

    def sync_site_jobs(self) -> list[str]:
        """Register or update APScheduler IntervalTrigger jobs for every active site."""
        registered_ids: list[str] = []
        with session_scope(self.session_factory) as session:
            repo = PriceTrackerRepository(session)
            sites = repo.list_sites(active_only=True)

        active_job_ids = set()
        for site in sites:
            job_id = f"scrape-site-{site.name}"
            active_job_ids.add(job_id)
            self.scheduler.add_job(
                func=self._run_site_job,
                trigger=IntervalTrigger(minutes=max(1, site.scrape_interval_minutes)),
                id=job_id,
                name=f"Scrape {site.name}",
                kwargs={"site_name": site.name, "job_id": job_id},
                replace_existing=True,
                coalesce=True,
                misfire_grace_time=self.misfire_grace_seconds,
            )
            registered_ids.append(job_id)

        for existing in list(self.scheduler.get_jobs()):
            if existing.id.startswith("scrape-site-") and existing.id not in active_job_ids:
                self.scheduler.remove_job(existing.id)

        return registered_ids

    def recover_missed_jobs(self, reference_time: datetime | None = None) -> list[ScrapeCycleResult]:
        """Detect sites overdue relative to their interval and execute catch-up scrapes."""
        with session_scope(self.session_factory) as session:
            repo = PriceTrackerRepository(session)
            overdue_sites = repo.get_overdue_sites(reference_time=reference_time)
            overdue_names = [s.name for s in overdue_sites]

        results: list[ScrapeCycleResult] = []
        for site_name in overdue_names:
            job_id = f"recovery-{site_name}"
            logger.info("Recovering overdue scrape job for site %r", site_name)
            res = self.tracking_service.scrape_site(site_name=site_name, job_id=job_id)
            results.append(res)
        return results

    def start(self, run_recovery: bool = True) -> list[str]:
        """Start APScheduler, sync site jobs, and optionally recover overdue jobs."""
        if not self.scheduler.running:
            self.scheduler.start()
        job_ids = self.sync_site_jobs()
        if run_recovery:
            self.recover_missed_jobs()
        return job_ids

    def stop(self, wait: bool = True) -> None:
        """Gracefully shut down APScheduler."""
        if self.scheduler.running:
            self.scheduler.shutdown(wait=wait)

    def list_jobs(self) -> list[dict[str, Any]]:
        """Return metadata for currently scheduled APScheduler jobs."""
        return [
            {
                "id": job.id,
                "name": job.name,
                "next_run_time": job.next_run_time.isoformat() if job.next_run_time else None,
                "trigger": str(job.trigger),
            }
            for job in self.scheduler.get_jobs()
        ]
