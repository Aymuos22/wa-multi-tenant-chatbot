"""Start the default session on waha-skgroup container."""
import os
import urllib.error
import urllib.request

KEY = os.environ.get("WAHA_API_KEY", "")
BASE = "http://waha-skgroup:3000"
HEADERS = {"X-Api-Key": KEY, "Content-Type": "application/json"}


def call(method, path, data=b"{}"):
    req = urllib.request.Request(
        BASE + path, data=data if method == "POST" else None,
        headers=HEADERS, method=method
    )
    try:
        r = urllib.request.urlopen(req, timeout=10)
        body = r.read().decode()
        print(f"{method} {path} → {r.status}: {body[:300] or '(empty)'}")
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        print(f"{method} {path} → HTTP {e.code}: {body[:300]}")
    except Exception as ex:
        print(f"{method} {path} → ERROR: {ex}")


call("GET", "/api/sessions")
call("POST", "/api/sessions/default/start")
call("GET", "/api/sessions")
call("GET", "/api/sessions/default")
