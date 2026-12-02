import json
from pathlib import Path
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

import server
import studio


class ProjectFlow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.repo = base / "project"
        self.repo.mkdir()
        studio.git(self.repo, "init", "-b", "main")
        for name in ("web", "api"):
            (self.repo/name).mkdir()
            (self.repo/name/"old.txt").write_text("old\n")
        studio.git(self.repo, "add", ".")
        studio.make_commit(self.repo, "commit", "-m", "base")
        self.original = studio.git(self.repo, "rev-parse", "HEAD")
        data = base / "data"
        data.mkdir()
        self.enterContext(patch.object(server, "DATA", data))
        self.jobs = []
        self.enterContext(patch.object(server, "background", side_effect=lambda *args:self.jobs.append(args)))
        with server.database() as db:
            db.execute("create table settings(key text primary key, value text)")
            db.execute("create table tasks(id integer primary key, request_key text unique, body text)")
        project = studio.action(dict(op="project", path=str(self.repo), test=f"{sys.executable} -c 'print(42)'"))
        self.key = str(uuid.uuid4())
        self.request = dict(op="new", project=project["id"], raw="split", secretary="codex/gpt-6.1-terra", key=self.key)
        self.fid = studio.action(self.request)["id"]
        self.assertEqual(studio.action(self.request)["id"], self.fid)
        self.assertEqual(len(self.jobs), 1)
        self.run_model(dict(priority="P2", reason="常规", contract="shared", items=[
            dict(title=p, scope=p, goal="change file") for p in ("web", "api")]))
        items = self.flow()["items"]
        for i in items:
            i.update(agent="writer", profile=self.request["secretary"])
        self.send("edit", items=items, contract="shared")
        self.ids = [i["id"] for i in items]

    def flow(self):
        with server.database() as db:
            return studio.read(db,self.fid)

    def send(self, op, **kw):
        return studio.action(dict(op=op, id=self.fid, version=self.flow()["version"], **kw))

    def run_model(self, answer):
        fn,*args = self.jobs.pop(0)
        with patch.object(studio, "call_model", return_value=answer):
            fn(*args)

    def deliver(self, idx):
        self.send("approve",child=self.ids[idx])
        scope = ["web","api"][idx]
        self.run_model(dict(files=[dict(path=scope+"/old.txt",content="new\n")]))

    def test_office_step_is_scoped_to_origin_flow_and_child(self):
        cid = self.ids[0]
        other = self.flow()
        other["id"] = "other-project-message"
        with server.database() as db:
            studio.save(db, other)
        self.send("approve", child=cid)
        studio.change(self.fid, cid, "正在核对交付文件")
        rows = {(r["flow"], r["id"]): r for r in server.snapshot()["officeTasks"]}
        source = rows[self.fid, cid]
        self.assertEqual((source["agent"], source["state"]), ("writer", "run"))
        self.assertEqual(source["current"], "正在核对交付文件")
        self.assertEqual(source["updatedAt"], self.flow()["items"][0]["log"][-1]["time"])
        self.assertEqual(rows[other["id"], cid]["state"], "draft")

    def test_approved_project_role_survives_edit_and_rework(self):
        self.deliver(0)
        old=self.flow()["items"][0]["approval"]
        config=dict(id="writer",previous=server.DEFAULT_AGENTS[0],previousDefault="",name="前端审校",
                    brief="检查可访问性",skills=["读屏"],default="deepseek/headless-default")
        server.action("/api/agents/edit",config)
        self.assertEqual(self.flow()["items"][0]["approval"],old)
        self.send("revise",child=self.ids[0])
        self.deliver(0)
        item=self.flow()["items"][0]
        self.assertEqual(item["history"][0]["approval"],old)
        self.assertEqual(item["approval"]["role"]["defaultProfile"],config["default"])
        self.assertEqual(item["approval"]["role"]["name"],config["name"])
        self.assertEqual(item["approval"]["profile"],self.request["secretary"])

    def test_branches_review_integration_and_target_drift(self):
        for idx,cid in enumerate(self.ids):
            self.deliver(idx)
            self.assertIn("+new",self.send("diff",child=cid)["diff"])
            self.send("commit",child=cid)
        self.assertEqual(self.original,studio.git(self.repo,"rev-parse","HEAD"))
        self.send("test")
        fn,*args=self.jobs.pop(0)
        fn(*args)
        self.assertEqual(self.flow()["state"],"tested")
        (self.repo/"mine.txt").write_text("user change")
        with self.assertRaises(ValueError):
            self.send("merge")
        self.assertEqual((self.repo/"mine.txt").read_text(),"user change")
        (self.repo/"mine.txt").unlink()
        self.send("merge")
        self.assertEqual((self.repo/"api/old.txt").read_text(),"new\n")
        with self.assertRaises(ValueError):
            self.send("merge")

    def test_notes_are_anchored_to_frozen_deliveries(self):
        cid = self.ids[0]
        self.deliver(0)
        first = self.send("diff", child=cid)
        row, anchor = next((r, a) for r, a in first["anchors"].items() if a["side"] == "new")
        self.assertEqual((anchor["path"], anchor["line"]), ("web/old.txt", 1))
        args = dict(child=cid, row=row, attempt=1, digest=first["digest"], text="Please capitalize")
        for invalid in (dict(row=0), dict(attempt=2), dict(digest="stale")):
            with self.assertRaises(ValueError):
                self.send("note", **(args | invalid))
        self.send("note", **args)
        with self.assertRaisesRegex(ValueError, "批注"):
            self.send("commit", child=cid)
        original = self.flow()["items"][0]
        # An unrelated local edit must not rewrite a saved review or seed a retry.
        Path(original["work"], "web/old.txt").write_text("external")
        self.assertEqual(self.send("diff", child=cid)["digest"], first["digest"])
        self.send("revise", child=cid)
        self.send("approve", child=cid)
        fn, *job_args = self.jobs.pop()
        with patch.object(studio, "call_model", return_value={"files": [
                {"path": "web/old.txt", "content": "NEW"}]}) as model:
            fn(*job_args)
            request = json.loads(model.call_args.args[1].rsplit("\n", 1)[1])
        self.assertEqual(request["files"]["web/old.txt"], "new\n")
        self.assertEqual(request["reviewNotes"][0]["code"], "new")
        self.assertEqual(self.send("diff", child=cid, attempt=1), first)
        delta = self.send("diff", child=cid, attempt=2, mode="changes")
        self.assertIn("-new\n+NEW", delta["diff"])
        with self.assertRaisesRegex(ValueError, "批注"):
            self.send("commit", child=cid)
        self.send("resolve_note", child=cid, attempt=2, note=original["notes"][0]["id"])
        self.send("commit", child=cid)

    def test_inbox_only_offers_actionable_project_tasks(self):
        tasks = self.flow()["items"]
        tasks[1]["depends"] = [self.ids[0]]
        self.send("edit", items=tasks, contract="shared")
        def kinds():
            return [r["kind"] for r in server.snapshot()["attention"]]
        self.assertEqual(kinds(), ["待我审批"])
        self.deliver(0)
        self.assertEqual(kinds(), ["待审 Diff"])
        self.send("commit", child=self.ids[0])
        self.assertEqual(kinds(), ["待我审批"])
        self.send("approve", child=self.ids[1])
        self.run_model(dict(files=[]))
        self.assertEqual(kinds(), ["执行受阻"])

    def test_dependencies_and_disabled_connection(self):
        tasks=self.flow()["items"]
        tasks[1]["depends"]=[self.ids[0]]
        self.send("edit",items=tasks,contract="shared")
        with self.assertRaisesRegex(ValueError,"上游"):
            self.send("approve",child=self.ids[1])
        tasks[0]["depends"]=[self.ids[1]]
        with self.assertRaisesRegex(ValueError,"成环"):
            self.send("edit",items=tasks,contract="shared")
        studio.action(dict(op="connections",disabled=["codex"],defaults={}))
        with self.assertRaisesRegex(ValueError,"停用"):
            self.send("approve",child=self.ids[0])

    def test_scope_retry_and_unreviewed_files(self):
        cid=self.ids[0]
        self.send("approve",child=cid)
        self.run_model(dict(files=[dict(path="api/old.txt",content="bad")]))
        self.assertEqual(self.flow()["items"][0]["state"],"error")
        self.send("revise",child=cid)
        self.deliver(0)
        item=self.flow()["items"][0]
        self.assertEqual(item["attempt"],2)
        self.assertEqual(len(item["history"]),1)
        work=Path(item["work"])
        (work/"web/extra.txt").write_text("unreviewed")
        with self.assertRaisesRegex(ValueError,"未审阅"):
            self.send("commit",child=cid)
        (work/"web/link").symlink_to(self.repo/"api/old.txt")
        with self.assertRaises(ValueError):
            studio.apply_files(work,"web",[dict(path="web/link",content="no")])

    def test_stale_approval_and_restart(self):
        self.send("approve",child=self.ids[0])
        with self.assertRaises(ValueError):
            studio.action(dict(op="approve", id=self.fid, version=1,child=self.ids[0]))
        self.assertEqual(len(self.jobs),1)
        with server.database() as db:
            studio.recover(db)
        self.assertEqual(self.flow()["items"][0]["state"],"error")

    def test_new_secretary_preserves_manual_assignment(self):
        original = self.flow()["items"]
        other = next(p["id"] for p in studio.profiles() if p["plugin"] == "zcode")
        self.send("replan", secretary=other)
        self.run_model(dict(priority="P1", reason="新建议", contract="新约定",
                            items=[dict(title="one", scope="web", goal="new")]))
        flow = self.flow()
        self.assertEqual(flow["items"], original)
        self.assertEqual(flow["contract"], "shared")
        self.assertEqual(flow["suggestion"]["contract"], "新约定")
        self.assertEqual(flow["secretary"], other)

    def test_failed_integration_preserves_base_and_allows_rework(self):
        with server.database() as db:
            flow = studio.read(db,self.fid)
            flow["project"]["test"] = [sys.executable, "-c", "import sys; print('failed check'); sys.exit(1)"]
            studio.save(db, flow)
        for idx,cid in enumerate(self.ids):
            self.deliver(idx)
            self.send("commit",child=cid)
        self.send("test")
        fn,*args = self.jobs.pop()
        fn(*args)
        self.assertEqual(self.flow()["state"], "failed")
        self.assertIn("failed check", self.flow()["output"])
        with self.assertRaises(ValueError):
            self.send("merge")
        self.assertEqual(studio.git(self.repo,"rev-parse","HEAD"), self.original)
        self.send("revise",child=self.ids[0])
        self.assertEqual(self.flow()["items"][0]["state"], "draft")
