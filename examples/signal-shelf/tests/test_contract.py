import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen
from app import Handler, ThreadingHTTPServer


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = "http://127.0.0.1:" + str(cls.server.server_port)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def read(self, path):
        with urlopen(self.base + path, timeout=4) as reply:
            return reply.read()

    def test_all(self):
        self.assertEqual(len(json.loads(self.read("/api/projects"))), 2)

    def test_active(self):
        self.assertEqual([row["name"] for row in json.loads(self.read("/api/projects?status=active"))], ["Cedar"])

    def test_paused(self):
        self.assertEqual([row["name"] for row in json.loads(self.read("/api/projects?status=paused"))], ["Ember"])

    def test_invalid(self):
        with self.assertRaises(HTTPError) as error:
            self.read("/api/projects?status=bad")
        self.addCleanup(error.exception.close)
        self.assertEqual(error.exception.code, 400)

    def test_page(self):
        page = self.read("/").decode()
        for token in ('id="status"', 'id="projects"', '/api/projects', 'paused'):
            self.assertIn(token, page)
