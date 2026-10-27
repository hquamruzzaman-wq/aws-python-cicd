"""Bounded HTTPS smoke test; assert exact release revision and environment."""
import argparse
import json
import time
import urllib.request
from urllib.parse import urlparse

p = argparse.ArgumentParser()
p.add_argument("--url", required=True)
p.add_argument("--revision", required=True)
p.add_argument("--environment", required=True)
p.add_argument("--attempts", type=int, default=12)
a = p.parse_args()
scheme = urlparse(a.url).scheme
if scheme not in ({"http", "https"} if a.environment == "staging" else {"https"}) or not 1 <= a.attempts <= 60:
    p.error("Invalid URL scheme or attempts; HTTP is allowed only for staging")
for attempt in range(a.attempts):
    try:
        for path in ("/health/ready", "/version"):
            with urllib.request.urlopen(a.url.rstrip("/")+path, timeout=5) as response:
                if urlparse(response.url).scheme != scheme:
                    raise RuntimeError("unexpected HTTP redirect")
                body = json.load(response)
                if path == "/health/ready" and body != {"status": "ok"}:
                    raise RuntimeError("readiness failed")
                if path == "/version" and body != {"revision": a.revision, "environment": a.environment}:
                    raise RuntimeError("release identity mismatch")
        print("Smoke test passed:", a.revision, a.environment)
        break
    except Exception as exc:
        if attempt == a.attempts-1:
            raise SystemExit(f"Smoke test failed: {exc}") from exc
        time.sleep(5)
