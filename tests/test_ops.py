import contextlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]

class ScanGateTests(unittest.TestCase):
    def run_gate(self, data=None, error='', elapsed=False):
        result=subprocess.CompletedProcess([], 1 if error else 0,
            stdout=json.dumps(data or {}),stderr=error)
        argv=['scan_gate.py','--repository','repo','--digest','sha256:abc','--timeout','1']
        times=[0,2] if elapsed else [0,0]
        with patch.object(sys,'argv',argv), patch('subprocess.run',return_value=result), \
             patch('time.monotonic',side_effect=times), contextlib.redirect_stdout(io.StringIO()):
            return runpy.run_path(str(ROOT/'scripts/scan_gate.py'),run_name='__main__')
    def test_clean_scan(self):
        self.run_gate({'imageScanStatus':{'status':'COMPLETE'},'imageScanFindings':{'findingSeverityCounts':{}}})
    def test_high_blocks(self):
        with self.assertRaisesRegex(SystemExit,'Image blocked'):
            self.run_gate({'imageScanStatus':{'status':'COMPLETE'},'imageScanFindings':{'findingSeverityCounts':{'HIGH':1}}})
    def test_missing_findings_blocks(self):
        with self.assertRaisesRegex(SystemExit,'Missing'):
            self.run_gate({'imageScanStatus':{'status':'COMPLETE'}})
    def test_failed_scan_blocks(self):
        with self.assertRaisesRegex(SystemExit,'failed'):
            self.run_gate({'imageScanStatus':{'status':'FAILED'}})
    def test_access_denied_blocks(self):
        with self.assertRaisesRegex(SystemExit,'AccessDenied'):
            self.run_gate(error='AccessDenied')
    def test_timeout_blocks(self):
        with self.assertRaisesRegex(SystemExit,'timed out'):
            self.run_gate(elapsed=True)

class SmokeTests(unittest.TestCase):
    def smoke(self, revision):
        class Response(io.BytesIO):
            url='https://api.example.test/version'
        def response(url, timeout):
            return Response(json.dumps({'status':'ok'} if url.endswith('/health/ready') else
                {'revision':revision,'environment':'staging'}).encode())
        with patch.object(sys,'argv',['smoke.py','--url','https://api.example.test',
             '--revision','wanted','--environment','staging','--attempts','1']), \
             patch('urllib.request.urlopen',side_effect=response),contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(ROOT/'scripts/smoke.py'),run_name='__main__')
    def test_exact_revision(self):
        self.smoke('wanted')
    def test_wrong_revision_blocks(self):
        with self.assertRaisesRegex(SystemExit,'identity mismatch'):
            self.smoke('old')

if __name__=='__main__':
    unittest.main()
