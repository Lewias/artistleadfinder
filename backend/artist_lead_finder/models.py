"""Persistence only. No provider, analysis or scoring logic."""

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class SearchJob(Base):
    __tablename__ = "search_jobs"
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','paused','completed','failed','cancelled')"),
        CheckConstraint("min_followers >= 0 AND max_followers >= min_followers"),
        CheckConstraint("minimum_score BETWEEN 0 AND 100"),
        CheckConstraint("target_leads > 0"),
        Index("ix_jobs_status_created", "status", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    seed_accounts: Mapped[list[str]] = mapped_column(JSON, default=list)
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    hashtags: Mapped[list[str]] = mapped_column(JSON, default=list)
    genres: Mapped[list[str]] = mapped_column(JSON, default=list)
    min_followers: Mapped[int] = mapped_column(default=1000)
    max_followers: Mapped[int] = mapped_column(default=50000)
    activity_days: Mapped[int] = mapped_column(default=30)
    minimum_score: Mapped[int] = mapped_column(default=70)
    target_leads: Mapped[int] = mapped_column(default=500)
    candidates_found: Mapped[int] = mapped_column(default=0)
    profiles_analyzed: Mapped[int] = mapped_column(default=0)
    artists_detected: Mapped[int] = mapped_column(default=0)
    qualified_leads: Mapped[int] = mapped_column(default=0)
    stage: Mapped[str] = mapped_column(String(80), default="queued")
    errors: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    # «Очистить историю» hides finished searches; their leads stay in the database.
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (
        UniqueConstraint("platform", "platform_user_id", name="uq_lead_platform_id"),
        UniqueConstraint("platform", "username", name="uq_lead_platform_username"),
        CheckConstraint("followers >= 0 AND following >= 0"),
        CheckConstraint("lead_score BETWEEN 0 AND 100"),
        CheckConstraint("artist_probability BETWEEN 0 AND 1"),
        CheckConstraint("status IN ('new','reviewed','qualified','rejected','contacted')"),
        Index("ix_leads_score", "lead_score", "id"),
        Index("ix_leads_followers", "followers", "id"),
        Index("ix_leads_activity", "last_activity_at", "id"),
        Index("ix_leads_created", "created_at", "id"),
        Index("ix_leads_genre_status", "primary_genre", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    platform: Mapped[str] = mapped_column(String(40))
    platform_user_id: Mapped[str | None] = mapped_column(String(160))
    username: Mapped[str] = mapped_column(String(160))
    display_name: Mapped[str] = mapped_column(String(240), default="")
    profile_url: Mapped[str] = mapped_column(String(2048), default="")
    avatar_url: Mapped[str] = mapped_column(String(2048), default="")
    bio: Mapped[str] = mapped_column(String(10000), default="")
    followers: Mapped[int] = mapped_column(default=0)
    following: Mapped[int] = mapped_column(default=0)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    is_private: Mapped[bool] = mapped_column(Boolean, default=False)
    external_url: Mapped[str] = mapped_column(String(2048), default="")
    artist_probability: Mapped[float] = mapped_column(default=0)
    primary_genre: Mapped[str | None] = mapped_column(String(80))
    genres: Mapped[list[str]] = mapped_column(JSON, default=list)
    last_activity_at: Mapped[datetime | None]
    lead_score: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(20), default="new")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    # Schema 10: never message this lead; outreach contact bookkeeping.
    do_not_contact: Mapped[bool] = mapped_column(Boolean, default=False)
    last_contacted_at: Mapped[datetime | None]


class LeadSource(Base):
    __tablename__ = "lead_sources"
    __table_args__ = (
        UniqueConstraint(
            "lead_id",
            "search_job_id",
            "source_provider",
            "source_type",
            "source_value",
            name="uq_source_provenance",
        ),
        Index("ix_sources_job_lead", "search_job_id", "lead_id"),
        Index("ix_sources_lead", "lead_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    search_job_id: Mapped[int] = mapped_column(ForeignKey("search_jobs.id", ondelete="RESTRICT"))
    source_provider: Mapped[str] = mapped_column(String(80))
    source_type: Mapped[str] = mapped_column(String(30))
    source_value: Mapped[str] = mapped_column(String(240))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class LeadAnalysis(Base):
    __tablename__ = "lead_analysis"
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), primary_key=True
    )
    schema_version: Mapped[int] = mapped_column(default=1)
    classifier: Mapped[str] = mapped_column(String(80), default="rule_based")
    is_artist: Mapped[bool] = mapped_column(Boolean)
    confidence: Mapped[float]
    primary_genre: Mapped[str | None] = mapped_column(String(80))
    genres: Mapped[list[str]] = mapped_column(JSON, default=list)
    signals: Mapped[list[str]] = mapped_column(JSON, default=list)
    extracted_signals: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    analyzed_at: Mapped[datetime] = mapped_column(default=utcnow)


class LeadScoreBreakdown(Base):
    __tablename__ = "lead_score_breakdowns"
    __table_args__ = (UniqueConstraint("lead_id", "rule"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    rule: Mapped[str] = mapped_column(String(80))
    points: Mapped[int]
    reason: Mapped[str] = mapped_column(String(240))
    weights_version: Mapped[int] = mapped_column(default=1)
    scored_at: Mapped[datetime] = mapped_column(default=utcnow)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class BrowserQueue(Base):
    __tablename__ = "browser_queues"
    job_id: Mapped[int] = mapped_column(ForeignKey("search_jobs.id"), primary_key=True)
    profile_id: Mapped[str] = mapped_column(String(32))
    urls: Mapped[list[str]] = mapped_column(JSON)
    cursor: Mapped[int] = mapped_column(default=0)
    weights: Mapped[dict[str, Any]] = mapped_column(JSON)
    last_error: Mapped[str | None]


class ProviderHealth(Base):
    __tablename__ = "provider_health"
    provider: Mapped[str] = mapped_column(String(80), primary_key=True)
    status: Mapped[str] = mapped_column(String(40), default="Unavailable")
    last_request_at: Mapped[datetime | None]
    last_success_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(String(1000))
    official_rate_limit: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class SchemaMigration(Base):
    __tablename__ = "schema_migrations"
    version: Mapped[int] = mapped_column(primary_key=True)
    applied_at: Mapped[datetime] = mapped_column(default=utcnow)


class ScoutSource(Base):
    __tablename__ = "scout_sources"
    url: Mapped[str] = mapped_column(String(240), primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    # Schema 5: scan bookkeeping shown in the Lead Scout source table.
    last_scanned_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(40), default="new")
    leads_found: Mapped[int] = mapped_column(default=0)
    added_at: Mapped[datetime] = mapped_column(default=utcnow)
    # Schema 9: totals over all runs, shown in the source table.
    candidates_found: Mapped[int] = mapped_column(default=0)
    profiles_resolved: Mapped[int] = mapped_column(default=0)
    profiles_skipped: Mapped[int] = mapped_column(default=0)
    errors_count: Mapped[int] = mapped_column(default=0)
    # Schema 25: a source the scout added by itself: the category of the profile
    # ("producer", "media", "artist") and the source it was found on (username).
    found_as: Mapped[str | None] = mapped_column(String(20))
    found_via: Mapped[str | None] = mapped_column(String(80))


class ScoutRun(Base):
    __tablename__ = "scout_runs"
    job_id: Mapped[int] = mapped_column(ForeignKey("search_jobs.id"), primary_key=True)
    tasks: Mapped[list[dict]] = mapped_column(JSON)
    observations: Mapped[dict] = mapped_column(JSON, default=dict)
    notices: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Schema 4: publications read from the source grid but not queued yet.
    backlog: Mapped[list[dict]] = mapped_column(JSON, default=list)
    found: Mapped[int] = mapped_column(default=0)
    # Schema 5: progress counters, current source/profile and finished sources.
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    # Schema 9: run history order; status and finish time live in search_jobs.
    started_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)


class ScoutProcessedProfile(Base):
    """Every candidate the scout has decided on, so later runs do not repeat it."""

    __tablename__ = "scout_processed_profiles"
    username: Mapped[str] = mapped_column(String(40), primary_key=True)
    source_username: Mapped[str] = mapped_column(String(40))
    method: Mapped[str] = mapped_column(String(20))
    result: Mapped[str] = mapped_column(String(20))
    # Skip reason; DUPLICATE_LEAD for a lead that was found again.
    reason: Mapped[str | None] = mapped_column(String(40))
    processed_at: Mapped[datetime] = mapped_column(default=utcnow)
    # Schema 9: identity and classification at decision time.
    instagram_user_id: Mapped[str | None] = mapped_column(String(40))
    category: Mapped[str | None] = mapped_column(String(20))
    confidence: Mapped[int | None]


class ScoutProcessedPost(Base):
    """Publication memory. Keys: shortcode (source posts), tagged:<source>:<shortcode>."""

    __tablename__ = "scout_processed_posts"
    post_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    source_username: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20))
    processed_at: Mapped[datetime] = mapped_column(default=utcnow)
    # Schema 6: processed | unavailable | failed, with retry bookkeeping.
    status: Mapped[str] = mapped_column(String(20), default="processed")
    attempts: Mapped[int] = mapped_column(default=1)
    last_error: Mapped[str | None] = mapped_column(String(200))


class ScoutAIClassification(Base):
    """Schema 8: AI answers keyed by a hash of the classified profile fields; answers of
    another classifier version are ignored."""

    __tablename__ = "scout_ai_classifications"
    profile_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(40), index=True)
    category: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[int]
    model: Mapped[str] = mapped_column(String(120))
    classifier_version: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class ScoutPendingAIJob(Base):
    """Schema 8: AI classifications that failed transiently, retried with backoff."""

    __tablename__ = "scout_pending_ai_jobs"
    profile_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(40))
    # Classifier input (public profile fields) and the caller's context (scout task).
    profile: Mapped[dict] = mapped_column(JSON)
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    attempt_count: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(String(200))
    retry_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class ScoutProfileCache(Base):
    """Schema 7: resolved Instagram profiles, reused within the configured TTL."""

    __tablename__ = "scout_profile_cache"
    username: Mapped[str] = mapped_column(String(40), primary_key=True)
    profile: Mapped[dict] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(10))
    resolved_at: Mapped[datetime] = mapped_column(default=utcnow)


class ScoutState(Base):
    """Small scout bookkeeping values, such as the source rotation cursor."""

    __tablename__ = "scout_state"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


class ScoutEvent(Base):
    __tablename__ = "scout_events"
    __table_args__ = (Index("ix_scout_events_job", "job_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("search_jobs.id"))
    type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class LeadScoutProfile(Base):
    """Lead Scout details kept next to the CRM lead."""

    __tablename__ = "lead_scout_profiles"
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), primary_key=True
    )
    instagram_id: Mapped[str | None] = mapped_column(String(40))
    posts_count: Mapped[int | None]
    emails: Mapped[list[str]] = mapped_column(JSON, default=list)
    phones: Mapped[list[str]] = mapped_column(JSON, default=list)
    profile_type: Mapped[str] = mapped_column(String(20))
    profile_score: Mapped[int] = mapped_column(default=0)
    profile_confidence: Mapped[int] = mapped_column(default=0)
    profile_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    source_username: Mapped[str] = mapped_column(String(40))
    discovery_method: Mapped[str] = mapped_column(String(20))
    origin_url: Mapped[str | None] = mapped_column(String(2048))
    ai_model: Mapped[str | None] = mapped_column(String(120))
    ai_confidence: Mapped[int | None]
    # Schema 8: "local", "ai" or "local+ai".
    profile_decided_by: Mapped[str] = mapped_column(String(10), default="local")
    # Schema 9: remaining NormalizedInstagramProfile fields and both classifier opinions.
    category_name: Mapped[str | None] = mapped_column(String(120))
    is_business: Mapped[bool | None]
    bio_links: Mapped[list[str]] = mapped_column(JSON, default=list)
    local_category: Mapped[str | None] = mapped_column(String(20))
    local_confidence: Mapped[int | None]
    ai_category: Mapped[str | None] = mapped_column(String(20))
    origin_id: Mapped[str | None] = mapped_column(String(120))
    first_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow)


class ScoutLeadSource(Base):
    """Schema 9: every SMM source and method a lead was found through."""

    __tablename__ = "scout_lead_sources"
    __table_args__ = (
        UniqueConstraint("lead_id", "source_username", "discovery_method", name="uq_scout_source"),
        Index("ix_scout_lead_sources_lead", "lead_id"),
        Index("ix_scout_lead_sources_source", "source_username"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    source_username: Mapped[str] = mapped_column(String(40))
    discovery_method: Mapped[str] = mapped_column(String(20))
    origin_id: Mapped[str | None] = mapped_column(String(120))
    origin_url: Mapped[str | None] = mapped_column(String(2048))
    first_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    times_seen: Mapped[int] = mapped_column(default=1)


class ScoutDecision(Base):
    """Schema 9: Scout decision log for debugging; pruned with the events (30 days)."""

    __tablename__ = "scout_decisions"
    __table_args__ = (
        Index("ix_scout_decisions_job", "job_id", "id"),
        Index("ix_scout_decisions_created", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("search_jobs.id"))
    username: Mapped[str] = mapped_column(String(40))
    source_username: Mapped[str] = mapped_column(String(40))
    decision: Mapped[str] = mapped_column(String(20))  # lead_created | lead_updated | skipped
    skip_reason: Mapped[str | None] = mapped_column(String(40))
    details: Mapped[str | None] = mapped_column(String(300))
    category: Mapped[str | None] = mapped_column(String(20))
    confidence: Mapped[int | None]
    followers: Mapped[int | None]
    contacts_present: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class ScoutAccount(Base):
    """Per browser profile goal: how many suitable leads this account should find."""

    __tablename__ = "scout_accounts"
    profile_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    target: Mapped[int] = mapped_column(default=100)
    found: Mapped[int] = mapped_column(default=0)


class ScoutPost(Base):
    __tablename__ = "scout_posts"
    url: Mapped[str] = mapped_column(String(240), primary_key=True)
    source: Mapped[str] = mapped_column(String(240))
    caption: Mapped[str] = mapped_column(String(12000))
    published_at: Mapped[str | None] = mapped_column(String(80))
    mentions: Mapped[list[str]] = mapped_column(JSON)
    captured_at: Mapped[datetime] = mapped_column(default=utcnow)


class ScoutAssessment(Base):
    __tablename__ = "scout_assessments"
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), primary_key=True)
    eligible: Mapped[bool] = mapped_column(default=False)
    priority: Mapped[int] = mapped_column(default=0)
    details: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


# ---------- Outreach (schema 10) ----------


class OutreachTemplate(Base):
    __tablename__ = "outreach_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(4000))
    enabled: Mapped[bool] = mapped_column(default=True)
    # Schema 11: the internal template of the primary-outreach list; not listed as a template.
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class FollowUpSequence(Base):
    """A saved follow-up chain: [{delay_days, text}], 1–5 steps. Saving it sends nothing;
    a campaign takes a copy when it starts (schema 28), so later edits change only
    campaigns started after them."""

    __tablename__ = "outreach_followup_sequences"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    steps: Mapped[list[dict]] = mapped_column(JSON, default=list)
    enabled: Mapped[bool] = mapped_column(default=True)
    # Schema 28: bumped on every edit; a run keeps the version it was started from.
    version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(default=utcnow, onupdate=utcnow)


class OutreachCampaign(Base):
    __tablename__ = "outreach_campaigns"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','scheduled','running','paused','completed','cancelled','failed')"
        ),
        CheckConstraint("sender_strategy IN ('single','round_robin')"),
        Index("ix_outreach_campaigns_status", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(20), default="draft")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    # UTC; None starts on "Start Campaign".
    scheduled_at: Mapped[datetime | None]
    template_id: Mapped[int] = mapped_column(ForeignKey("outreach_templates.id"))
    followup_sequence_id: Mapped[int | None] = mapped_column(
        ForeignKey("outreach_followup_sequences.id")
    )
    sender_strategy: Mapped[str] = mapped_column(String(20), default="single")
    # Browser profile ids chosen as senders.
    sender_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Schema 11: message variants for queued recipients (else the template).
    message_variants: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Schema 28: the follow-up sequence as it was when the campaign started
    # ({sequence_id, version, name, steps}); empty without one.
    followup_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    total_recipients: Mapped[int] = mapped_column(default=0)
    queued_count: Mapped[int] = mapped_column(default=0)
    sent_count: Mapped[int] = mapped_column(default=0)
    skipped_count: Mapped[int] = mapped_column(default=0)
    failed_count: Mapped[int] = mapped_column(default=0)
    replied_count: Mapped[int] = mapped_column(default=0)


class CampaignRecipient(Base):
    __tablename__ = "campaign_recipients"
    __table_args__ = (
        UniqueConstraint("campaign_id", "lead_id", name="uq_campaign_recipient"),
        CheckConstraint(
            "status IN ('pending','queued','sending','sent','skipped','failed','cancelled')"
        ),
        Index("ix_campaign_recipients_status", "campaign_id", "status"),
        Index("ix_campaign_recipients_lead", "lead_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("outreach_campaigns.id", ondelete="CASCADE")
    )
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    username: Mapped[str] = mapped_column(String(160))
    sender_account_id: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    skip_reason: Mapped[str | None] = mapped_column(String(40))
    failure_reason: Mapped[str | None] = mapped_column(String(40))
    # Readable detail of a skip or failure (never a raw platform response).
    reason_details: Mapped[str | None] = mapped_column(String(300))
    queued_at: Mapped[datetime | None]
    sent_at: Mapped[datetime | None]
    failed_at: Mapped[datetime | None]
    replied_at: Mapped[datetime | None]
    # The browser may have sent the message but no result came back (crash, timeout):
    # never resent automatically; the user checks the Instagram thread.
    needs_review: Mapped[bool] = mapped_column(default=False)
    message_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id"))
    rendered_message: Mapped[str | None] = mapped_column(String(4000))


class OutboundMessageJob(Base):
    __tablename__ = "outbound_message_jobs"
    __table_args__ = (
        CheckConstraint("status IN ('pending','ready','sending','sent','failed','cancelled')"),
        Index("ix_outbound_jobs_due", "status", "scheduled_at"),
        Index("ix_outbound_jobs_sender", "sender_account_id", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("outreach_campaigns.id", ondelete="CASCADE")
    )
    recipient_id: Mapped[int] = mapped_column(
        ForeignKey("campaign_recipients.id", ondelete="CASCADE")
    )
    # initial-outreach:<campaignId>:<leadId>; one job and at most one message per key.
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    sender_account_id: Mapped[str] = mapped_column(String(32))
    scheduled_at: Mapped[datetime] = mapped_column(default=utcnow)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    attempt_count: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(String(300))
    # Set when the worker hands the job to the browser; the result must bring it back.
    claim_token: Mapped[str | None] = mapped_column(String(40))
    claimed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    sent_at: Mapped[datetime | None]
    # Schema 28: the variant chosen for this job and its text for the recipient, fixed
    # when queued, so a retry sends exactly the same message.
    variant: Mapped[str | None] = mapped_column(String(4000))
    body: Mapped[str | None] = mapped_column(String(4000))


class InstagramActivityTask(Base):
    """Schema 31: separate low-priority work, deduplicated per sender/content."""

    __tablename__ = "instagram_activity_tasks"
    __table_args__ = (
        UniqueConstraint("sender_id", "target", name="uq_instagram_activity_content"),
        CheckConstraint(
            "status IN ('pending','running','done','skipped','failed','interrupted','cancelled')"
        ),
        Index("ix_instagram_activity_queue", "status", "campaign_id", "sender_id"),
        Index(
            "ix_instagram_activity_claim",
            "sender_id",
            unique=True,
            sqlite_where=text("status = 'running'"),
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("outreach_campaigns.id", ondelete="CASCADE")
    )
    sender_id: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(20))
    target: Mapped[str] = mapped_column(String(180))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    phase: Mapped[str] = mapped_column(String(20), default="open")
    claim_token: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    claimed_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    reason: Mapped[str | None] = mapped_column(String(80))


class InstagramActivityState(Base):
    """Per-sender mailing batch and the current break stage."""

    __tablename__ = "instagram_activity_state"
    sender_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("outreach_campaigns.id", ondelete="CASCADE")
    )
    last_kind: Mapped[str | None] = mapped_column(String(20))
    disabled: Mapped[list[str]] = mapped_column(JSON, default=list)
    stopped: Mapped[bool] = mapped_column(default=False)
    discovery_at: Mapped[datetime | None]
    batch_number: Mapped[int] = mapped_column("discovery_number", default=0)
    last_step_at: Mapped[datetime | None]
    sent_in_batch: Mapped[int] = mapped_column(default=0)
    stage: Mapped[str] = mapped_column(String(20), default="send")


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("lead_id", "platform", "sender_account_id", name="uq_conversation"),
        CheckConstraint("status IN ('waiting_reply','replied','stopped')"),
        Index("ix_conversations_lead", "lead_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    platform: Mapped[str] = mapped_column(String(40), default="instagram")
    sender_account_id: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(20), default="waiting_reply")
    platform_thread_id: Mapped[str | None] = mapped_column(String(80))
    first_outbound_at: Mapped[datetime | None]
    last_outbound_at: Mapped[datetime | None]
    last_inbound_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    # Schema 28: when the thread was last read for a reply while a follow-up waited.
    reply_checked_at: Mapped[datetime | None]


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("direction IN ('outbound','inbound')"),
        CheckConstraint("type IN ('initial','followup','reply')"),
        Index("ix_messages_conversation", "conversation_id", "id"),
        Index("ix_messages_sender_sent", "sender_account_id", "sent_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    direction: Mapped[str] = mapped_column(String(10))
    type: Mapped[str] = mapped_column(String(10))
    body: Mapped[str] = mapped_column(String(4000), default="")
    sender_account_id: Mapped[str | None] = mapped_column(String(32))
    sent_at: Mapped[datetime] = mapped_column(default=utcnow)
    platform_message_id: Mapped[str | None] = mapped_column(String(80))
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("outreach_campaigns.id"))
    # Same key as the job: a second record of one initial message is impossible.
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True)


class FollowUpRun(Base):
    """One started follow-up chain of one conversation (schema 28).

    Starts only from a confirmed initial message (`origin_message_id`, unique: one chain
    per message). The step texts are rendered for the lead and fixed here at the start;
    editing the sequence later does not change them. Steps go out one after another, each
    `delay_days` after the confirmed send of the one before it.

    status: active (waits for the next step), paused (by the user or after the upgrade),
    review (a step's send is unconfirmed: nothing moves until the user resolves it),
    completed, stopped (reply, stop, do-not-contact, by hand) or failed.
    """

    __tablename__ = "outreach_followup_runs"
    __table_args__ = (
        CheckConstraint("status IN ('active','paused','review','completed','stopped','failed')"),
        Index("ix_followup_runs_status", "status"),
        Index("ix_followup_runs_conversation", "conversation_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    origin_message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), unique=True
    )
    sender_account_id: Mapped[str] = mapped_column(String(32))
    campaign_id: Mapped[int | None] = mapped_column(
        ForeignKey("outreach_campaigns.id", ondelete="SET NULL")
    )
    sequence_id: Mapped[int | None] = mapped_column(
        ForeignKey("outreach_followup_sequences.id", ondelete="SET NULL")
    )
    sequence_version: Mapped[int] = mapped_column(default=1)
    sequence_name: Mapped[str] = mapped_column(String(120), default="")
    # [{delay_days, text}]: the rendered texts, fixed at the start.
    steps: Mapped[list[dict]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="active")
    stop_reason: Mapped[str | None] = mapped_column(String(40))
    reason_details: Mapped[str | None] = mapped_column(String(300))
    # Index of the step to send next; len(steps) once every step went out.
    next_step: Mapped[int] = mapped_column(default=0)
    # Confirmed send time of the last message of the chain (the initial one at first).
    last_sent_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    finished_at: Mapped[datetime | None]


class FollowUpJob(Base):
    """One step of a follow-up run, sent through the outreach queue like an initial message
    (schema 28; the planned-only jobs of schema 10 were converted by the migration).

    Created only when the step before it is confirmed. `followup:<run>:<step>` is unique
    here and in `messages`, so one step of one run goes out at most once.
    """

    __tablename__ = "outreach_followup_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "step_index", name="uq_followup_run_step"),
        CheckConstraint(
            "status IN ('pending','sending','sent','unconfirmed','failed','cancelled')"
        ),
        Index("ix_followup_steps_due", "status", "scheduled_at"),
        Index("ix_followup_steps_sender", "sender_account_id", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("outreach_followup_runs.id", ondelete="CASCADE"))
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    step_index: Mapped[int]
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    sender_account_id: Mapped[str] = mapped_column(String(32))
    body: Mapped[str] = mapped_column(String(4000))
    scheduled_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(20), default="pending")
    attempt_count: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(String(300))
    claim_token: Mapped[str | None] = mapped_column(String(40))
    claimed_at: Mapped[datetime | None]
    sent_at: Mapped[datetime | None]
    message_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id", ondelete="SET NULL"))
    cancel_reason: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class OutreachSender(Base):
    """Sender account health, keyed by browser profile id."""

    __tablename__ = "outreach_senders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active','paused','auth_required','checkpoint','rate_limited','disabled')"
        ),
    )
    profile_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    reason: Mapped[str | None] = mapped_column(String(300))
    # rate_limited: the break ends here; other statuses wait for the user.
    until: Mapped[datetime | None]
    last_sent_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class OutreachEvent(Base):
    __tablename__ = "outreach_events"
    __table_args__ = (
        Index("ix_outreach_events_campaign", "campaign_id", "id"),
        Index("ix_outreach_events_created", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int | None] = mapped_column(
        ForeignKey("outreach_campaigns.id", ondelete="CASCADE")
    )
    type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class OutreachWorkspace(Base):
    """The single primary-outreach list: usernames, message variants and senders."""

    __tablename__ = "outreach_workspace"
    id: Mapped[int] = mapped_column(primary_key=True)
    usernames: Mapped[list[str]] = mapped_column(JSON, default=list)
    messages: Mapped[list[str]] = mapped_column(JSON, default=list)
    sender_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Schema 28: the follow-up sequence the next «Рассылка» starts with (none: no follow-up).
    followup_sequence_id: Mapped[int | None] = mapped_column(
        ForeignKey("outreach_followup_sequences.id", ondelete="SET NULL")
    )
    # The campaign started from the list last.
    campaign_id: Mapped[int | None] = mapped_column(
        ForeignKey("outreach_campaigns.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


# ---------- iMessage through the user's iPhone (schema 12) ----------


class IMessageWorkspace(Base):
    """The single iMessage list: recipients, texts, attachments and bridge settings."""

    __tablename__ = "imessage_workspace"
    id: Mapped[int] = mapped_column(primary_key=True)
    # [{phone (E.164 number or an iMessage email), message}]; an empty message takes
    # the next message variant.
    recipients: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # Before the variants: one common text; read as the only variant.
    message: Mapped[str] = mapped_column(String(2000), default="")
    messages: Mapped[list[str]] = mapped_column(JSON, default=list)
    attachment_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Schema 14: a chain of messages every recipient gets in order, [{text, attachment_ids}];
    # empty means the variants and the common attachments above.
    sequence: Mapped[list[dict]] = mapped_column(JSON, default=list)
    protocol: Mapped[str] = mapped_column(String(10), default="legacy")
    shortcut_name: Mapped[str] = mapped_column(String(80), default="Verse iPhone Bridge")
    legacy_shortcut_name: Mapped[str] = mapped_column(String(80), default="Verse iMessage")
    delay_seconds: Mapped[int] = mapped_column(default=30)
    bind_ip: Mapped[str | None] = mapped_column(String(45))
    port: Mapped[int] = mapped_column(default=47615)
    # The bridge comes back after a restart of the core when it was on.
    bridge_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # Bridge token encrypted for the OS user (secret_box); never stored in plain text.
    token_box: Mapped[bytes | None] = mapped_column(LargeBinary)
    token_expires_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class IMessageAttachment(Base):
    """A file copied into the app folder; served to the phone by id only."""

    __tablename__ = "imessage_attachments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    filename: Mapped[str] = mapped_column(String(200))
    mime: Mapped[str] = mapped_column(String(100))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class IMessageCampaign(Base):
    __tablename__ = "imessage_campaigns"
    __table_args__ = (
        CheckConstraint("status IN ('running','paused','stopped','finished')"),
        CheckConstraint("protocol IN ('legacy','v2')"),
        Index("ix_imessage_campaigns_status", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    protocol: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="running")
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)
    message: Mapped[str] = mapped_column(String(2000), default="")
    attachment_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Schema 14, a chain: [{attachment_ids, run}] per message; a run is one launch of the
    # Shortcut. Empty for a single message with the attachments above.
    steps: Mapped[list[dict]] = mapped_column(JSON, default=list)
    delay_seconds: Mapped[int] = mapped_column(default=30)
    total: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime | None]


class IMessageJob(Base):
    """One recipient of a campaign. Handed to the phone at most once by itself:
    pending -> issued -> execution_acknowledged; a lost ACK makes it uncertain."""

    __tablename__ = "imessage_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','issued','execution_acknowledged','uncertain','failed')"
        ),
        Index("ix_imessage_jobs_campaign", "campaign_id", "status", "position"),
        Index("ix_imessage_jobs_phone", "phone"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("imessage_campaigns.id", ondelete="CASCADE")
    )
    # The stable jobId of both protocols.
    key: Mapped[str] = mapped_column(String(40), unique=True)
    position: Mapped[int]
    # Index of the message in the campaign's chain (0 without a chain).
    step: Mapped[int] = mapped_column(default=0)
    # Phone number or email of the recipient.
    phone: Mapped[str] = mapped_column(String(254))
    message: Mapped[str] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(30), default="pending")
    attempts: Mapped[int] = mapped_column(default=0)
    issued_at: Mapped[datetime | None]
    # No ACK by then: the job becomes uncertain.
    deadline_at: Mapped[datetime | None]
    text_acked_at: Mapped[datetime | None]
    acked_at: Mapped[datetime | None]
    # text: the original Shortcut passed the text step; complete: text and attachments;
    # manual: the user checked the thread on the phone.
    ack_scope: Mapped[str | None] = mapped_column(String(10))
    ack_count: Mapped[int] = mapped_column(default=0)
    resolution: Mapped[str | None] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(300))


class IMessageTemplate(Base):
    """Schema 14: a saved iMessage template, one or more messages of text and/or files."""

    __tablename__ = "imessage_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    folder: Mapped[str] = mapped_column(String(60), default="")
    # [{text, attachment_ids}] in sending order.
    parts: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class IMessageEvent(Base):
    __tablename__ = "imessage_events"
    __table_args__ = (Index("ix_imessage_events_campaign", "campaign_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int | None] = mapped_column(
        ForeignKey("imessage_campaigns.id", ondelete="CASCADE")
    )
    job_id: Mapped[int | None]
    type: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class CrmContact(Base):
    """Schema 13: a person in the Instagram, the iMessage or (schema 27) the email CRM. The
    CRMs are separate lists of the same shape; contacts move between them only by an
    explicit import."""

    __tablename__ = "crm_contacts"
    __table_args__ = (
        CheckConstraint("crm IN ('instagram','imessage','email')"),
        Index("ix_crm_contacts_crm", "crm", "deleted_at", "id"),
        Index("ix_crm_contacts_lead", "lead_id"),
        Index("ix_crm_contacts_remote", "remote_id", unique=True),
        Index("ix_crm_contacts_dirty", "dirty"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    crm: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(160))
    # Labels in display order; colors come from crm_statuses, unknown labels are neutral.
    statuses: Mapped[list[str]] = mapped_column(JSON, default=list)
    # [{"kind": "instagram" | "email" | "phone", "value": str}]; the first is the main one.
    channels: Mapped[list[dict]] = mapped_column(JSON, default=list)
    notes: Mapped[str] = mapped_column(String(5000), default="")
    last_contact_at: Mapped[datetime | None]
    next_action: Mapped[str] = mapped_column(String(300), default="")
    next_action_at: Mapped[datetime | None]
    earned: Mapped[float] = mapped_column(default=0)
    potential: Mapped[float] = mapped_column(default=0)
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"))
    # In the trash since; null for live contacts.
    deleted_at: Mapped[datetime | None]
    # Schema 15, the shared CRM: the server's id, the owner's account, and whether the
    # row has changes the server has not received yet (set on every local change).
    remote_id: Mapped[str | None] = mapped_column(String(36))
    owner_id: Mapped[str | None] = mapped_column(String(36))
    owner_name: Mapped[str] = mapped_column(String(160), default="")
    dirty: Mapped[bool] = mapped_column(Boolean, default=True)
    # Schema 20, from the server only (never sent back): "Cloud Parser" for contacts the
    # cloud parser created, and what it found (category, confidence, reason, profile).
    source: Mapped[str] = mapped_column(String(40), default="")
    cloud: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class CrmTombstone(Base):
    """Schema 15: a contact deleted for good here, until the server learns about it."""

    __tablename__ = "crm_tombstones"
    remote_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class CrmStatus(Base):
    """Schema 13: the configured statuses of one CRM («Настроить статусы»)."""

    __tablename__ = "crm_statuses"
    __table_args__ = (
        CheckConstraint("crm IN ('instagram','imessage','email')"),
        UniqueConstraint("crm", "label", name="uq_crm_status_label"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    crm: Mapped[str] = mapped_column(String(12))
    label: Mapped[str] = mapped_column(String(40))
    color: Mapped[str] = mapped_column(String(12), default="violet")
    # Schema 18: an optional emoji before the label; empty when there is none.
    emoji: Mapped[str] = mapped_column(String(16), default="")
    position: Mapped[int] = mapped_column(default=0)


class InboxScan(Base):
    """Schema 19: one reading of an account's outreach threads («Ответы»)."""

    __tablename__ = "inbox_scans"
    __table_args__ = (
        CheckConstraint("status IN ('running','done','stopped')"),
        Index("ix_inbox_scans_sender", "sender_account_id", "started_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    sender_account_id: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(10), default="running")
    days: Mapped[int] = mapped_column(default=30)
    total: Mapped[int] = mapped_column(default=0)
    done: Mapped[int] = mapped_column(default=0)
    replied: Mapped[int] = mapped_column(default=0)
    found: Mapped[int] = mapped_column(default=0)
    errors: Mapped[int] = mapped_column(default=0)
    # Why the scan stopped before the end; empty otherwise.
    reason: Mapped[str] = mapped_column(String(200), default="")
    started_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime | None]
    # The next thread is opened no earlier than this (the pause between threads).
    next_at: Mapped[datetime | None]


class InboxScanItem(Base):
    """One thread of a scan: pending → reading → done / error."""

    __tablename__ = "inbox_scan_items"
    __table_args__ = (
        CheckConstraint("status IN ('pending','reading','done','error')"),
        Index("ix_inbox_items_scan", "scan_id", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    scan_id: Mapped[int] = mapped_column(ForeignKey("inbox_scans.id", ondelete="CASCADE"))
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(10), default="pending")
    error: Mapped[str] = mapped_column(String(40), default="")
    # When the shell took the thread; a reading without a result for long is an error.
    claimed_at: Mapped[datetime | None]


class InboxFinding(Base):
    """A phone or email a person wrote in a reply, waiting for review."""

    __tablename__ = "inbox_findings"
    __table_args__ = (
        CheckConstraint("kind IN ('phone','email')"),
        CheckConstraint("status IN ('new','added','hidden')"),
        UniqueConstraint("lead_id", "kind", "value", name="uq_inbox_finding"),
        Index("ix_inbox_findings_status", "status", "found_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL")
    )
    sender_account_id: Mapped[str] = mapped_column(String(32))
    username: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(10))
    value: Mapped[str] = mapped_column(String(200))
    raw: Mapped[str] = mapped_column(String(200), default="")
    snippet: Mapped[str] = mapped_column(String(300), default="")
    # The country code came from the default region, not from the message.
    guessed: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(10), default="new")
    found_at: Mapped[datetime] = mapped_column(default=utcnow)


class AssistantTurn(Base):
    """Schema 21: one message of the assistant's conversation, as the API takes it back.

    `content` holds the API content blocks of the turn (text, tool use, tool results,
    thinking), so the conversation goes on exactly as it was; `conversation` groups the
    turns of one chat, a new chat starts a new number.
    """

    __tablename__ = "assistant_turns"
    __table_args__ = (
        CheckConstraint("role IN ('user','assistant')"),
        Index("ix_assistant_turns_conversation", "conversation", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation: Mapped[int] = mapped_column(default=1)
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class AssistantTask(Base):
    """One durable agent run, with a checkpoint between tool calls."""

    __tablename__ = "assistant_tasks"
    __table_args__ = (
        CheckConstraint("status IN ('running','waiting','paused','done','failed','cancelled')"),
        Index(
            "ix_assistant_one_active_task",
            text("1"),
            unique=True,
            sqlite_where=text("status IN ('running','waiting','paused')"),
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation: Mapped[int]
    first_turn_id: Mapped[int] = mapped_column(ForeignKey("assistant_turns.id", ondelete="CASCADE"))
    last_turn_id: Mapped[int]
    status: Mapped[str] = mapped_column(String(10), default="running")
    workspace: Mapped[str | None]
    browser_profile: Mapped[str | None] = mapped_column(String(32))
    instagram_reply_claimed: Mapped[bool] = mapped_column(default=False)
    outreach_campaign_id: Mapped[int | None]
    steps: Mapped[int] = mapped_column(default=0)
    checkpoint: Mapped[dict] = mapped_column(JSON, default=dict)
    private_context: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class AssistantDraft(Base):
    """An assistant iMessage, either a draft for review or a message submitted for sending."""

    __tablename__ = "assistant_drafts"
    __table_args__ = (
        CheckConstraint("status IN ('pending','queued','rejected')"),
        Index("ix_assistant_drafts_status", "status", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    # A phone with «+» and the country code, or an email, as the iMessage queue takes it.
    handle: Mapped[str] = mapped_column(String(200))
    contact_id: Mapped[int | None]
    contact_name: Mapped[str] = mapped_column(String(160), default="")
    text: Mapped[str] = mapped_column(String(2000))
    reason: Mapped[str] = mapped_column(String(500), default="")
    # The model that wrote the text: the everyday one or the stronger one it asked.
    model: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10), default="pending")
    campaign_id: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class AssistantSend(Base):
    """A message submitted to Messages on this Mac, tracked via chat.db."""

    __tablename__ = "assistant_sends"
    __table_args__ = (
        CheckConstraint("state IN ('queued','dispatched','sent','delivered','uncertain','failed')"),
        Index("ix_assistant_sends_state", "state"),
        Index("ix_assistant_sends_confirmed", "confirmed_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    # One send per draft: a new one only replaces a send that definitely failed.
    draft_id: Mapped[int] = mapped_column(unique=True)
    handle: Mapped[str] = mapped_column(String(200))
    contact_name: Mapped[str] = mapped_column(String(160), default="")
    text: Mapped[str] = mapped_column(String(2000))
    # sha256 of the recipient and text submitted for sending.
    token: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(12), default="queued")
    note: Mapped[str] = mapped_column(String(300), default="")
    # chat.db: the newest message row before sending, and the row Messages wrote for it.
    after_rowid: Mapped[int] = mapped_column(default=0)
    message_rowid: Mapped[int | None]
    confirmed_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)
    delivered_at: Mapped[datetime | None]


class AssistantUsage(Base):
    """Tokens of one model request and what they cost, for the spend counter."""

    __tablename__ = "assistant_usage"
    __table_args__ = (Index("ix_assistant_usage_created", "created_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    model: Mapped[str] = mapped_column(String(40))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cache_read_tokens: Mapped[int] = mapped_column(default=0)
    cache_write_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[float] = mapped_column(default=0.0)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class AssistantAction(Base):
    """An audited assistant action; iMessage actions await the user's confirmation."""

    __tablename__ = "assistant_actions"
    __table_args__ = (
        CheckConstraint("status IN ('pending','done','failed','rejected')"),
        Index("ix_assistant_actions_status", "status", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    summary: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(10), default="pending")
    result: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    done_at: Mapped[datetime | None]


class SpotifyArtist(Base):
    """An artist the Spotify search looked at; checked once, so a run never asks again."""

    __tablename__ = "spotify_artists"
    __table_args__ = (
        CheckConstraint("status IN ('found','out_of_range','no_instagram','old_release','known')"),
        Index("ix_spotify_artists_status", "status", "checked_at"),
        Index("ix_spotify_artists_instagram", "instagram"),
    )
    id: Mapped[str] = mapped_column(String(22), primary_key=True)
    name: Mapped[str] = mapped_column(String(240), default="")
    listeners: Mapped[int] = mapped_column(default=0)
    followers: Mapped[int] = mapped_column(default=0)
    instagram: Mapped[str | None] = mapped_column(String(30))
    bio: Mapped[str] = mapped_column(String(2000), default="")
    release_name: Mapped[str] = mapped_column(String(240), default="")
    release_date: Mapped[date | None]
    city: Mapped[str] = mapped_column(String(120), default="")
    country: Mapped[str] = mapped_column(String(2), default="")
    status: Mapped[str] = mapped_column(String(16))
    # Where the search met the artist: «плейлист …», «похож на …», «поиск …».
    source: Mapped[str] = mapped_column(String(240), default="")
    # «Fans also like»: a later run goes on from here.
    related: Mapped[list[str]] = mapped_column(JSON, default=list)
    run_id: Mapped[int | None]
    checked_at: Mapped[datetime] = mapped_column(default=utcnow)
    outreach_at: Mapped[datetime | None]
    crm_at: Mapped[datetime | None]


class SpotifyPlaylist(Base):
    """A playlist whose artists the search already took."""

    __tablename__ = "spotify_playlists"
    id: Mapped[str] = mapped_column(String(22), primary_key=True)
    name: Mapped[str] = mapped_column(String(240), default="")
    artists: Mapped[int] = mapped_column(default=0)
    scanned_at: Mapped[datetime] = mapped_column(default=utcnow)


class SpotifyRun(Base):
    __tablename__ = "spotify_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running','done','stopped','failed','interrupted')"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(12), default="running")
    target: Mapped[int] = mapped_column(default=0)
    checked: Mapped[int] = mapped_column(default=0)
    found: Mapped[int] = mapped_column(default=0)
    step: Mapped[str] = mapped_column(String(300), default="")
    message: Mapped[str] = mapped_column(String(500), default="")
    started_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime | None]


class EmailAccount(Base):
    """Schema 26: a Gmail mailbox that sends cold email through SMTP and is read by IMAP.

    The app password is encrypted for the OS user (secret_box) and never leaves the core.
    """

    __tablename__ = "email_accounts"
    __table_args__ = (
        CheckConstraint("status IN ('active','paused','auth_failed','limited','bounces')"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    address: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(120), default="")
    password_box: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(12), default="active")
    reason: Mapped[str] = mapped_column(String(300), default="")
    # A «limited» mailbox comes back by itself after this time.
    until: Mapped[datetime | None]
    # The target per 24 hours; warm-up grows to it from the warm-up start.
    daily_limit: Mapped[int] = mapped_column(default=20)
    warmup: Mapped[bool] = mapped_column(Boolean, default=True)
    warmup_started_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_sent_at: Mapped[datetime | None]
    # The next send is not before this: a random pause after the last one.
    next_send_at: Mapped[datetime | None]
    # IMAP position: replies and bounces after this UID of this UIDVALIDITY.
    imap_uidvalidity: Mapped[int | None]
    imap_last_uid: Mapped[int] = mapped_column(default=0)
    checked_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    # Schema 27, the warm-up pool: the mailbox writes to the other mailboxes and partners,
    # which open, rescue from spam and answer. warm_target is the goal per day.
    pool_warmup: Mapped[bool] = mapped_column(Boolean, default=False)
    warm_target: Mapped[int] = mapped_column(default=20)
    warm_started_at: Mapped[datetime | None]
    warm_next_at: Mapped[datetime | None]


class EmailWorkspace(Base):
    """The single email list: recipients, subject and text variants, follow-ups, pacing."""

    __tablename__ = "email_workspace"
    id: Mapped[int] = mapped_column(primary_key=True)
    # [{email, name, lead_id}]
    recipients: Mapped[list[dict]] = mapped_column(JSON, default=list)
    subjects: Mapped[list[str]] = mapped_column(JSON, default=list)
    bodies: Mapped[list[str]] = mapped_column(JSON, default=list)
    # [{days, body}]: sent in the same thread while there is no reply.
    followups: Mapped[list[dict]] = mapped_column(JSON, default=list)
    signature: Mapped[str] = mapped_column(String(1000), default="")
    interval_min_seconds: Mapped[int] = mapped_column(default=240)
    interval_max_seconds: Mapped[int] = mapped_column(default=600)
    # Sending hours in this time zone (the recipients' market).
    window_zone: Mapped[str] = mapped_column(String(40), default="America/New_York")
    window_start_hour: Mapped[int] = mapped_column(default=9)
    window_end_hour: Mapped[int] = mapped_column(default=18)
    skip_previously_emailed: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class EmailCampaign(Base):
    __tablename__ = "email_campaigns"
    __table_args__ = (
        CheckConstraint("status IN ('running','paused','stopped','finished')"),
        Index("ix_email_campaigns_status", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(12), default="running")
    # The workspace settings as they were at the start.
    followups: Mapped[list[dict]] = mapped_column(JSON, default=list)
    signature: Mapped[str] = mapped_column(String(1000), default="")
    interval_min_seconds: Mapped[int] = mapped_column(default=240)
    interval_max_seconds: Mapped[int] = mapped_column(default=600)
    window_zone: Mapped[str] = mapped_column(String(40), default="America/New_York")
    window_start_hour: Mapped[int] = mapped_column(default=9)
    window_end_hour: Mapped[int] = mapped_column(default=18)
    total: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime | None]


class EmailJob(Base):
    """One email of a campaign: the first one (step 0) or a follow-up in its thread.

    pending -> sending -> sent; a send cut off midway becomes «uncertain» and is never
    retried. Follow-ups wait (due_at empty) until the previous step is sent.
    """

    __tablename__ = "email_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','sending','sent','failed','skipped','uncertain','cancelled')"
        ),
        UniqueConstraint("campaign_id", "address", "step", name="uq_email_job_step"),
        Index("ix_email_jobs_queue", "campaign_id", "status", "position"),
        Index("ix_email_jobs_address", "address"),
        Index("ix_email_jobs_message_id", "message_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("email_campaigns.id", ondelete="CASCADE"))
    position: Mapped[int]
    step: Mapped[int] = mapped_column(default=0)
    address: Mapped[str] = mapped_column(String(254))
    name: Mapped[str] = mapped_column(String(160), default="")
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"))
    # The mailbox that sent the first email; follow-ups go from the same one.
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("email_accounts.id", ondelete="SET NULL")
    )
    subject: Mapped[str] = mapped_column(String(300), default="")
    body: Mapped[str] = mapped_column(String(5000), default="")
    status: Mapped[str] = mapped_column(String(12), default="pending")
    # Not before this time; empty for a follow-up whose previous step is not sent yet.
    due_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(default=0)
    message_id: Mapped[str | None] = mapped_column(String(300))
    sent_at: Mapped[datetime | None]
    replied_at: Mapped[datetime | None]
    bounced_at: Mapped[datetime | None]
    note: Mapped[str] = mapped_column(String(300), default="")


class EmailSuppression(Base):
    """Addresses that never get email again: bounced, unsubscribed or blocked by hand."""

    __tablename__ = "email_suppressions"
    address: Mapped[str] = mapped_column(String(254), primary_key=True)
    reason: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class EmailMessage(Base):
    """Schema 27: the conversation with a contact beyond the campaign emails: what they
    wrote (in) and the answers sent from the CRM (out). Campaign emails stay in email_jobs."""

    __tablename__ = "email_messages"
    __table_args__ = (
        CheckConstraint("direction IN ('in','out')"),
        Index("ix_email_messages_address", "address", "sent_at"),
        Index("ix_email_messages_message_id", "message_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    # The contact's address, whichever way the email went.
    address: Mapped[str] = mapped_column(String(254))
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("email_accounts.id", ondelete="SET NULL")
    )
    direction: Mapped[str] = mapped_column(String(3))
    subject: Mapped[str] = mapped_column(String(300), default="")
    body: Mapped[str] = mapped_column(String(5000), default="")
    message_id: Mapped[str | None] = mapped_column(String(300))
    sent_at: Mapped[datetime] = mapped_column(default=utcnow)


class EmailWarmupPartner(Base):
    """Schema 27: a Gmail opened through an Nstbrowser profile that takes part in the
    warm-up: it finds our emails, takes them out of spam and answers. It never sends
    campaigns."""

    __tablename__ = "email_warmup_partners"
    __table_args__ = (CheckConstraint("status IN ('new','ok','error')"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[str] = mapped_column(String(80), unique=True)
    profile_name: Mapped[str] = mapped_column(String(160), default="")
    # Read from Gmail («Определить адреса») or typed in; empty until then.
    address: Mapped[str] = mapped_column(String(254), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(8), default="new")
    note: Mapped[str] = mapped_column(String(300), default="")
    last_used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class EmailWarmupMessage(Base):
    """Schema 27: one warm-up email and its handling on the receiving side.

    A conversation is up to three emails: ours to a partner (depth 0), the partner's
    answer (1), our answer back (2). The receiving side finds the email (by Message-ID,
    or for a partner's answer from the browser by In-Reply-To), records where it landed,
    takes it out of spam, reads it and may answer.
    """

    __tablename__ = "email_warmup_messages"
    __table_args__ = (
        CheckConstraint("status IN ('pending','done','failed')"),
        CheckConstraint("placement IS NULL OR placement IN ('inbox','spam','missing')"),
        Index("ix_email_warmup_due", "status", "handle_at"),
        Index("ix_email_warmup_sender", "sender_account_id", "sent_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    # Exactly one side is a partner when a partner takes part; both may be mailboxes.
    sender_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("email_accounts.id", ondelete="CASCADE")
    )
    sender_partner_id: Mapped[int | None] = mapped_column(
        ForeignKey("email_warmup_partners.id", ondelete="CASCADE")
    )
    to_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("email_accounts.id", ondelete="CASCADE")
    )
    to_partner_id: Mapped[int | None] = mapped_column(
        ForeignKey("email_warmup_partners.id", ondelete="CASCADE")
    )
    depth: Mapped[int] = mapped_column(default=0)
    subject: Mapped[str] = mapped_column(String(300), default="")
    # Unknown for an answer written in the partner's browser: found by parent_message_id.
    message_id: Mapped[str | None] = mapped_column(String(300))
    parent_message_id: Mapped[str | None] = mapped_column(String(300))
    references: Mapped[list[str]] = mapped_column(JSON, default=list)
    sent_at: Mapped[datetime] = mapped_column(default=utcnow)
    status: Mapped[str] = mapped_column(String(8), default="pending")
    handle_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(default=0)
    placement: Mapped[str | None] = mapped_column(String(8))
    answered: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(String(300), default="")


class ThreadsAccount(Base):
    """Schema 29: a Threads profile connected through the official API with the user's own
    Meta app. The access token is encrypted for the OS user (secret_box) and never leaves
    the core; a disconnected account keeps its history but has no token.
    """

    __tablename__ = "threads_accounts"
    __table_args__ = (CheckConstraint("status IN ('active','reauth','disconnected')"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    threads_user_id: Mapped[str] = mapped_column(String(40), unique=True)
    username: Mapped[str] = mapped_column(String(64), default="")
    name: Mapped[str] = mapped_column(String(120), default="")
    token_box: Mapped[bytes | None] = mapped_column(LargeBinary)
    auth_mode: Mapped[str] = mapped_column(String(10), default="api", server_default="api")
    browser_profile_id: Mapped[str | None] = mapped_column(String(32))
    # Long-lived tokens live 60 days from their last refresh; None when Threads did not say.
    token_expires_at: Mapped[datetime | None]
    token_refreshed_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(14), default="active")
    reason: Mapped[str] = mapped_column(String(300), default="")
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    # «В очередь»: daily posting times, "HH:MM" on the computer's clock.
    slots: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["10:00"])
    connected_at: Mapped[datetime] = mapped_column(default=utcnow)


class ThreadsPost(Base):
    """A text post and its publishing job. One post makes at most one Threads post: the
    container is created once and kept; after an unclear answer the container and the
    profile's recent posts are checked before it is published again.
    """

    __tablename__ = "threads_posts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','scheduled','publishing','published','failed','review',"
            "'cancelled','missed')"
        ),
        Index("ix_threads_posts_due", "status", "scheduled_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("threads_accounts.id"))
    text: Mapped[str] = mapped_column(String(4000), default="")
    status: Mapped[str] = mapped_column(String(12), default="draft")
    scheduled_at: Mapped[datetime | None]
    # Placed by «В очередь» into the account's next free slot.
    slot: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime | None]
    container_id: Mapped[str | None] = mapped_column(String(40))
    container_at: Mapped[datetime | None]
    # Set when the publish request went out: from then on the result is checked first.
    publish_sent_at: Mapped[datetime | None]
    media_id: Mapped[str | None] = mapped_column(String(40))
    permalink: Mapped[str | None] = mapped_column(String(300))
    published_at: Mapped[datetime | None]
    error: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
