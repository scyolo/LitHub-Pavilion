"""Single active job, honest checkpoints, and task-owned database sessions."""
import asyncio
import logging
import smtplib
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from email.message import EmailMessage

import httpx
from sqlalchemy.orm import Session

from app.cleaning import is_noise_title, normalize_title
from app.collectors.dblp import fetch_toc, probe_dblp, toc_key_for
from app.collectors.http_client import make_client
from app.collectors.openalex import OpenAlexBudgetExhausted, fetch_works_by_source, resolve_source_id, work_to_raw_paper
from app.collectors.s2 import fetch_bulk_raw_papers
from app.collectors.publisher_toc import fetch_official_inventory
from app.collectors.editions import joint_edition, publication_schedule
from app.collectors.crossref import fetch_configured_inventory
from app.services.publisher_metadata import apply_items
from app.services.publisher_import import apply_records
from app.config import settings
from app.models import CrawlLog, CrawlState, Paper, Venue, utcnow_iso
from app.ratelimit import AsyncTokenBucket
from app.services.enrichment import enrich_papers
from app.services.paper_store import upsert_paper as upsert_paper
from app.services.tagging import apply_tagging, load_rules, load_thresholds, load_venue_rules

log = logging.getLogger("lithub.pipeline")
BATCH_SIZE = 100


class CrawlRun:
    def __init__(self):
        self.running = False
        self.run_id = None
        self.current = None
        self.progress = None
        self.last_error = None


class CrawlPipeline:
    def __init__(self, session_factory, on_complete=None):
        self.session_factory = session_factory
        self.on_complete = on_complete
        self.status = CrawlRun()
        self._task = None
        self._closing = False
        self._stopping = False
        self._openalex_paused_until = 0.0
        self._s2_paused_until = 0.0
        self._crossref_paused_until = 0.0
        self._crossref_inventory_cache = {}
        self._limiters = {}
        self._collection_issue = None
        self._ingest_conflicts = False
        self._active_session = None

    def _start(self, factory: Callable, *, run_id: str | None = None) -> bool:
        if self.status.running or self._closing:
            return False
        run_id = run_id or "c-" + uuid.uuid4().hex[:12]
        self._crossref_inventory_cache.clear()
        self.status.running = True
        self.status.run_id = run_id
        self.status.current = None
        self.status.progress = None
        self.status.last_error = None
        self._task = asyncio.create_task(self._guard(factory), name=run_id)
        return True

    async def _guard(self, factory):
        try:
            await factory()
        except asyncio.CancelledError:
            self.status.last_error = "Task cancelled during shutdown"
            if self._active_session is not None:
                self._active_session.rollback()
            self._mark_interrupted()
            raise
        except Exception as exc:
            self.status.last_error = type(exc).__name__
            log.exception("Background task failed")
            self._mark_interrupted()
        else:
            if self.on_complete is not None:
                try:
                    await self.on_complete()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.error("Collection completed, but snapshot update failed; see local sync status")
        finally:
            self.status.running = False
            self.status.current = None
            self.status.progress = None
            self._active_session = None
            self._crossref_inventory_cache.clear()

    def _mark_interrupted(self):
        try:
            with self.session_factory() as session:
                logs = session.query(CrawlLog).filter(CrawlLog.run_id.in_((self.status.run_id, self.status.run_id + "-history", self.status.run_id + "-recent")), CrawlLog.status == "running").all()
                for row in logs:
                    row.status = "failed"
                    row.error = "Interrupted before completion"
                    row.finished_at = utcnow_iso()
                session.commit()
        except Exception:
            log.exception("Could not record interrupted task")

    async def wait_idle(self):
        if self._task:
            await asyncio.shield(self._task)

    async def shutdown(self):
        self._closing = True
        self._stopping = True
        if self._task and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self.status.running = False
        self.status.current = None
        self.status.progress = None

    async def _db_call(self, function, *args):
        # Cancellation must not close a Session while its worker still owns it.
        task = asyncio.create_task(asyncio.to_thread(function, *args))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            await asyncio.gather(task, return_exceptions=True)
            raise

    async def submit_startup(self, years):
        years = sorted(set(years))
        if not years or len(years) > 30 or any(type(year) is not int or not 2000 <= year <= 2100 for year in years):
            raise ValueError("Startup collection requires 1–30 valid years")
        run_id = "s-" + uuid.uuid4().hex[:12]
        return self._start(lambda: self._run_startup(years, run_id), run_id=run_id)

    async def _run_startup(self, years, run_id):
        recent_from = datetime.now(timezone.utc).year - 1
        historical = [year for year in years if year < recent_from]
        recent = [year for year in years if year >= recent_from]
        if historical:
            await self._run("backfill", years=historical, run_id=run_id + "-history")
        if recent and not self._stopping:
            await self._run("weekly", years=recent, run_id=run_id + "-recent")

    async def submit_weekly(self, run_id=None):
        run_id = run_id or "c-" + uuid.uuid4().hex[:12]
        return self._start(lambda: self._run("weekly", run_id=run_id), run_id=run_id)

    async def resume_weekly(self, run_id, years):
        """Resume an abandoned weekly run under the maintenance caller's exclusive lock."""
        if self.status.running or self._closing:
            return False
        years = sorted(set(years))
        if not years or len(years) > 30 or any(type(year) is not int or not 2000 <= year <= 2100 for year in years):
            raise ValueError("Original weekly collection years are required")
        with self.session_factory() as session:
            runs = session.query(CrawlLog).filter(CrawlLog.run_id == run_id, CrawlLog.venue_id.is_(None)).all()
            if len(runs) != 1 or runs[0].task_type != 'weekly' or runs[0].status != 'running' or runs[0].finished_at:
                raise ValueError("Expected one unfinished weekly run")
            if session.query(CrawlLog.id).filter(CrawlLog.status == 'running', CrawlLog.run_id != run_id).first():
                raise ValueError("A different collection still has running logs")
            records = session.query(CrawlLog).filter(CrawlLog.run_id == run_id, CrawlLog.venue_id.isnot(None)).all()
            units = {(row.venue_id, row.year): row for row in records}
            active_venues = {venue_id for venue_id, in session.query(Venue.id).filter(Venue.active == 1, Venue.ccf_level.in_(("A", "B")))}
            if len(units) != len(records) or any(row.year not in years or row.venue_id not in active_venues
                    or row.task_type != 'weekly' or (row.status == 'running') != (row.finished_at is None) for row in records):
                raise ValueError("Stored weekly units disagree with the original scope or have ambiguous progress")
            session.expunge_all()
        return self._start(lambda: self._run("weekly", years, run_id, previous_run=runs[0], previous_units=units), run_id=run_id)

    async def submit_backfill(self, years=None, run_id=None):
        run_id = run_id or "c-" + uuid.uuid4().hex[:12]
        return self._start(lambda: self._run("backfill", years=years or [2023, 2024, 2025], run_id=run_id), run_id=run_id)

    async def submit_reclassify(self, run_id=None):
        run_id = run_id or "r-" + uuid.uuid4().hex[:12]
        return self._start(lambda: self._maintenance("reclassify", run_id), run_id=run_id)

    async def submit_monthly_metrics(self):
        run_id = "m-" + uuid.uuid4().hex[:12]
        return self._start(lambda: self._maintenance("monthly", run_id), run_id=run_id)

    async def submit_links_backfill(self):
        from app.services.links_backfill import run_links_backfill
        run_id = "l-" + uuid.uuid4().hex[:12]
        return self._start(lambda: run_links_backfill(self.session_factory), run_id=run_id)

    async def _probe(self):
        async with make_client() as client:
            return await probe_dblp(client, settings.dblp_base_url)

    def _limiter(self, name, rate):
        if name not in self._limiters:
            self._limiters[name] = AsyncTokenBucket(rate)
        return self._limiters[name]

    async def _collect_unit_async(self, session: Session, venue: Venue, year: int, use_dblp: bool):
        self._collection_issue = None
        self._ingest_conflicts = False
        schedule = publication_schedule(venue.abbr, year)
        edition = joint_edition(venue.abbr, year)
        if edition:
            self._collection_issue = edition["note"]
            return [], True  # Explicit alias, never a completed independent inventory.
        if schedule["status"] != "scheduled":
            self._collection_issue = schedule["reason"]
            return [], True  # No independent proceedings inventory exists for this unit.
        papers = []
        failures = []
        # A secondary index can be exhausted while omitting publisher papers.
        # Prefer the publisher and never checkpoint a DBLP-only unit as complete.
        try:
            async with make_client() as client:
                official = await fetch_official_inventory(client, self._limiter("publisher", 1), venue, year)
            if official:
                scoped = sorted({raw.extra.get("inventory_scope") for raw in official if raw.extra.get("inventory_scope")})
                if scoped:
                    self._collection_issue = "Verified scoped catalogue only: " + ", ".join(scoped) + "; other main-proceedings tracks remain unverified"
                return official, bool(scoped)
            failures.append("Official publisher:no complete inventory available")
        except (httpx.HTTPError, ValueError) as exc:
            failures.append("Official publisher:" + type(exc).__name__)
        if use_dblp and venue.type == "conf" and venue.dblp_toc_pattern:
            try:
                async with make_client() as client:
                    indexed = await fetch_toc(client, self._limiter("dblp", settings.dblp_rps), settings.dblp_base_url, toc_key_for(venue.dblp_stream, venue.dblp_toc_pattern, year))
                papers.extend(indexed)
                failures.append("DBLP index exhausted; official publication inventory unverified" if indexed else "DBLP:empty")
            except (httpx.HTTPError, ValueError) as exc:
                failures.append("DBLP:" + type(exc).__name__)
        if time.monotonic() >= self._crossref_paused_until:
            try:
                async with make_client() as client:
                    publisher = await fetch_configured_inventory(client, venue, year, cache=self._crossref_inventory_cache)
                papers.extend(publisher)
                if publisher:
                    failures.append("Crossref DOI inventory enumerated; full official coverage unverified")
            except (httpx.HTTPError, ValueError) as exc:
                failures.append("Crossref:" + type(exc).__name__)
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                    self._crossref_paused_until = time.monotonic() + 900
        else:
            failures.append("Crossref:paused after rate limit")
        source = venue.openalex_source_id or venue.issn
        openalex_complete = False
        if time.monotonic() >= self._openalex_paused_until:
            try:
                async with make_client() as client:
                    limiter = self._limiter("openalex", settings.openalex_rps)
                    if not source:
                        source = await resolve_source_id(client, limiter, venue.name, settings.contact_email)
                        if source:
                            venue.openalex_source_id = source
                            session.commit()
                    if source:
                        works = await fetch_works_by_source(client, limiter, settings.contact_email, source, [year])
                        openalex_complete = True
                        for work in works:
                            _, raw = work_to_raw_paper(work, "https://dblp.org/db/" + venue.dblp_stream + "/" if venue.dblp_stream else "https://portal.issn.org/resource/ISSN/" + (venue.issn or ""), source_id=source)
                            if raw:
                                papers.append(raw)
                    else:
                        failures.append("OpenAlex:no source mapping")
            except OpenAlexBudgetExhausted:
                self._openalex_paused_until = time.monotonic() + 3600
                failures.append("OpenAlex:budget or rate limited")
            except (httpx.HTTPError, ValueError) as exc:
                failures.append("OpenAlex:" + type(exc).__name__)
        else:
            failures.append("OpenAlex:paused")

        # When DBLP is unavailable or empty, conferences must perform an
        # unfiltered S2 venue/year inventory. Topic queries are only additional
        # recall probes inside fetch_bulk_raw_papers; they are never the
        # coverage checkpoint.
        s2_complete = False
        if venue.type == "conf" and venue.s2_venue and time.monotonic() >= self._s2_paused_until:
            try:
                s2_papers = await fetch_bulk_raw_papers(
                    venue, year, [], settings.s2_api_key, settings.s2_rps
                )
                papers.extend(s2_papers)
                s2_complete = True
            except Exception as exc:
                failures.append("Semantic Scholar:" + type(exc).__name__)
                from app.collectors.s2 import S2RateLimited
                if isinstance(exc, (S2RateLimited, httpx.TransportError)):
                    self._s2_paused_until = time.monotonic() + 900
        elif venue.type == "conf" and venue.s2_venue:
            failures.append("Semantic Scholar:paused after rate limit or transport failure")
        # Enumerating a secondary index is not proof of an entire official
        # proceedings. S2 can index the preprint year and omit accepted papers.
        # Keep fallback units retryable until official TOC evidence is available.
        if openalex_complete:
            failures.append("OpenAlex index exhausted; official publication inventory unverified")
        if s2_complete:
            failures.append("S2 inventory exhausted; official proceedings/year coverage unverified")
        self._collection_issue = "; ".join(failures) or "No records; coverage unverified"
        return papers, True

    def _ingest_batch_sync(self, session, raw_batch, venue, unit_year):
        papers, created, updated, cache = [], 0, 0, {}
        if raw_batch and all(raw.extra.get("provenance") == "publisher_toc" for raw in raw_batch):
            valid = [raw for raw in raw_batch if raw.year == unit_year and not is_noise_title(normalize_title(raw.title))]
            result = apply_records(session, valid, venue)
            if result["conflicts"]:
                self._ingest_conflicts = True
                self._collection_issue = "Publisher identities require review; no complete checkpoint written"
            keys = [raw.extra["publisher_key"] for raw in valid]
            papers = session.query(Paper).filter(Paper.publisher_key.in_(keys)).all()
            return papers, result["counts"].get("new", 0), result["counts"].get("updated", 0)
        publisher_items = [raw.extra["crossref_item"] for raw in raw_batch if raw.extra.get("crossref_item")]
        if publisher_items:
            result = apply_items(session, publisher_items, [unit_year])
            created += result["counts"].get("new", 0)
            updated += result["counts"].get("updated", 0)
            if result["conflicts"]:
                self._ingest_conflicts = True
                self._collection_issue = "Publisher DOI identities require review; unit remains partial"
            dois = [raw.doi for raw in raw_batch if raw.extra.get("crossref_item")]
            papers.extend(session.query(Paper).filter(Paper.doi.in_(dois), Paper.venue_id == venue.id).all())
        for raw in raw_batch:
            if raw.extra.get("crossref_item"):
                continue
            if not 2000 <= raw.year <= 2100 or (raw.year != unit_year):
                continue
            if is_noise_title(normalize_title(raw.title)):
                continue
            try:
                with session.begin_nested():
                    paper, new = upsert_paper(session, raw, venue, author_cache=cache)
            except ValueError as exc:
                self._ingest_conflicts = True
                self._collection_issue = 'Some publication identities require review; remaining records were still ingested'
                log.warning('Skipped conflicting metadata in %s/%s: %s', venue.abbr, unit_year, exc)
                continue
            created += int(new)
            updated += int(not new)
            papers.append(paper)
        session.commit()
        return papers, created, updated

    def _ingest_owned(self, raw_batch, venue_id, year):
        with self.session_factory() as session:
            venue = session.get(Venue, venue_id)
            papers, created, updated = self._ingest_batch_sync(session, raw_batch, venue, year)
            return [paper.id for paper in papers], created, updated

    def _tag_owned(self, paper_ids):
        with self.session_factory() as session:
            rules, thresholds = load_rules(session), load_thresholds(session)
            venue_rules = load_venue_rules(session)
            for paper in session.query(Paper).filter(Paper.id.in_(paper_ids)).all():
                apply_tagging(session, paper.id, paper.title, paper.abstract, rules, thresholds, paper.venue_id, venue_rules)
            session.commit()

    async def _run(self, task_type, years=None, run_id=None, *, previous_run=None, previous_units=None):
        session = self.session_factory()
        self._active_session = session
        run = previous_run or CrawlLog(run_id=run_id, task_type=task_type, status="running", started_at=utcnow_iso())
        previous_units = previous_units or {}
        new_count = sum(row.papers_new for row in previous_units.values())
        updated_count = sum(row.papers_updated for row in previous_units.values())
        successes = sum(row.status == 'success' for row in previous_units.values())
        partials = sum(row.status == 'partial' for row in previous_units.values())
        failures = sum(row.status == 'failed' for row in previous_units.values())
        try:
            session.add(run)
            session.commit()
            probe = await self._probe()
            run.error = probe.reason
            session.commit()
            years = sorted(set(settings.weekly_years if years is None else years))
            venues = session.query(Venue).filter(Venue.active == 1, Venue.ccf_level.in_(("A", "B"))).all()
            completed = 0
            total = len(venues) * len(years)
            for venue in venues:
                for year in years:
                    key = f"{task_type}:{venue.dblp_stream or 'venue-' + str(venue.id)}:{year}"
                    unit = previous_units.get((venue.id, year))
                    checkpoint = task_type == 'backfill' and session.query(CrawlState).filter(CrawlState.scope_key == key, CrawlState.cursor == "complete-v6").first()
                    if checkpoint or (unit and unit.status != 'running'):
                        completed += 1
                        self.status.progress = f"{completed}/{total}"
                        continue
                    unit = unit or CrawlLog(run_id=run_id, task_type=task_type, venue_id=venue.id, year=year, status="running", started_at=utcnow_iso())
                    session.add(unit)
                    session.commit()
                    self.status.current = f"{venue.abbr}/{year}"
                    self.status.progress = f"{completed}/{total}"
                    try:
                        raws, incomplete = await self._collect_unit_async(session, venue, year, probe.ok)
                        for start in range(0, len(raws), BATCH_SIZE):
                            ids, new, updated = await self._db_call(self._ingest_owned, raws[start:start + BATCH_SIZE], venue.id, year)
                            unit.papers_new += new
                            unit.papers_updated += updated
                            new_count += new
                            updated_count += updated
                            session.commit()
                            async with make_client() as client:
                                with self.session_factory() as enrichment_session:
                                    papers = enrichment_session.query(Paper).filter(Paper.id.in_(ids)).all()
                                    enrichment = await enrich_papers(enrichment_session, papers, client)
                                    if enrichment and enrichment.get("failed"):
                                        incomplete = True
                            await self._db_call(self._tag_owned, ids)
                        incomplete = incomplete or getattr(self, "_ingest_conflicts", False)
                        unit.status = "partial" if incomplete or not raws else "success"
                        unit.error = self._collection_issue if incomplete else None
                        if unit.status == "success":
                            state = session.query(CrawlState).filter(CrawlState.scope_key == key).one_or_none()
                            if state is None:
                                session.add(CrawlState(scope_key=key, cursor="complete-v6"))
                            else:
                                state.cursor = "complete-v6"
                            successes += 1
                        else:
                            partials += 1
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        session.rollback()
                        unit.status = "failed"
                        unit.error = type(exc).__name__ + ": collection failed; see local logs"
                        failures += 1
                        log.exception("Collection unit failed: %s/%s", venue.abbr, year)
                    unit.finished_at = utcnow_iso()
                    session.add(unit)
                    session.commit()
                    completed += 1
                    self.status.progress = f"{completed}/{total}"
            run.status = "failed" if failures and not successes and not partials else "partial" if failures or partials else "success"
            run.error = f"complete={successes}; partial={partials}; failed={failures}; {probe.reason}"
        except asyncio.CancelledError:
            session.rollback()
            run.status = "failed"
            run.error = "Interrupted during shutdown; unfinished units will be retried"
            for row in session.query(CrawlLog).filter(CrawlLog.run_id == run_id, CrawlLog.status == "running").all():
                row.status = "failed"
                row.error = run.error
                row.finished_at = utcnow_iso()
            raise
        except Exception as exc:
            session.rollback()
            run.status = "failed"
            run.error = type(exc).__name__ + ": run failed"
            self.status.last_error = run.error
            log.exception("Collection run failed")
        finally:
            try:
                run.papers_new, run.papers_updated = new_count, updated_count
                run.finished_at = utcnow_iso()
                session.add(run)
                session.commit()
            finally:
                session.close()
                self._active_session = None
        await self._maybe_alert()

    async def _maintenance(self, task_type, run_id):
        with self.session_factory() as session:
            run = CrawlLog(run_id=run_id, task_type=task_type, status="running", started_at=utcnow_iso())
            session.add(run)
            session.commit()
            last_id, count, errors = 0, 0, 0
            try:
                while True:
                    ids = [value for (value,) in session.query(Paper.id).filter(Paper.id > last_id).order_by(Paper.id).limit(BATCH_SIZE).all()]
                    if not ids:
                        break
                    if task_type == "reclassify":
                        await self._db_call(self._tag_owned, ids)
                    else:
                        async with make_client() as client:
                            rows = session.query(Paper).filter(Paper.id.in_(ids)).all()
                            result = await enrich_papers(session, rows, client)
                            errors += (result or {}).get("failed", 0)
                        await self._db_call(self._tag_owned, ids)
                    count += len(ids)
                    last_id = ids[-1]
                    self.status.progress = str(count)
                run.status = "partial" if errors else "success"
            except asyncio.CancelledError:
                session.rollback()
                run.status = "failed"
                run.error = "Interrupted during shutdown"
                raise
            except Exception:
                session.rollback()
                run.status = "failed"
                run.error = "Maintenance failed; see local logs"
                log.exception("Maintenance failed")
            finally:
                run.papers_updated = count
                run.finished_at = utcnow_iso()
                session.add(run)
                session.commit()

    async def _maybe_alert(self):
        if not all((settings.smtp_host, settings.alert_email, settings.smtp_user, settings.smtp_pass)):
            return
        with self.session_factory() as session:
            runs = session.query(CrawlLog).filter(CrawlLog.task_type == "weekly", CrawlLog.venue_id.is_(None)).order_by(CrawlLog.id.desc()).limit(3).all()
            should_alert = len(runs) == 3 and all(run.status == "failed" for run in runs)
        if should_alert:
            def send():
                message = EmailMessage()
                message["From"], message["To"] = settings.smtp_user, settings.alert_email
                message["Subject"] = "[LitHub Pavilion] 采集连续失败 3 次"
                message.set_content("请检查本地采集日志与来源可达性。")
                with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
                    smtp.login(settings.smtp_user, settings.smtp_pass)
                    smtp.send_message(message)
            try:
                await asyncio.to_thread(send)
            except Exception:
                log.exception("Alert delivery failed")
