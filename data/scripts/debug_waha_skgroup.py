"""Debug WAHA skgroup container session state."""
import os
import urllib.error
import urllib.request
import json

API_KEY = os.environ.get("WAHA_API_KEY", "")
BASE = "http://waha-skgroup:3000"
HEADERS = {"X-Api-Key": API_KEY}


def get(path):
    req = urllib.request.Request(BASE + path, headers=HEADERS)
    try:
        resp = urllib.request.urlopen(req, timeout=5)
        return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
    except Exception as ex:
        return 0, str(ex)


def post(path, body=None):
    data = json.dumps(body).encode() if body else b""
    h = {**HEADERS, "Content-Type": "application/json"}
    req = urllib.request.Request(BASE + path, data=data, headers=h, method="POST")
    try:
        resp = urllib.request.urlopen(req, timeout=5)
        return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
    except Exception as ex:
        return 0, str(ex)


# List all sessions
code, body = get("/api/sessions")
print(f"GET /api/sessions → {code}: {body[:300]}")

# Try /api/sessions?all=true
code, body = get("/api/sessions?all=True")
print(f"GET /api/sessions?all=True → {code}: {body[:300]}")

# Get the default session
code, body = get("/api/sessions/default")
print(f"GET /api/sessions/default → {code}: {body[:300]}")

# Check container logs / storage
code, body = get("/api/server/environment")
print(f"GET /api/server/environment → {code}: {body[:500]}")
