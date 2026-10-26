"""Rollback to a recorded task definition; pause pipeline transitions beforehand."""
import argparse
import json
import subprocess
p = argparse.ArgumentParser()
p.add_argument("--cluster", required=True)
p.add_argument("--service", required=True)
p.add_argument("--task-definition", required=True)
p.add_argument("--execute", action="store_true")
a = p.parse_args()
def aws(*args):
    return json.loads(subprocess.check_output(["aws", *args, "--output", "json"], text=True))
current = aws("ecs", "describe-services", "--cluster", a.cluster, "--services", a.service)
if current.get("failures") or not current.get("services"):
    raise SystemExit("Service lookup failed")
service = current["services"][0]
if len(service["deployments"]) != 1 or service["deployments"][0].get("rolloutState") != "COMPLETED":
    raise SystemExit("Wait for or resolve the in-flight deployment before rollback")
target = aws("ecs", "describe-task-definition", "--task-definition", a.task_definition)["taskDefinition"]
source = aws("ecs", "describe-task-definition", "--task-definition", service["taskDefinition"])["taskDefinition"]
if target["family"] != source["family"] or target["status"] != "ACTIVE":
    raise SystemExit("Target must be an ACTIVE revision of the same task family")
print(json.dumps({"current":service["taskDefinition"], "target":target["taskDefinitionArn"],
                  "images":[c["image"] for c in target["containerDefinitions"]]}, indent=2))
if a.execute:
    aws("ecs", "update-service", "--cluster", a.cluster, "--service", a.service,
        "--task-definition", target["taskDefinitionArn"])
    subprocess.run(["aws", "ecs", "wait", "services-stable", "--cluster", a.cluster,
                    "--services", a.service], check=True)
