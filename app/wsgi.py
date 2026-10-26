"""Stateless reference API. Add authorization before introducing private data."""
import json
import os
import re
import uuid

REVISION = os.environ.get("APP_REVISION", "local")
ENVIRONMENT = os.environ.get("APP_ENV", "local")

def application(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET")
    path = environ.get("PATH_INFO", "/")
    supplied = environ.get("HTTP_X_REQUEST_ID", "")
    request_id = supplied if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", supplied) else uuid.uuid4().hex
    headers = [("Content-Type", "application/json"), ("Cache-Control", "no-store"),
               ("X-Content-Type-Options", "nosniff"), ("X-Request-ID", request_id)]
    if method not in ("GET", "HEAD"):
        status, payload = "405 Method Not Allowed", {"error": "method_not_allowed"}
        headers.append(("Allow", "GET, HEAD"))
    elif path in ("/health/live", "/health/ready"):
        status, payload = "200 OK", {"status": "ok"}
    elif path == "/version":
        status, payload = "200 OK", {"revision": REVISION, "environment": ENVIRONMENT}
    elif path == "/":
        status, payload = "200 OK", {"service": "python-release-api"}
    else:
        status, payload = "404 Not Found", {"error": "not_found"}
    body = json.dumps(payload, separators=(",", ":")).encode()
    headers.append(("Content-Length", str(len(body))))
    start_response(status, headers)
    return [b"" if method == "HEAD" else body]
