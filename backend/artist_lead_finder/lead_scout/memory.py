"""Scout memory in the application database: processed items, cooldowns, cursor."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..models import (
    BrowserQueue,
    ScoutProcessedPost,
    ScoutProcessedProfile,
    ScoutRun,
    ScoutSource,
    ScoutState,
    SearchJob,
    utcnow,
)


def aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def processed_profile(session, username: str) -> ScoutProcessedProfile | None:
    return session.get(ScoutProcessedProfile, username)


def mark_profile(
    session,
    username: str,
    source: str,
    method: str,
    result: str,
    reason=None,
    *,
    instagram_user_id: str | None = None,
    category: str | None = None,
    confidence: int | None = None,
) -> None:
    """Processed profile record, written for leads (result "lead") and skips alike."""
    row = session.get(ScoutProcessedProfile, username) or ScoutProcessedProfile(username=username)
    row.source_username, row.method, row.result, row.reason = source, method, result, reason
    row.instagram_user_id = instagram_user_id or row.instagram_user_id
    row.category, row.confidence = category, confidence
    row.processed_at = utcnow()
    session.add(row)


def queued_elsewhere(session, job_id: int) -> set[str]:
    """Profile URLs queued by other runs that are still in progress."""
    queued = set()
    for run, queue, job in session.execute(
        select(ScoutRun, BrowserQueue, SearchJob)
        .join(BrowserQueue, BrowserQueue.job_id == ScoutRun.job_id)
        .join(SearchJob, SearchJob.id == ScoutRun.job_id)
        .where(ScoutRun.job_id != job_id, SearchJob.status.in_(["running", "paused"]))
        .where(SearchJob.stage != "interrupted")
    ):
        queued.update(t["url"] for t in run.tasks[queue.cursor :] if t["kind"] == "profile")
    return queued


def post_key(kind: str, source: str, shortcode: str) -> str:
    """Tagged posts get their own namespace so they never collide with source posts."""
    return f"tagged:{source}:{shortcode}" if kind == "tagged_post" else shortcode


def processed_post(session, post_id: str) -> bool:
    row = session.get(ScoutProcessedPost, post_id)
    return row is not None and row.status != "failed"


def mark_post(
    session, post_id: str, source: str, kind: str, status="processed", error=None
) -> None:
    """Record a publication outcome; failures keep counting attempts instead of finishing it."""
    row = session.get(ScoutProcessedPost, post_id)
    if row is None:
        row = ScoutProcessedPost(post_id=post_id, source_username=source, kind=kind, attempts=0)
        session.add(row)
    elif row.status != "failed" and status == "failed":
        return  # Never downgrade a finished publication.
    row.status = status
    row.attempts = (row.attempts or 0) + 1
    row.last_error = str(error)[:200] if error else None
    row.processed_at = utcnow()


def skip_list(session, source: str, kind: str, max_failures: int, limit: int = 2000) -> list[str]:
    """Shortcodes a grid of `source` must not return again (one query per page step)."""
    rows = session.scalars(
        select(ScoutProcessedPost)
        .where(ScoutProcessedPost.source_username == source, ScoutProcessedPost.kind == kind)
        .order_by(ScoutProcessedPost.processed_at.desc())
        .limit(limit)
    )
    return [
        row.post_id.split(":")[-1]
        for row in rows
        if row.status != "failed" or (row.attempts or 0) >= max_failures
    ]


def in_cooldown(source: ScoutSource, hours: int, now: datetime | None = None) -> bool:
    until = cooldown_until(source, hours)
    return until is not None and until > (now or utcnow())


def cooldown_until(source: ScoutSource, hours: int) -> datetime | None:
    last = aware(source.last_scanned_at)
    return last + timedelta(hours=hours) if last is not None and hours else None


def state_get(session, key: str, default=None):
    row = session.get(ScoutState, key)
    return row.value if row else default


def state_set(session, key: str, value) -> None:
    row = session.get(ScoutState, key) or ScoutState(key=key)
    row.value = value
    session.add(row)


def enabled_sources(session) -> list[ScoutSource]:
    return list(
        session.scalars(
            select(ScoutSource)
            .where(ScoutSource.enabled)
            .order_by(ScoutSource.added_at, ScoutSource.url)
        )
    )


def rewind_cursor(session, picked: list[str], done: list[str]) -> None:
    """A run that stopped early continues from its first unfinished source next time.

    pick_sources moves the cursor past the whole batch when a run starts; after a stop,
    cancel or crash the cursor goes back to the first picked source not scanned to the
    end, so A B C | D E stopped after C starts the next run at D.
    """
    unfinished = [url for url in picked if url not in done]
    urls = [source.url for source in enabled_sources(session)]
    if unfinished and unfinished[0] in urls:
        state_set(session, "source_cursor", urls.index(unfinished[0]))


def reserved_sources(session, *, except_job: int | None = None) -> set[str]:
    """The unfinished sources of queues that can still run."""
    query = (
        select(ScoutRun.stats)
        .join(BrowserQueue, BrowserQueue.job_id == ScoutRun.job_id)
        .join(SearchJob, SearchJob.id == ScoutRun.job_id)
        .where(
            SearchJob.status.in_(("running", "paused")),
            SearchJob.stage != "interrupted",
        )
    )
    if except_job is not None:
        query = query.where(ScoutRun.job_id != except_job)
    reserved = set()
    for stats in session.scalars(query):
        stats = stats or {}
        reserved.update(set(stats.get("sources") or []) - set(stats.get("sources_done") or []))
    return reserved


def release_orphaned_sources(session, reserved=None) -> None:
    """Repair queued/scanning sources left behind by a run that can no longer use them."""
    candidates = list(
        session.scalars(select(ScoutSource).where(ScoutSource.status.in_(("queued", "scanning"))))
    )
    if not candidates:
        return
    if reserved is None:
        reserved = reserved_sources(session)
    for source in candidates:
        if source.url not in reserved:
            source.status = "stopped"


def source_availability(
    source: ScoutSource, reserved: set[str], cooldown_hours: int, now: datetime
) -> str:
    if not source.enabled:
        return "disabled"
    if source.status == "rate_limited":
        return "rate_limited"
    if source.url in reserved:
        return "busy"
    if in_cooldown(source, cooldown_hours, now):
        return "cooldown"
    return "ready"


def pick_sources(
    session,
    batch: int,
    cooldown_hours: int,
    skip_recent: bool,
    rotate: bool = True,
    exclude: frozenset[str] | set[str] = frozenset(),
    *,
    reserved: set[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Next `batch` enabled sources after the stored cursor, skipping ones in cooldown and
    ones another run is reading. `exclude`: sources the asking run already has.

    Returns (picked urls, skipped-in-cooldown urls). The cursor advances past the
    last picked source, so consecutive runs cycle A B, C D, E F, A B...
    Without `rotate` every run starts from the top of the list.
    """
    if reserved is None:
        reserved = reserved_sources(session)
    release_orphaned_sources(session, reserved)
    sources = enabled_sources(session)
    if not sources:
        return [], []
    cursor = int(state_get(session, "source_cursor", 0) or 0) % len(sources) if rotate else 0
    picked, cooling, last_index = [], [], None
    hours = cooldown_hours if skip_recent else 0
    now = utcnow()
    for step in range(len(sources)):
        index = (cursor + step) % len(sources)
        source = sources[index]
        availability = source_availability(source, reserved, hours, now)
        if availability == "cooldown":
            cooling.append(source.url)
        if source.url in exclude or availability != "ready":
            continue
        picked.append(source.url)
        last_index = index
        if len(picked) >= batch:
            break
    if rotate and last_index is not None:
        state_set(session, "source_cursor", (last_index + 1) % len(sources))
    return picked, cooling
