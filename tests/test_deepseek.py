import json
from pathlib import Path
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

import server
import studio
from plugins.deepseek import credential


class ConnectionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.object(server, "DATA", Path(temp.name)))
        self.enterContext(patch.object(credential, "SERVICE", ("Quillcrew.Test." + uuid.uuid4().hex).encode()))
        with server.database() as db:
            db.execute("create table settings(key text primary key, value text)")

    @unittest.skipUnless(sys.platform == "darwin", "macOS Keychain")
    def test_page_operations_never_return_or_log_key(self):
        self.addCleanup(credential.clear)
        for key in ("example-test-key-one", "example-test-key-two"):
            state = studio.action(dict(op="deepseek_save", key=key))
            self.assertTrue(state["saved"])
            self.assertIsNone(state["check"])
            self.assertNotIn(key, json.dumps(state))
            self.assertEqual(credential.load(), key)
        with patch.object(studio, "model_text", side_effect=lambda selection,prompt,*a,**k:prompt.split("：")[-1]):
            self.assertTrue(studio.action(dict(op="deepseek_test"))["check"]["ok"])
        self.assertNotIn(b"example-test-key", (server.DATA / "board.sqlite").read_bytes())
        state = studio.action(dict(op="deepseek_clear"))
        self.assertFalse(state["saved"])
        self.assertIsNone(state["check"])

    def test_probe_needs_matching_live_receipt(self):
        with patch.object(credential,"exists",return_value=False), patch.object(studio,"model_text",return_value="OK"):
            state = studio.action(dict(op="deepseek_test"))
            self.assertFalse(state["check"]["ok"])
        with patch.object(credential,"exists",return_value=False), patch.object(studio,"model_text",side_effect=ValueError("认证失败")):
            state = studio.action(dict(op="deepseek_test"))
            self.assertFalse(state["check"]["ok"])
            self.assertEqual(state["check"]["message"], "认证失败")
