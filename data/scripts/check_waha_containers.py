"""Check WAHA container connectivity and session status."""
import os
import urllib.error
import urllib.request

API_KEY = os.environ.get("WAHA_API_KEY", "")

containers = [
    ("waha-skgroup", "http://waha-skgroup:3000"),
    ("waha-rcs", "http://waha-rcs:3000"),
]

for name, base_url in containers:
    print(f"\n=== {name} ({base_url}) ===")
    for path in ["/api/sessions/default", "/api/server/status"]:
        url = base_url + path
        req = urllib.request.Request(url, headers={"X-Api-Key": API_KEY})
        try:
            resp = urllib.request.urlopen(req, timeout=5)
            body = resp.read().decode()
            print(f"  GET {path}: {resp.status} → {body[:150]}")
        except urllib.error.HTTPError as e:
            body = e.read().decode()
            print(f"  GET {path}: HTTP {e.code} → {body[:150]}")
        except Exception as ex:
            print(f"  GET {path}: ERROR → {ex}")

    # Try to create the default session
    print(f"  POST /api/sessions (create default)...")
    url = base_url + "/api/sessions"
    import json
    data = json.dumps({"name": "default"}).encode()
    req = urllib.request.Request(
        url, data=data,
        headers={"X-Api-Key": API_KEY, "Content-Type": "application/json"},
        method="POST"
    )
    try:
        resp = urllib.request.urlopen(req, timeout=5)
        body = resp.read().decode()
        print(f"    → {resp.status}: {body[:150]}")
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        print(f"    → HTTP {e.code}: {body[:150]}")
    except Exception as ex:
        print(f"    → ERROR: {ex}")
