"""List all companies and their current WAHA config."""
import asyncio
import os

import asyncpg

raw = os.environ.get("DATABASE_URL", "").replace("postgresql+asyncpg://", "postgresql://")


async def run() -> None:
    c = await asyncpg.connect(raw)
    rows = await c.fetch(
        """
        SELECT
            co.id AS company_id,
            co.name,
            cc.waha_session_name,
            cc.waha_dedicated_instance,
            cc.waha_base_url_override,
            cc.whatsapp_agent_inactivity_minutes,
            ws.session_name AS ws_session_name,
            ws.phone_number
        FROM companies co
        LEFT JOIN company_configs cc ON cc.company_id = co.id
        LEFT JOIN whatsapp_sessions ws ON ws.company_id = co.id
        ORDER BY co.created_at
        """
    )
    print(f"Found {len(rows)} companies:")
    for r in rows:
        print(f"\n  company_id  : {r['company_id']}")
        print(f"  name        : {r['name']}")
        print(f"  phone       : {r['phone_number']}")
        print(f"  session_name: {r['waha_session_name']} / ws: {r['ws_session_name']}")
        print(f"  dedicated   : {r['waha_dedicated_instance']}")
        print(f"  base_url_ovr: {r['waha_base_url_override']}")
        print(f"  inactivity  : {r['whatsapp_agent_inactivity_minutes']} min")
    await c.close()


asyncio.run(run())
