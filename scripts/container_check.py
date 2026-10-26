import json
import time
import urllib.request
for attempt in range(30):
    try:
        with urllib.request.urlopen("http://127.0.0.1:18080/health/ready", timeout=2) as response:
            assert json.load(response) == {"status": "ok"}
        break
    except Exception:
        if attempt == 29:
            raise
        time.sleep(1)
