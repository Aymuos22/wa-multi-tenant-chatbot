"""
Production fix: set waha_dedicated_instance=True and session_name='default'
for company 33eaf707-06f1-4e30-93d8-d8da71afaa92 so WAHA Core works.
"""
import asyncio
import os
import uuid

import asyncpg

CID = uuid.UUID("33eaf707-06f1-4e30-93d8-d8da71afaa92")
raw = os.environ.get("DATABASE_URL", "").replace("postgresql+asyncpg://", "postgresql://")


async def run() -> None:
    c = await asyncpg.connect(raw)

    await c.execute(
        "UPDATE company_configs SET waha_dedicated_instance = TRUE WHERE company_id = $1",
        CID,
    )
    print("set waha_dedicated_instance = TRUE")

    await c.execute(
        "UPDATE company_configs SET waha_session_name = $2 WHERE company_id = $1",
        CID,
        "default",
    )
    print("set waha_session_name = 'default'")

    await c.execute(
        "UPDATE company_configs SET whatsapp_agent_inactivity_minutes = $2 WHERE company_id = $1",
        CID,
        3,
    )
    print("set whatsapp_agent_inactivity_minutes = 3")

    await c.execute(
        "UPDATE whatsapp_sessions SET session_name = $2 WHERE company_id = $1",
        CID,
        "default",
    )
    print("set whatsapp_sessions.session_name = 'default'")

    row = await c.fetchrow(
        "SELECT waha_session_name, waha_dedicated_instance, whatsapp_agent_inactivity_minutes "
        "FROM company_configs WHERE company_id = $1",
        CID,
    )
    print("Verified company_configs row:", dict(row) if row else "NOT FOUND")

    ws_row = await c.fetchrow(
        "SELECT session_name FROM whatsapp_sessions WHERE company_id = $1",
        CID,
    )
    print("Verified whatsapp_sessions row:", dict(ws_row) if ws_row else "NOT FOUND")

    await c.close()
    print("Done.")


asyncio.run(run())
