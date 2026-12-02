"""SQLite lifecycle and explicit initial schema version."""

import os
from pathlib import Path

from platformdirs import user_data_path
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .models import Base, SchemaMigration, Setting


class NewerDatabaseError(RuntimeError):
    """The database was migrated by a newer version; opening it here could damage it."""


# A separate data folder for build checks, so they never touch the real account and leads.
DATA_DIR_ENV = "ARTIST_LEAD_FINDER_DATA"
# (setting, old default, new default) of schema 16.
PACE_DEFAULTS_16 = (
    ("page_delay_min", 8, 4),
    ("page_delay_max", 20, 10),
    ("profiles_per_hour", 60, 200),
)
# Schema 17: the hourly profile cap on its old default goes from 200 to 400.
HOURLY_CAP_17 = ("profiles_per_hour", 200, 400)


def application_data_dir() -> Path:
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override)
    preview = os.environ.get("ARTIST_LEAD_FINDER_PREVIEW") == "1"
    name = "ArtistLeadFinderPreview" if preview else "ArtistLeadFinder"
    return user_data_path(name, appauthor=False, roaming=False)


def open_database(path: Path | None = None) -> tuple[Engine, sessionmaker[Session]]:
    path = path or application_data_dir() / "artist-leads.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path.as_posix()}", connect_args={"timeout": 30})

    @event.listens_for(engine, "connect")
    def configure_connection(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

    # Reject newer schemas rather than silently opening an incompatible database.
    SchemaMigration.__table__.create(engine, checkfirst=True)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as session:
        versions = list(session.scalars(select(SchemaMigration.version)))
        if any(version > 36 for version in versions):
            engine.dispose()
            raise NewerDatabaseError(
                "База данных создана более новой версией Artist Lead Finder. Установите "
                "последнюю версию приложения — лиды, CRM и аккаунты сохранятся."
            )
    Base.metadata.create_all(engine)
    # Schemas 4 and 5 add columns to existing tables, which create_all does not do.
    added = {
        "threads_accounts": {
            "auth_mode": "VARCHAR(10) NOT NULL DEFAULT 'api'",
            "browser_profile_id": "VARCHAR(32)",
        },
        "search_jobs": {"hidden": "BOOLEAN NOT NULL DEFAULT 0"},
        "leads": {
            "do_not_contact": "BOOLEAN NOT NULL DEFAULT 0",
            "last_contacted_at": "DATETIME",
        },
        "outreach_templates": {"hidden": "BOOLEAN NOT NULL DEFAULT 0"},
        "assistant_tasks": {
            "browser_profile": "VARCHAR(32)",
            "instagram_reply_claimed": "BOOLEAN NOT NULL DEFAULT 0",
            "outreach_campaign_id": "INTEGER",
        },
        "outreach_campaigns": {
            "message_variants": "JSON NOT NULL DEFAULT '[]'",
            "followup_snapshot": "JSON NOT NULL DEFAULT '{}'",
        },
        "outreach_followup_sequences": {
            "version": "INTEGER NOT NULL DEFAULT 1",
            "updated_at": "DATETIME",
        },
        "outbound_message_jobs": {"variant": "VARCHAR(4000)", "body": "VARCHAR(4000)"},
        "instagram_activity_state": {
            "sent_in_batch": "INTEGER NOT NULL DEFAULT 0",
            "stage": "VARCHAR(20) NOT NULL DEFAULT 'send'",
        },
        "conversations": {"reply_checked_at": "DATETIME"},
        "outreach_workspace": {
            "followup_sequence_id": "INTEGER REFERENCES outreach_followup_sequences (id)"
            " ON DELETE SET NULL",
        },
        "scout_runs": {
            "backlog": "JSON NOT NULL DEFAULT '[]'",
            "found": "INTEGER NOT NULL DEFAULT 0",
            "stats": "JSON NOT NULL DEFAULT '{}'",
            "started_at": "DATETIME",
        },
        "scout_processed_profiles": {
            "instagram_user_id": "VARCHAR(40)",
            "category": "VARCHAR(20)",
            "confidence": "INTEGER",
        },
        "scout_processed_posts": {
            "status": "VARCHAR(20) NOT NULL DEFAULT 'processed'",
            "attempts": "INTEGER NOT NULL DEFAULT 1",
            "last_error": "VARCHAR(200)",
        },
        "lead_scout_profiles": {
            "profile_decided_by": "VARCHAR(10) NOT NULL DEFAULT 'local'",
            "category_name": "VARCHAR(120)",
            "is_business": "BOOLEAN",
            "bio_links": "JSON NOT NULL DEFAULT '[]'",
            "local_category": "VARCHAR(20)",
            "local_confidence": "INTEGER",
            "ai_category": "VARCHAR(20)",
            "origin_id": "VARCHAR(120)",
        },
        "imessage_workspace": {
            "messages": "JSON NOT NULL DEFAULT '[]'",
            "sequence": "JSON NOT NULL DEFAULT '[]'",
        },
        "imessage_campaigns": {"steps": "JSON NOT NULL DEFAULT '[]'"},
        "imessage_jobs": {"step": "INTEGER NOT NULL DEFAULT 0"},
        "crm_contacts": {
            "remote_id": "VARCHAR(36)",
            "owner_id": "VARCHAR(36)",
            "owner_name": "VARCHAR(160) NOT NULL DEFAULT ''",
            "dirty": "BOOLEAN NOT NULL DEFAULT 1",
            "source": "VARCHAR(40) NOT NULL DEFAULT ''",
            "cloud": "JSON",
        },
        "crm_statuses": {"emoji": "VARCHAR(16) NOT NULL DEFAULT ''"},
        "email_accounts": {
            "pool_warmup": "BOOLEAN NOT NULL DEFAULT 0",
            "warm_target": "INTEGER NOT NULL DEFAULT 20",
            "warm_started_at": "DATETIME",
            "warm_next_at": "DATETIME",
        },
        "scout_sources": {
            "last_scanned_at": "DATETIME",
            "status": "VARCHAR(40) NOT NULL DEFAULT 'new'",
            "leads_found": "INTEGER NOT NULL DEFAULT 0",
            "added_at": "DATETIME",
            "candidates_found": "INTEGER NOT NULL DEFAULT 0",
            "profiles_resolved": "INTEGER NOT NULL DEFAULT 0",
            "profiles_skipped": "INTEGER NOT NULL DEFAULT 0",
            "errors_count": "INTEGER NOT NULL DEFAULT 0",
            "found_as": "VARCHAR(20)",
            "found_via": "VARCHAR(80)",
        },
    }
    inspector = inspect(engine)
    with engine.begin() as connection:
        for table, definitions in added.items():
            columns = {column["name"] for column in inspector.get_columns(table)}
            for column, definition in definitions.items():
                if column not in columns:
                    connection.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                    )
        # Schema 8 replaces the username-keyed AI cache (no classifier version) with
        # scout_ai_classifications; the old rows are only a cache.
        connection.execute(text("DROP TABLE IF EXISTS scout_ai_cache"))
        # Stories were removed from the scout in 0.10 with their memory of processed frames.
        connection.execute(text("DROP TABLE IF EXISTS scout_processed_stories"))
        # Schema 9: run history order for runs created before the column existed.
        connection.execute(
            text(
                "UPDATE scout_runs SET started_at = (SELECT COALESCE(started_at, created_at)"
                " FROM search_jobs WHERE search_jobs.id = scout_runs.job_id)"
                " WHERE started_at IS NULL"
            )
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_scout_runs_started_at ON scout_runs (started_at)")
        )
        # Schema 15: indexes of the columns added to crm_contacts above.
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_crm_contacts_remote"
                " ON crm_contacts (remote_id)"
            )
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_crm_contacts_dirty ON crm_contacts (dirty)")
        )
        # Schema 27: the email CRM. SQLite cannot change a CHECK constraint in place, so
        # the two CRM tables are rebuilt with the wider one; rows and indexes are kept.
        for table in ("crm_contacts", "crm_statuses"):
            _widen_check(
                connection,
                table,
                "crm IN ('instagram','imessage')",
                "crm IN ('instagram','imessage','email')",
            )
    with factory.begin() as session:
        if session.get(SchemaMigration, 1) is None:
            session.add(SchemaMigration(version=1))
        if session.get(SchemaMigration, 2) is None:
            session.add(SchemaMigration(version=2))
        if session.get(SchemaMigration, 3) is None:
            session.add(SchemaMigration(version=3))
        if session.get(SchemaMigration, 4) is None:
            session.add(SchemaMigration(version=4))
        if session.get(SchemaMigration, 5) is None:
            session.add(SchemaMigration(version=5))
        if session.get(SchemaMigration, 6) is None:
            session.add(SchemaMigration(version=6))
        # Schema 7: scout_profile_cache (new table, created by create_all).
        if session.get(SchemaMigration, 7) is None:
            session.add(SchemaMigration(version=7))
        # Schema 8: scout_ai_classifications, scout_pending_ai_jobs,
        # lead_scout_profiles.profile_decided_by; scout_ai_cache removed.
        if session.get(SchemaMigration, 8) is None:
            session.add(SchemaMigration(version=8))
        # Schema 9: scout_lead_sources, scout_decisions, scout_runs.started_at, lead and
        # processed-profile details, per-source totals.
        if session.get(SchemaMigration, 9) is None:
            session.add(SchemaMigration(version=9))
        # Schema 10: outreach (templates, campaigns, recipients, outbound jobs,
        # conversations, messages, follow-up sequences and jobs, sender health, events)
        # and leads.do_not_contact / last_contacted_at.
        if session.get(SchemaMigration, 10) is None:
            session.add(SchemaMigration(version=10))
        # Schema 11: primary-outreach list (outreach_workspace), campaign message variants,
        # hidden templates.
        if session.get(SchemaMigration, 11) is None:
            session.add(SchemaMigration(version=11))
        # Schema 12: iMessage through the iPhone (workspace, attachments, campaigns, jobs,
        # events); new tables only.
        if session.get(SchemaMigration, 12) is None:
            session.add(SchemaMigration(version=12))
        # Schema 13: the Instagram and iMessage CRMs (crm_contacts, crm_statuses); new
        # tables only.
        if session.get(SchemaMigration, 13) is None:
            session.add(SchemaMigration(version=13))
        # Schema 14: iMessage templates (imessage_templates) and chains of messages
        # (workspace.sequence, campaigns.steps, jobs.step).
        if session.get(SchemaMigration, 14) is None:
            session.add(SchemaMigration(version=14))
        # Schema 15: the shared CRM (crm_contacts remote id, owner, dirty; crm_tombstones).
        if session.get(SchemaMigration, 15) is None:
            session.add(SchemaMigration(version=15))
        # Schema 16: a faster scout pace (pauses and the hourly cap still on the old defaults
        # take the new ones; values someone chose themselves stay).
        if session.get(SchemaMigration, 16) is None:
            for key, before, after in PACE_DEFAULTS_16:
                setting = session.get(Setting, key)
                if setting is not None and setting.value == before:
                    setting.value = after
            session.add(SchemaMigration(version=16))
        if session.get(SchemaMigration, 17) is None:
            key, before, after = HOURLY_CAP_17
            setting = session.get(Setting, key)
            if setting is not None and setting.value == before:
                setting.value = after
            session.add(SchemaMigration(version=17))
        # Schema 18: crm_statuses.emoji.
        if session.get(SchemaMigration, 18) is None:
            session.add(SchemaMigration(version=18))
        # Schema 19: reading the outreach threads (inbox_scans, inbox_scan_items,
        # inbox_findings); new tables only.
        if session.get(SchemaMigration, 19) is None:
            session.add(SchemaMigration(version=19))
        # Schema 20: crm_contacts.source and .cloud, what the cloud parser found.
        if session.get(SchemaMigration, 20) is None:
            session.add(SchemaMigration(version=20))
        # Schema 21: the assistant (assistant_turns, assistant_drafts, assistant_usage,
        # assistant_actions); new tables only.
        if session.get(SchemaMigration, 21) is None:
            session.add(SchemaMigration(version=21))
        # Schema 22: the Spotify search (spotify_artists, spotify_playlists, spotify_runs);
        # new tables only.
        if session.get(SchemaMigration, 22) is None:
            session.add(SchemaMigration(version=22))
        # Schema 23: «уже есть переписка в Директе» was also found in empty chat windows
        # over a profile. Leads marked written to only by such a skip, never sent anything,
        # get their status back; a real thread is seen again before any send.
        if session.get(SchemaMigration, 23) is None:
            session.execute(
                text(
                    "UPDATE leads SET status = 'new' WHERE status = 'contacted'"
                    " AND last_contacted_at IS NULL"
                    " AND id IN (SELECT lead_id FROM campaign_recipients"
                    " WHERE skip_reason = 'ALREADY_IN_DIRECT')"
                    " AND id NOT IN (SELECT conversations.lead_id FROM conversations"
                    " JOIN messages ON messages.conversation_id = conversations.id"
                    " WHERE messages.direction = 'outbound')"
                )
            )
            session.add(SchemaMigration(version=23))
        # Schema 24: drafts sent through Messages on this Mac (assistant_sends); new table only.
        if session.get(SchemaMigration, 24) is None:
            session.add(SchemaMigration(version=24))
        # Schema 25: scout_sources.found_as and .found_via, sources the scout added itself.
        if session.get(SchemaMigration, 25) is None:
            session.add(SchemaMigration(version=25))
        # Schema 26: email outreach through Gmail (email_* tables); new tables only.
        if session.get(SchemaMigration, 26) is None:
            session.add(SchemaMigration(version=26))
        # Schema 27: the email CRM (crm check widened), the email thread (email_messages)
        # and the warm-up (email_accounts warm columns, email_warmup_* tables).
        if session.get(SchemaMigration, 27) is None:
            session.add(SchemaMigration(version=27))
        # Schema 28: follow-ups that are really sent (outreach_followup_runs,
        # outreach_followup_steps), sequences with their own texts and a version, the
        # campaign's copy of its sequence, the job's chosen variant and text, the reply
        # check time of a conversation. Follow-ups planned by schema 10 were never sent:
        # they become paused runs the user starts by hand, nothing goes out by itself.
        if session.get(SchemaMigration, 28) is None:
            from .outreach.followups import migrate_schema_28

            migrate_schema_28(session)
            session.add(SchemaMigration(version=28))
        # Schema 29: Threads publishing (threads_accounts, threads_posts); new tables only.
        if session.get(SchemaMigration, 29) is None:
            session.add(SchemaMigration(version=29))
        if session.get(SchemaMigration, 30) is None:
            session.add(SchemaMigration(version=30))
        # Schema 31: persistent Instagram activity queue and scheduler state.
        if session.get(SchemaMigration, 31) is None:
            session.add(SchemaMigration(version=31))
        # Schema 32: discard pending work from the previous random scheduler.
        if session.get(SchemaMigration, 32) is None:
            session.execute(
                text("""
                UPDATE instagram_activity_tasks SET status = 'cancelled',
                    reason = 'scheduler_changed', finished_at = CURRENT_TIMESTAMP
                WHERE status IN ('pending', 'running')
            """)
            )
            session.add(SchemaMigration(version=32))
        # Schema 33: persistent assistant task checkpoints (new table only).
        if session.get(SchemaMigration, 33) is None:
            session.add(SchemaMigration(version=33))
        if session.get(SchemaMigration, 34) is None:
            session.add(SchemaMigration(version=34))
        if session.get(SchemaMigration, 35) is None:
            session.add(SchemaMigration(version=35))
        if session.get(SchemaMigration, 36) is None:
            session.add(SchemaMigration(version=36))
    return engine, factory


def _widen_check(connection, table: str, old: str, new: str) -> None:
    """Rebuilds `table` with `old` replaced by `new` in its CREATE statement (the 12-step
    ALTER of the SQLite docs). Nothing references the CRM tables, so foreign keys stay on."""
    sql = connection.execute(
        text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = :name"),
        {"name": table},
    ).scalar()
    if not sql or old not in sql:
        return
    indexes = [
        row[0]
        for row in connection.execute(
            text(
                "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = :name"
                " AND sql IS NOT NULL"
            ),
            {"name": table},
        )
    ]
    temporary = f"{table}_widened"
    created = sql.replace(old, new).replace(f"CREATE TABLE {table}", f"CREATE TABLE {temporary}", 1)
    connection.execute(text(f"DROP TABLE IF EXISTS {temporary}"))
    connection.execute(text(created))
    connection.execute(text(f"INSERT INTO {temporary} SELECT * FROM {table}"))
    connection.execute(text(f"DROP TABLE {table}"))
    connection.execute(text(f"ALTER TABLE {temporary} RENAME TO {table}"))
    for index in indexes:
        connection.execute(text(index))
