import io
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import plugin_install
import server
import studio


def archive(files):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as out:
        for name, contents in files:
            out.writestr(name, contents)
    return result.getvalue()


class InstallTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.data = Path(folder)
        self.enterContext(patch.object(server, "DATA", self.data))
        self.manifest = dict(id="sample-harness", name="Sample Harness", protocol=1, entry="runtime/adapter.py")
        with server.database() as db:
            db.execute("create table settings(key text primary key, value text)")

    def install(self, raw):
        return plugin_install.install(raw, self.data/"plugins", server.ROOT/"plugins")

    def sample(self, prefix=""):
        program = """import json,sys
r=json.load(sys.stdin)
print(json.dumps(dict(type='session',session='sample-session',model=r['model'])))
print(json.dumps(dict(type='result',text=r['model'])))
"""
        return archive([(prefix+"plugin.json", json.dumps(self.manifest)),(prefix+"runtime/adapter.py",program)])

    def test_install_register_and_dispatch_exact_requested_id(self):
        raw = self.sample("bundle/")
        result = self.install(raw)
        self.assertEqual(result["id"], "sample-harness")
        self.assertTrue(any(p["id"] == result["id"] for p in studio.action(dict(op="harnesses"))["harnesses"]))
        model = "vendor/family:v2.1"
        body = dict(op="add_model", plugin=result["id"], model=model)
        key = studio.action(body)["id"]
        self.assertEqual(studio.action(body)["id"], key)
        selected = studio.profile(key)
        self.assertEqual(studio.model_text(selected,"probe",self.data,lambda *a,**kw:None), model)
        self.assertEqual(sum(p["id"] == key for p in studio.profiles()), 1)
        with self.assertRaisesRegex(ValueError,"同名"):
            self.install(raw)

    def test_refuse_incomplete_packages_and_collisions(self):
        for name in ("../outside", "/etc/config", "inner/../../bad"):
            with self.assertRaises(ValueError):
                self.install(archive([(name, "data")]))
        symlink = zipfile.ZipInfo("link")
        symlink.external_attr = (stat.S_IFLNK|0o777)<<16
        with self.assertRaises(ValueError):
            self.install(archive([(symlink,"outside")]))
        with self.assertRaises(ValueError):
            self.install(archive([("plugin.json", json.dumps(self.manifest))]))
        self.manifest["id"]="zcode"
        with self.assertRaisesRegex(ValueError,"同名"):
            self.install(self.sample())
        self.assertEqual(list((self.data/"plugins").iterdir()), [])

    def test_manifest_capabilities_and_model_receipt(self):
        self.assertEqual(plugin_install.capabilities({}), {"connectionTest":"none", "cancel":False,
                                                          "resume":False, "quotaReport":False})
        self.manifest["capabilities"] = {"connectionTest":"session", "resume":"yes"}
        with self.assertRaisesRegex(ValueError, "能力声明"):
            self.install(self.sample())
        self.manifest["capabilities"] = {"connectionTest":"none", "resume":True}
        installed = self.install(self.sample())
        entry = next(h for h in studio.harnesses() if h["id"] == installed["id"])
        self.assertTrue(entry["declared"] and entry["capabilities"]["resume"])
        key = studio.action(dict(op="add_model", plugin=entry["id"],model="custom"))["id"]
        with self.assertRaisesRegex(ValueError, "未声明"):
            studio.action(dict(op="probe", profile=key))
        with patch.object(studio,"model_text", return_value="wrong"):
            self.assertFalse(studio.action(dict(op="probe", profile="codex/gpt-6.1-terra"))["ok"])

    def test_quota_event_is_gated_on_manifest(self):
        model = "test-quota"
        self.manifest["models"] = [model]
        self.manifest["entry"] = "quota.py"
        self.manifest["capabilities"] = {"quotaReport": True}
        program = ('import sys,json\njson.load(sys.stdin)\n'
                   'print(json.dumps({"type":"quota","status":"exhausted"}))\n'
                   'print(json.dumps({"type":"error","message":"quota exhausted"}))')
        self.install(archive([("plugin.json",json.dumps(self.manifest)),("quota.py",program)]))
        selection = studio.profile(self.manifest["id"]+"/"+model)
        for enabled in (True, False):
            selection["capabilities"]["quotaReport"] = enabled
            events = []
            with self.assertRaisesRegex(ValueError, "quota exhausted"):
                studio.model_text(selection,"test",self.data,lambda msg,**kw:events.append(kw))
            self.assertEqual([e["quota"]["status"] for e in events], ["exhausted"] if enabled else [])

    def test_model_input_and_disabled_plugin(self):
        for invalid in ("", "-m", "one\ntwo", "x"*121):
            with self.assertRaises(ValueError):
                studio.action(dict(op="add_model",plugin="codex",model=invalid))
        with self.assertRaises(ValueError):
            studio.action(dict(op="add_model",plugin="missing",model="m"))
        key=studio.action(dict(op="add_model",plugin="deepseek",model="my-model"))["id"]
        with server.database() as db:
            server.save_setting(db,"studioDisabled",["deepseek"])
            with self.assertRaisesRegex(ValueError,"停用"):
                studio.enabled(db,key)
