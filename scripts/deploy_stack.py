"""Create a reviewable CloudFormation change set. Execution is a separate step."""
import argparse
import json
import subprocess
import uuid
p = argparse.ArgumentParser()
p.add_argument("--stack", required=True)
p.add_argument("--template", required=True)
p.add_argument("--parameters", required=True)
p.add_argument("--create", action="store_true", help="New stack; otherwise UPDATE")
a = p.parse_args()
with open(a.parameters) as f:
    parameters = json.load(f)
if "REPLACE" in json.dumps(parameters) or "example.com" in json.dumps(parameters):
    p.error("Replace all example values first")
name = "review-"+uuid.uuid4().hex[:12]
cmd = ["aws", "cloudformation", "create-change-set", "--stack-name", a.stack,
       "--change-set-name", name, "--change-set-type", "CREATE" if a.create else "UPDATE",
       "--template-body", "file://"+a.template, "--parameters", "file://"+a.parameters,
       "--capabilities", "CAPABILITY_IAM", "--output", "json"]
subprocess.run(cmd, check=True)
subprocess.run(["aws", "cloudformation", "wait", "change-set-create-complete",
                "--stack-name", a.stack, "--change-set-name", name], check=True)
subprocess.run(["aws", "cloudformation", "describe-change-set", "--stack-name", a.stack,
                "--change-set-name", name, "--output", "json"], check=True)
print("After review, execute: aws cloudformation execute-change-set --stack-name", a.stack,
      "--change-set-name", name)
