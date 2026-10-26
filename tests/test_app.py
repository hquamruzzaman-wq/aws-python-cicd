import json
import unittest
from app.wsgi import application

class ApiTests(unittest.TestCase):
    def call(self, path="/", method="GET", request_id=""):
        result = {}
        def start(status, headers):
            result.update(status=status, headers=dict(headers))
        body = b"".join(application({"PATH_INFO": path, "REQUEST_METHOD": method,
                                   "HTTP_X_REQUEST_ID": request_id}, start))
        return result, body
    def test_health_routes(self):
        for path in ("/health/live", "/health/ready"):
            result, body = self.call(path)
            self.assertEqual(result["status"], "200 OK")
            self.assertEqual(json.loads(body), {"status": "ok"})
    def test_version_contract(self):
        result, body = self.call("/version")
        self.assertEqual(set(json.loads(body)), {"revision", "environment"})
        self.assertEqual(result["headers"]["Cache-Control"], "no-store")
    def test_404(self):
        self.assertEqual(self.call("/missing")[0]["status"], "404 Not Found")
    def test_reject_write(self):
        self.assertEqual(self.call(method="POST")[0]["status"], "405 Method Not Allowed")
    def test_head_no_body(self):
        result, body = self.call(method="HEAD")
        self.assertEqual(body, b"")
        self.assertGreater(int(result["headers"]["Content-Length"]), 0)
    def test_request_id(self):
        self.assertEqual(self.call(request_id="safe-id")[0]["headers"]["X-Request-ID"], "safe-id")
        for bad in ("bad\r\nheader", "a"*65):
            self.assertRegex(self.call(request_id=bad)[0]["headers"]["X-Request-ID"], r"^[0-9a-f]{32}$")

if __name__ == "__main__":
    unittest.main()
