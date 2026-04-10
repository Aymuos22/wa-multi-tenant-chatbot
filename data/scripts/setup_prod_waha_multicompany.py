"""
One-time production setup: configure per-company WAHA Core instances.

Architecture
------------
- sk-group (33eaf707): WAHA at http://waha-skgroup:3000   (global fallback URL)
- RCS       (6fb68814): WAHA at http://waha-rcs:3000      (dedicated instance)

Both use session_name='default' and waha_dedicated_instance=True.
The webhook URLs are baked into each WAHA container's environment.
"""
import asyncio
import os
import uuid

import asyncpg

SKGROUP_ID = uuid.UUID("33eaf707-06f1-4e30-93d8-d8da71afaa92")
RCS_ID = uuid.UUID("6fb68814-252b-4508-b221-e1ef611ae80f")

raw = os.environ.get("DATABASE_URL", "").replace("postgresql+asyncpg://", "postgresql://")


async def run() -> None:
    c = await asyncpg.connect(raw)

    # sk-group: uses global WAHA URL (waha_base_url_override stays NULL so the
    # global WAHA_BASE_URL=http://waha-skgroup:3000 from the env is used)
    await c.execute(
        "UPDATE company_configs "
        "SET waha_dedicated_instance=TRUE, waha_session_name=$2, "
        "    whatsapp_agent_inactivity_minutes=COALESCE(whatsapp_agent_inactivity_minutes,3) "
        "WHERE company_id=$1",
        SKGROUP_ID, "default",
    )
    await c.execute(
        "UPDATE whatsapp_sessions SET session_name=$2 WHERE company_id=$1",
        SKGROUP_ID, "default",
    )
    print("sk-group updated")

    # RCS: dedicated WAHA instance at http://waha-rcs:3000
    # NOTE: we only update company_configs.waha_session_name here.
    # The whatsapp_sessions.session_name is NOT updated to 'default' because
    # there is a unique constraint and sk-group already owns that value.
    # For dedicated WAHA Core instances, routing uses the company-specific
    # webhook URL (/waha/{company_id}/messages), so session_name in
    # whatsapp_sessions is not used for routing.
    await c.execute(
        "UPDATE company_configs "
        "SET waha_dedicated_instance=TRUE, waha_session_name=$2, "
        "    waha_base_url_override=$3, "
        "    whatsapp_agent_inactivity_minutes=COALESCE(whatsapp_agent_inactivity_minutes,3) "
        "WHERE company_id=$1",
        RCS_ID, "default", "http://waha-rcs:3000",
    )
    print("RCS updated")

    # Verify
    rows = await c.fetch(
        "SELECT company_id, waha_session_name, waha_dedicated_instance, waha_base_url_override "
        "FROM company_configs WHERE company_id = ANY($1)",
        [SKGROUP_ID, RCS_ID],
    )
    for r in rows:
        print(f"  {r['company_id']}: session={r['waha_session_name']} "
              f"dedicated={r['waha_dedicated_instance']} "
              f"override={r['waha_base_url_override']}")

    await c.close()
    print("Done.")


asyncio.run(run())
