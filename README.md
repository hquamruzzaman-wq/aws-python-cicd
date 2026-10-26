# AWS Python CI CD project

A production-oriented reference implementation for a stateless Python API. GitHub Actions checks pull requests; AWS CodePipeline independently validates main, builds and scans an image, deploys staging, tests its exact revision, requests approval, then promotes the same digest to production.

The included Word guide contains the complete setup procedure, operating runbooks, security model, production acceptance checklist, and source listings for all scripts and workflows. Generated CloudFormation JSON is included in this repository; `infra/generate.py` is its maintainable source of truth.

## Local checks

Run from this directory with Python 3.12:

```bash
python -m unittest discover -s tests -v
python infra/generate.py
python scripts/validate_templates.py
bash -n scripts/bootstrap.sh
bash -n scripts/release.sh
```

## Deployment sequence

1. Create a private GitHub repository; commit these files and replace CODEOWNERS.
2. Choose an AWS account and region; authenticate with a short-lived SSO or role session.
3. Obtain a same-region ACM certificate covering both domains and a Route 53 public hosted zone.
4. Create and authorize an AWS CodeConnections GitHub connection; verify AVAILABLE status.
5. Pin a reviewed Python 3.12 slim image by digest and set GitHub variable PYTHON_BASE.
6. Run `scripts/bootstrap.sh` to create ECR and publish the tested, scanned initial image.
7. Review and deploy `infra/network.json`, which creates two NAT gateways and incurs cost.
8. Run `scripts/configure.py`, review its parameters, and create the platform change set with `scripts/deploy_stack.py`.
9. Review and execute that change set, confirm SNS subscription, and verify both initial services.
10. Enable branch protection; exercise the release pipeline, failure paths, alarms, and rollback before onboarding real traffic.

Follow the Word guide for exact commands, prerequisite permissions, and acceptance criteria. Do not substitute a mutable image tag for a digest.

## Boundaries and verification

This baseline uses one AWS account, one VPC, one cluster, and separate staging/production services and load balancers. It provides rolling deployment with ECS circuit-breaker and alarm rollback. It does not implement CodeDeploy blue/green, cross-account isolation, databases, authentication, multiregion recovery, or a signed SBOM.

Verified locally: 14 unit and operational tests, shell syntax, deterministic template generation, resource references, dependency cycles, and selected security invariants. Docker is unavailable in the authoring environment; container build, dependency audit, AWS template schema validation, and live AWS deployment have not been run here. The supplied CI and CodeBuild jobs execute build and vulnerability gates in your environment. Successful local checks do not establish production readiness.

Runtime requirements have exact versions and wheel hashes. GitHub actions use full commit SHAs. The scanner tool version is pinned but its transitive dependencies and the AWS managed build image are not hash-locked. Review scanner updates and the managed image under your organization's change controls. Refresh runtime locks and the base image digest together; security findings intentionally stop release.

## Main files

- `app/wsgi.py` and `gunicorn.conf.py`: API and production HTTP worker configuration.
- `.github/workflows/ci.yml`: PR and main checks with no AWS credentials.
- `infra/generate.py`: network, ECR foundation, platform and pipeline generator.
- `infra/*.json`: deployable CloudFormation templates.
- `scripts/bootstrap.sh`: first scanned image publication.
- `scripts/configure.py`: account-specific deployment parameters.
- `scripts/deploy_stack.py`: reviewable change sets.
- `scripts/release.sh`: release image build, tests, scans, and manifest.
- `scripts/scan_gate.py`: bounded basic ECR vulnerability gate.
- `scripts/smoke.py`: HTTPS readiness and exact release checks.
- `scripts/rollback.py`: preview and execute a known task-definition rollback.
- `scripts/teardown.py`: preview or delete stacks while preserving retained data.
- `scripts/validate_templates.py`: offline checks, not AWS schema validation.

## Official references

- https://docs.aws.amazon.com/codepipeline/latest/userguide/action-reference-ECS.html
- https://docs.aws.amazon.com/codepipeline/latest/userguide/connections-github.html
- https://docs.aws.amazon.com/codepipeline/latest/userguide/execution-modes.html
- https://docs.aws.amazon.com/AmazonECR/latest/userguide/image-scanning.html
- https://docs.aws.amazon.com/sns/latest/dg/sns-key-management.html
- https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-use-resource-based.html
- https://pypi.org/project/gunicorn/26.2.0/
- https://pypi.org/project/packaging/25.0/

## Disposable testing and full cleanup

Follow guide sections 21 and 22 for the full test sequence and cleanup acceptance checks. Use an isolated sandbox account and unique project name. Record every test-only prerequisite before creation. This cleanup permanently deletes retained images and every S3 artifact version.

```bash
export PROJECT=cicd-test-1010
export AWS_DEFAULT_REGION=us-east-1
export ACCOUNT_ID=YOUR_12_DIGIT_SANDBOX_ACCOUNT
python scripts/cleanup_test.py --project "$PROJECT" \
  --region "$AWS_DEFAULT_REGION" --account-id "$ACCOUNT_ID"
# Stop pipelines, active builds and traffic; review the inventory before execution.
python scripts/cleanup_test.py --project "$PROJECT" \
  --region "$AWS_DEFAULT_REGION" --account-id "$ACCOUNT_ID" \
  --execute --confirm "$PROJECT"
```

Keep work/PROJECT-cleanup.json for retries. Do not run production teardown first without preserving a complete cleanup inventory. The cleanup script removes stack resources, retained S3 buckets and versions, multipart uploads, ECR images, exact test task families, and the Container Insights performance log group. It schedules KMS deletion with the mandatory seven-day window. Remove newly created test-only certificates, DNS records or zones, connections, GitHub grants, and any extra resources using the guide's ownership record. Shared prerequisites remain with their existing owners. Verify service not-found responses and return after deferred deletions; do not assume an access error proves absence.

Updated local verification: 24 unit and operational tests, including ten cleanup tests with mocked AWS calls. No resources were provisioned during authoring; live AWS teardown and container tests require a sandbox rehearsal.
