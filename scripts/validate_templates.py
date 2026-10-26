"""Offline structure, reference, cycle and safety checks. Not an AWS schema validator."""
import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("generator", ROOT/"infra/generate.py")
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)
PSEUDO = {"AWS::AccountId", "AWS::Region", "AWS::Partition", "AWS::StackName", "AWS::StackId",
          "AWS::URLSuffix", "AWS::NoValue", "AWS::NotificationARNs"}

def dependencies(value):
    found = set()
    if isinstance(value, dict):
        if "Ref" in value:
            found.add(value["Ref"])
        if "Fn::GetAtt" in value:
            target = value["Fn::GetAtt"]
            found.add(target[0] if isinstance(target, list) else target.split('.')[0])
        if "Fn::Sub" in value:
            expr = value["Fn::Sub"]
            text = expr if isinstance(expr, str) else expr[0]
            overrides = set() if isinstance(expr,str) else set(expr[1])
            found |= {m.split('.')[0] for m in re.findall(r"\$\{([^!][^}]*)\}",text) if m not in overrides}
        for item in value.values():
            found |= dependencies(item)
    elif isinstance(value, list):
        for item in value:
            found |= dependencies(item)
    return found

for name, make in (("network", generator.network), ("foundation", generator.foundation), ("platform", generator.platform)):
    path = ROOT/"infra"/(name+".json")
    data = json.loads(path.read_text())
    assert data == make(), f"Regenerate stale {path}"
    assert path.stat().st_size < 51200, "Template needs S3 transport"
    available = set(data["Resources"])|set(data["Parameters"])|PSEUDO
    assert not dependencies(data)-available, dependencies(data)-available
    edges = {}
    for logical, resource in data["Resources"].items():
        refs = dependencies(resource)&set(data["Resources"])
        explicit = resource.get("DependsOn", [])
        refs |= set([explicit] if isinstance(explicit,str) else explicit)
        edges[logical] = refs
    def visit(node, chain):
        assert node not in chain, f"Circular dependency: {chain} -> {node}"
        for child in edges[node]:
            visit(child,chain+[node])
    for node in edges:
        visit(node, [])
    print(f"PASS {name}: {len(data['Resources'])} resources; references, cycles and generation match")

resources = generator.platform()["Resources"]
for env in ("Staging", "Production"):
    task=resources[env+"Task"]["Properties"]["ContainerDefinitions"][0]
    service=resources[env+"Service"]["Properties"]
    assert task["ReadonlyRootFilesystem"] and task["User"]=="10001:10001"
    assert service["DesiredCount"]>=2
    assert service["NetworkConfiguration"]["AwsvpcConfiguration"]["AssignPublicIp"]=="DISABLED"
    assert service["DeploymentConfiguration"]["DeploymentCircuitBreaker"]["Rollback"]
    assert service["DeploymentConfiguration"]["Alarms"]["Rollback"]
    assert resources[env+"Https"]["Properties"]["Protocol"]=="HTTPS"
pipeline=resources["Pipeline"]["Properties"]
assert pipeline["ExecutionMode"]=="QUEUED"
assert [s["Name"] for s in pipeline["Stages"]]==[
    "Source","BuildAndScan","DeployStaging","VerifyStaging","ApproveProduction","DeployProduction","VerifyProduction"]
for env in ("Staging","Production"):
    stage=next(s for s in pipeline["Stages"] if s["Name"]=="Deploy"+env)
    assert stage["Actions"][0]["InputArtifacts"]==[{"Name":"Release"}]
for resource in resources.values():
    if resource["Type"]=="AWS::IAM::Role":
        for policy in resource["Properties"].get("Policies",[]):
            for stmt in policy["PolicyDocument"]["Statement"]:
                assert stmt["Action"] != "*", "Unrestricted role action"
print("PASS security and release invariants")
