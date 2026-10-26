"""Basic ECR scan gate; never interpret pending, missing or failed scans as safe."""
import argparse
import json
import subprocess
import time

p = argparse.ArgumentParser()
p.add_argument("--repository", required=True)
p.add_argument("--digest", required=True)
p.add_argument("--timeout", type=int, default=600)
a = p.parse_args()
deadline = time.monotonic() + a.timeout
while time.monotonic() < deadline:
    result = subprocess.run(["aws", "ecr", "describe-image-scan-findings",
        "--repository-name", a.repository, "--image-id", "imageDigest="+a.digest,
        "--output", "json"], capture_output=True, text=True, timeout=30)
    if result.returncode:
        if "ScanNotFoundException" not in result.stderr:
            raise SystemExit(result.stderr)
        time.sleep(10)
        continue
    data = json.loads(result.stdout)
    state = data["imageScanStatus"]["status"]
    if state == "COMPLETE":
        counts = data.get("imageScanFindings", {}).get("findingSeverityCounts")
        if counts is None:
            raise SystemExit("Missing scan finding counts")
        if counts.get("HIGH", 0) or counts.get("CRITICAL", 0):
            raise SystemExit("Image blocked: "+json.dumps(counts))
        print("ECR scan gate passed:", a.digest)
        break
    if state not in ("PENDING", "IN_PROGRESS"):
        raise SystemExit("Unsupported or failed basic scan state: "+state)
    time.sleep(10)
else:
    raise SystemExit("Scan gate timed out")
