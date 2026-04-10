"""
Production database migration script.

Run on every deploy (idempotent — safe to run repeatedly).

What it does
------------
1. Adds new columns to company_configs that may be missing from older deploys:
   - waha_dedicated_instance (BOOLEAN NOT NULL DEFAULT FALSE)
   - waha_base_url_override   (TEXT)
   - waha_api_key_override    (TEXT)
   - whatsapp_agent_inactivity_minutes (INTEGER)

2. For every company whose waha_session_name is still the old auto-generated
   format (sess-{uuid_hex}), updates it to 'default' and sets
   waha_dedicated_instance = TRUE, mirroring the matching whatsapp_sessions row.
   Companies that already have session_name = 'default' are untouched.

3. Sets whatsapp_agent_inactivity_minutes = 3 where it is NULL.
"""
import asyncio
import os
import sys

import asyncpg


async def run() -> None:
    raw = os.environ.get("DATABASE_URL", "")
    if not raw:
        print("ERROR: DATABASE_URL not set", file=sys.stderr)
        sys.exit(1)

    url = raw.replace("postgresql+asyncpg://", "postgresql://")
    c = await asyncpg.connect(url)

    # ── 1. Add columns (IF NOT EXISTS) ──────────────────────────────────────
    column_stmts = [
        "ALTER TABLE company_configs ADD COLUMN IF NOT EXISTS waha_dedicated_instance BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE company_configs ADD COLUMN IF NOT EXISTS waha_base_url_override TEXT",
        "ALTER TABLE company_configs ADD COLUMN IF NOT EXISTS waha_api_key_override TEXT",
        "ALTER TABLE company_configs ADD COLUMN IF NOT EXISTS whatsapp_agent_inactivity_minutes INTEGER",
    ]
    for stmt in column_stmts:
        await c.execute(stmt)
    print("Column migration: OK")

    # ── 2. Migrate old sess-{id} session names → 'default' ──────────────────
    # A session name is "old" when it starts with 'sess-' (the auto-generated format).
    # Only company_configs.waha_session_name is updated here (not whatsapp_sessions)
    # because dedicated WAHA Core instances use company-specific webhook URLs for
    # routing, so whatsapp_sessions.session_name is not used for routing lookup.
    old_rows = await c.fetch(
        "SELECT company_id, waha_session_name, waha_base_url_override "
        "FROM company_configs "
        "WHERE waha_session_name LIKE 'sess-%'"
    )
    for row in old_rows:
        cid = row["company_id"]
        old_session = row["waha_session_name"]
        print(f"  Migrating company {cid}: '{old_session}' → 'default'")
        await c.execute(
            "UPDATE company_configs "
            "SET waha_session_name = $2, waha_dedicated_instance = TRUE "
            "WHERE company_id = $1",
            cid,
            "default",
        )
    print(f"Session migration: {len(old_rows)} companies updated")

    # ── 3. Default inactivity timeout ────────────────────────────────────────
    updated = await c.execute(
        "UPDATE company_configs "
        "SET whatsapp_agent_inactivity_minutes = 3 "
        "WHERE whatsapp_agent_inactivity_minutes IS NULL"
    )
    print(f"Inactivity default: {updated}")

    await c.close()
    print("Migration complete.")


asyncio.run(run())
