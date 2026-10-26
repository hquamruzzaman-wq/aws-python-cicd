"""Destroy an isolated test deployment, including retained data. AWS CLI v2 required."""
import argparse
import json
import re
import subprocess
from pathlib import Path


def aws(region, *args, absent=()):
    result = subprocess.run(
        ['aws', *args, '--region', region, '--output', 'json', '--no-cli-pager'],
        text=True, capture_output=True, check=False)
    if result.returncode:
        if any(token in result.stderr for token in absent):
            return None
        raise RuntimeError(result.stderr.strip())
    return json.loads(result.stdout or '{}')


def exact_family(arn, family):
    return arn.rsplit('/', 1)[-1].rsplit(':', 1)[0] == family


def batches(items, size):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def empty_bucket(region, account, bucket):
    owner = ('--expected-bucket-owner', account)
    if aws(region, 's3api', 'head-bucket', '--bucket', bucket,
           *owner, absent=('(404)', 'NoSuchBucket')) is None:
        return
    # Read one API page, delete it, then read the first page again.
    # This avoids invalidating pagination markers while mutating the bucket.
    for _ in range(10000):
        data = aws(region, 's3api', 'list-object-versions', '--bucket', bucket,
                   *owner, '--max-keys', '500', '--no-paginate')
        objects = [{'Key': x['Key'], 'VersionId': x['VersionId']}
                   for x in data.get('Versions', []) + data.get('DeleteMarkers', [])]
        if not objects:
            data = aws(region, 's3api', 'list-objects-v2', '--bucket', bucket,
                       *owner, '--max-keys', '500', '--no-paginate')
            objects = [{'Key': x['Key']} for x in data.get('Contents', [])]
        if not objects:
            break
        result = aws(region, 's3api', 'delete-objects', '--bucket', bucket,
                     *owner, '--delete', json.dumps({'Objects': objects, 'Quiet': True}))
        if result.get('Errors'):
            raise RuntimeError('S3 object deletion failed: ' + json.dumps(result['Errors']))
    else:
        raise RuntimeError('Bucket did not empty; check active writers')
    for _ in range(10000):
        uploads = aws(region, 's3api', 'list-multipart-uploads', '--bucket', bucket,
                      *owner, '--max-uploads', '500', '--no-paginate').get('Uploads', [])
        if not uploads:
            break
        for upload in uploads:
            aws(region, 's3api', 'abort-multipart-upload', '--bucket', bucket,
                *owner, '--key', upload['Key'], '--upload-id', upload['UploadId'])
    else:
        raise RuntimeError('Multipart uploads did not drain')
    aws(region, 's3api', 'delete-bucket', '--bucket', bucket, *owner)
    if aws(region, 's3api', 'head-bucket', '--bucket', bucket,
           *owner, absent=('(404)', 'NoSuchBucket')) is not None:
        raise RuntimeError('Bucket still exists: ' + bucket)


def task_revisions(region, project, status):
    revisions = []
    for environment in ('staging', 'production'):
        family = project + '-' + environment
        data = aws(region, 'ecs', 'list-task-definitions',
                   '--family-prefix', family, '--status', status)
        revisions.extend(x for x in data['taskDefinitionArns'] if exact_family(x, family))
    return revisions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--region', required=True)
    parser.add_argument('--account-id', required=True)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--confirm')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z][a-z0-9-]{2,20}', args.project):
        parser.error('Invalid project name')
    if not re.fullmatch(r'\d{12}', args.account_id):
        parser.error('Expected 12 digit account ID')
    if args.execute and args.confirm != args.project:
        parser.error('--execute requires --confirm with the exact disposable project name')
    region, project, account = args.region, args.project, args.account_id
    if aws(region, 'sts', 'get-caller-identity')['Account'] != account:
        raise SystemExit('Account mismatch; no deletion performed')
    path = Path('work') / (project + '-cleanup.json')
    plan = json.loads(path.read_text()) if path.exists() else {
        'account': account, 'region': region, 'project': project, 'stacks': {}}
    if any(plan[key] != value for key, value in
           [('account', account), ('region', region), ('project', project)]):
        raise SystemExit('Saved inventory account, region or project mismatch')
    # Capture every stack before deleting any stack, including partially created ones.
    live = []
    for suffix in ('platform', 'network', 'foundation'):
        stack = project + '-' + suffix
        data = aws(region, 'cloudformation', 'describe-stacks', '--stack-name', stack,
                   absent=('does not exist',))
        if data and data['Stacks'][0]['StackStatus'] != 'DELETE_COMPLETE':
            stack_id = data['Stacks'][0]['StackId']
            resources = aws(region, 'cloudformation', 'list-stack-resources',
                            '--stack-name', stack_id)['StackResourceSummaries']
            previous = plan['stacks'].get(stack, {}).get('resources', [])
            merged = {x.get('PhysicalResourceId'): x for x in previous + resources
                      if x.get('PhysicalResourceId')}
            plan['stacks'][stack] = {'id': stack_id, 'resources': list(merged.values())}
            live.append(stack)
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(plan, indent=2))
    print(json.dumps(plan, indent=2))
    print('Also remove test-only prerequisites using the guide; shared prerequisites stay.')
    if not args.execute:
        print('Preview only. Saved inventory:', path)
        return
    for stack in live:
        aws(region, 'cloudformation', 'delete-stack', '--stack-name', plan['stacks'][stack]['id'])
        aws(region, 'cloudformation', 'wait', 'stack-delete-complete',
            '--stack-name', plan['stacks'][stack]['id'])
    resources = [x for entry in plan['stacks'].values() for x in entry['resources']]
    # Remove artifacts before scheduling their encryption keys for deletion.
    for item in resources:
        physical = item['PhysicalResourceId']
        if item['ResourceType'] == 'AWS::S3::Bucket':
            empty_bucket(region, account, physical)
        elif item['ResourceType'] == 'AWS::ECR::Repository':
            aws(region, 'ecr', 'delete-repository', '--repository-name', physical,
                '--registry-id', account, '--force', absent=('RepositoryNotFoundException',))
    for arn in task_revisions(region, project, 'ACTIVE'):
        aws(region, 'ecs', 'deregister-task-definition', '--task-definition', arn)
    for chunk in batches(task_revisions(region, project, 'INACTIVE'), 10):
        result = aws(region, 'ecs', 'delete-task-definitions', '--task-definitions', *chunk)
        if result.get('failures'):
            raise RuntimeError('Task deletion failed: ' + json.dumps(result['failures']))
    group = '/aws/ecs/containerinsights/' + project + '-cluster/performance'
    groups = aws(region, 'logs', 'describe-log-groups', '--log-group-name-prefix', group)
    if any(x['logGroupName'] == group for x in groups.get('logGroups', [])):
        aws(region, 'logs', 'delete-log-group', '--log-group-name', group)
    pending = []
    for item in resources:
        if item['ResourceType'] == 'AWS::KMS::Key':
            key = item['PhysicalResourceId']
            data = aws(region, 'kms', 'describe-key', '--key-id', key,
                       absent=('NotFoundException',))
            if data is None:
                continue
            if data['KeyMetadata']['KeyState'] != 'PendingDeletion':
                aws(region, 'kms', 'schedule-key-deletion', '--key-id', key,
                    '--pending-window-in-days', '7')
            pending.append(aws(region, 'kms', 'describe-key', '--key-id', key)['KeyMetadata'])
    plan['pending_keys'] = pending
    plan['cleanup_requested'] = True
    path.write_text(json.dumps(plan, indent=2))
    print('Stack deletion completed; retained test data purged. KMS keys pending deletion:')
    print(json.dumps(pending, indent=2))
    print('Complete the guide residual checks and prerequisite cleanup before closing the test.')


if __name__ == '__main__':
    main()
