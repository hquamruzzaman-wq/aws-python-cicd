"""Cleanup safety and versioned-data failure paths, with no AWS calls."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    'cleanup', Path(__file__).resolve().parents[1] / 'scripts/cleanup_test.py')
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)


class CleanupTests(unittest.TestCase):
    def test_exact_family_excludes_similar_project(self):
        self.assertTrue(cleanup.exact_family('arn/task-definition/lab-staging:2', 'lab-staging'))
        self.assertFalse(cleanup.exact_family('arn/task-definition/lab-staging-other:2', 'lab-staging'))

    def test_access_denied_is_not_absence(self):
        result = subprocess.CompletedProcess([], 1, '', 'AccessDenied')
        with patch.object(cleanup.subprocess, 'run', return_value=result):
            with self.assertRaisesRegex(RuntimeError, 'AccessDenied'):
                cleanup.aws('us-east-1', 's3api', 'head-bucket', absent=('(404)',))

    def test_known_absence_is_retryable(self):
        result = subprocess.CompletedProcess([], 1, '', 'RepositoryNotFoundException')
        with patch.object(cleanup.subprocess, 'run', return_value=result):
            self.assertIsNone(cleanup.aws('us-east-1', 'ecr', 'delete-repository',
                                         absent=('RepositoryNotFoundException',)))

    def test_all_versions_markers_and_uploads_removed(self):
        replies = [{}, {'Versions': [{'Key': 'a', 'VersionId': '1'}],
                       'DeleteMarkers': [{'Key': 'a', 'VersionId': '2'}]},
                   {}, {}, {}, {'Uploads': [{'Key': 'b', 'UploadId': 'u'}]}, {}, {}, {}, None]
        with patch.object(cleanup, 'aws', side_effect=replies) as call:
            cleanup.empty_bucket('us-east-1', '123456789012', 'test-bucket')
        deletion = next(x.args for x in call.call_args_list if 'delete-objects' in x.args)
        payload = json.loads(deletion[deletion.index('--delete') + 1])
        self.assertEqual(payload['Objects'], [{'Key': 'a', 'VersionId': '1'},
                                              {'Key': 'a', 'VersionId': '2'}])
        self.assertTrue(any('abort-multipart-upload' in x.args for x in call.call_args_list))
        self.assertTrue(all('--expected-bucket-owner' in x.args for x in call.call_args_list))

    def test_object_errors_prevent_bucket_delete(self):
        replies = [{}, {'Versions': [{'Key': 'a', 'VersionId': '1'}]},
                   {'Errors': [{'Code': 'AccessDenied'}]}]
        with patch.object(cleanup, 'aws', side_effect=replies) as call:
            with self.assertRaisesRegex(RuntimeError, 'S3 object deletion failed'):
                cleanup.empty_bucket('us-east-1', '123456789012', 'test-bucket')
        self.assertFalse(any('delete-bucket' in x.args for x in call.call_args_list))

    def test_account_mismatch_stops_before_inventory(self):
        argv = ['cleanup', '--project', 'lab-test', '--region', 'us-east-1',
                '--account-id', '123456789012', '--execute', '--confirm', 'lab-test']
        with patch.object(sys, 'argv', argv), patch.object(cleanup, 'aws',
                return_value={'Account': '999999999999'}) as call:
            with self.assertRaisesRegex(SystemExit, 'Account mismatch'):
                cleanup.main()
        self.assertEqual(call.call_count, 1)

    def test_execute_needs_exact_confirmation(self):
        argv = ['cleanup', '--project', 'lab-test', '--region', 'us-east-1',
                '--account-id', '123456789012', '--execute']
        with patch.object(sys, 'argv', argv), patch.object(cleanup, 'aws') as call, \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                cleanup.main()
        call.assert_not_called()

    def test_preview_captures_all_stacks_without_mutations(self):
        argv = ['cleanup', '--project', 'lab-test', '--region', 'us-east-1',
                '--account-id', '123456789012']
        replies = [{'Account': '123456789012'}]
        for suffix in ('platform', 'network', 'foundation'):
            replies.extend([{'Stacks': [{'StackId': suffix, 'StackStatus': 'CREATE_COMPLETE'}]},
                            {'StackResourceSummaries': [{'PhysicalResourceId': suffix,
                              'ResourceType': 'AWS::S3::Bucket'}]}])
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(sys, 'argv', argv), patch.object(cleanup, 'aws',
                    side_effect=replies) as call, patch.object(cleanup, 'Path',
                    side_effect=lambda name: Path(folder) / name), \
                    contextlib.redirect_stdout(io.StringIO()):
                cleanup.main()
            plan = json.loads((Path(folder) / 'work/lab-test-cleanup.json').read_text())
        self.assertEqual(len(plan['stacks']), 3)
        self.assertFalse(any(any(str(arg).startswith(('delete-', 'schedule-', 'deregister-'))
                                for arg in x.args) for x in call.call_args_list))

    def test_inventory_complete_before_first_delete(self):
        argv = ['cleanup', '--project', 'lab-test', '--region', 'us-east-1',
                '--account-id', '123456789012', '--execute', '--confirm', 'lab-test']
        captured = []
        def fake(region, service, action, *args, **kwargs):
            if action == 'get-caller-identity':
                return {'Account': '123456789012'}
            if action == 'describe-stacks':
                return {'Stacks': [{'StackId': args[-1], 'StackStatus': 'CREATE_COMPLETE'}]}
            if action == 'list-stack-resources':
                captured.append(args[-1])
                return {'StackResourceSummaries': []}
            if action == 'delete-stack':
                self.assertEqual(len(captured), 3)
                raise RuntimeError('simulated deletion failure')
            self.fail('Unexpected action ' + action)
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(sys, 'argv', argv), patch.object(cleanup, 'aws', side_effect=fake), \
                    patch.object(cleanup, 'Path', side_effect=lambda name: Path(folder) / name), \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(RuntimeError, 'simulated deletion failure'):
                    cleanup.main()
            self.assertEqual(len(json.loads(
                (Path(folder) / 'work/lab-test-cleanup.json').read_text())['stacks']), 3)

    def test_retry_after_stacks_gone_keeps_pending_key(self):
        argv = ['cleanup', '--project', 'lab-test', '--region', 'us-east-1',
                '--account-id', '123456789012', '--execute', '--confirm', 'lab-test']
        plan = {'account': '123456789012', 'region': 'us-east-1', 'project': 'lab-test',
                'stacks': {'lab-test-platform': {'id': 'stack-id', 'resources': [
                    {'PhysicalResourceId': 'key-id', 'ResourceType': 'AWS::KMS::Key'}]}}}
        calls = []
        def fake(region, service, action, *args, **kwargs):
            calls.append(action)
            if action == 'get-caller-identity':
                return {'Account': '123456789012'}
            if action == 'describe-stacks':
                return None
            if action == 'list-task-definitions':
                return {'taskDefinitionArns': []}
            if action == 'describe-log-groups':
                return {'logGroups': []}
            if action == 'describe-key':
                return {'KeyMetadata': {'KeyId': 'key-id', 'KeyState': 'PendingDeletion'}}
            self.fail('Unexpected action ' + action)
        with tempfile.TemporaryDirectory() as folder:
            inventory = Path(folder) / 'work/lab-test-cleanup.json'
            inventory.parent.mkdir()
            inventory.write_text(json.dumps(plan))
            with patch.object(sys, 'argv', argv), patch.object(cleanup, 'aws', side_effect=fake), \
                    patch.object(cleanup, 'Path', side_effect=lambda name: Path(folder) / name), \
                    contextlib.redirect_stdout(io.StringIO()):
                cleanup.main()
            self.assertEqual(json.loads(inventory.read_text())['pending_keys'][0]['KeyId'], 'key-id')
        self.assertNotIn('schedule-key-deletion', calls)
        self.assertNotIn('delete-stack', calls)


if __name__ == '__main__':
    unittest.main()
