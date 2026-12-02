import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import server


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        data = patch.object(server, "DATA", Path(temp.name))
        data.start()
        self.addCleanup(data.stop)
        self.jobs = []
        jobs = patch.object(server, "background", side_effect=lambda *args: self.jobs.append(args))
        jobs.start()
        self.addCleanup(jobs.stop)
        with server.database() as db:
            db.execute("create table tasks(id integer primary key, request_key text unique, body text)")
            db.execute("create table settings(key text primary key, value text)")

    def message(self):
        body = {"key": str(uuid.uuid4()), "text": "整理材料", "attachments": [{"name": "资料.txt", "text": "第一段"}]}
        task_id = server.action("/api/message", body)["id"]
        self.assertEqual(task_id, server.action("/api/message", body)["id"])
        self.assertEqual(len(self.jobs), 1)
        return task_id

    def pending(self):
        task_id = self.message()
        card = {"title": "整理材料", "intent": "task", "priority": "P2 常规", "reason": "常规",
                "plan": "提取材料重点", "agent": "writer"}
        with patch.object(server, "interpret", return_value=card):
            job, *arguments = self.jobs.pop(0)
            job(*arguments)
        return task_id

    def edit_writer(self, **overrides):
        state = server.snapshot()
        current = next(a for a in state["agents"] if a["id"] == "writer")
        body = dict(id="writer", previous=current, previousDefault=state["defaults"].get("writer",""),
                    name="编辑", brief="核对数据", skills=["校验"], default="codex/gpt-6.1-terra")
        server.action("/api/agents/edit", dict(body, **overrides))
        return body

    def test_edit_keeps_running_configuration_and_routes_next_text_approval(self):
        first = self.pending()
        server.action("/api/task", dict(action="approve", id=first, version=0, plugin="zcode"))
        old = server.snapshot()["tasks"][0]["runs"][0]
        self.jobs.clear()
        self.edit_writer()
        self.assertEqual(server.snapshot()["tasks"][0]["runs"],[old])
        self.assertEqual(old["role"]["name"], "文档助理")
        self.assertEqual(old["role"]["defaultProfile"], "")
        new = self.pending()
        server.action("/api/task", dict(action="approve",id=new,version=0,plugin="codex",profile="codex/gpt-6.1-terra"))
        _,tid,plugin,approved=self.jobs.pop()
        self.assertEqual(plugin[0],server.plugins()["codex"][0])
        self.assertEqual(approved["agent"]["skills"],["校验"])
        self.assertEqual(approved["agent"]["brief"],"核对数据")
        self.assertEqual(approved["agent"]["defaultProfile"],"codex/gpt-6.1-terra")
        fake = server.DATA / "adapter.py"
        fake.write_text('import json,sys\nr=json.load(sys.stdin)\nprint(json.dumps(dict(type="session",session="probe",model=r["model"])))\nprint(json.dumps(dict(type="result",text=r["prompt"])))')
        server.executor_job(tid,("fixture",fake),approved)
        card=server.snapshot()["tasks"][0]
        self.assertEqual(card["model"], "gpt-6.1-terra")
        self.assertIn("核对数据",card["result"])

    def test_edit_rejects_stale_and_invalid_configuration_atomically(self):
        first=self.edit_writer()
        with self.assertRaisesRegex(ValueError,"重新打开"):
            server.action("/api/agents/edit",first)
        with self.assertRaises(ValueError):
            self.edit_writer(name="研究助理",default="")
        with self.assertRaises(ValueError):
            self.edit_writer(skills=["a"]*9,default="")
        with self.assertRaises(ValueError):
            self.edit_writer(default="unknown/profile")
        state=server.snapshot()
        self.assertEqual(state["defaults"]["writer"],first["default"])
        self.assertEqual(state["agents"][0]["skills"],first["skills"])
        with self.assertRaisesRegex(ValueError,"重新打开"):
            server.studio.action(dict(op="connections",previousDefaults={},previousDisabled=[],defaults={},disabled=[]))

    def test_removal_retains_history_and_allows_reassignment(self):
        tid = self.pending()
        for phase in ("connecting", "run"):
            server.update(tid, "执行中", state=phase, session="keep-session")
            with self.assertRaisesRegex(ValueError, "整理材料"):
                server.action("/api/agents/remove", {"id":"writer"})
        server.update(tid, "上轮失败", state="exec_error")
        prior = server.snapshot()["tasks"][0]
        for _ in range(2):
            server.action("/api/agents/remove", {"id":"writer"})
        self.assertEqual(server.snapshot()["tasks"][0], prior)
        record = server.action("/api/agents/history", {"id":"writer"})["records"][0]
        self.assertEqual(record["session"], "keep-session")
        self.assertEqual(record["log"], prior["log"])
        self.assertEqual(len(server.snapshot()["archivedAgents"]), 1)
        with self.assertRaisesRegex(ValueError,"在岗"):
            server.action("/api/task", dict(id=tid,version=0,action="approve",plugin="zcode"))
        server.action("/api/task",dict(id=tid,version=0,action="edit",agent="analyst",plan="重试",priority="P2 常规"))
        self.assertEqual(server.snapshot()["tasks"][0]["agent"], "analyst")
        self.assertEqual(server.action("/api/agents/history", {"id":"writer"})["records"][0],record)
        current = server.snapshot()["agents"]
        with self.assertRaises(ValueError):
            server.action("/api/agents",dict(previous=current,agents=current+[server.DEFAULT_AGENTS[0]]))

    def test_project_work_blocks_removal_and_protects_old_sessions(self):
        with server.database() as db:
            flow = dict(id="flow1",state="draft",raw="项目",secretary="codex",project={"path":"/project"},
                        version=3,items=[dict(id="child",title="实现后端",agent="writer",state="run",session="dsh-1",log=[])])
            server.studio.save(db,flow)
        with self.assertRaisesRegex(ValueError,"实现后端"):
            server.action("/api/agents/remove",{"id":"writer"})
        with server.database() as db:
            flow["items"][0]["state"]="committed"
            server.studio.save(db,flow)
            server.save_setting(db, "studioDefaults", {"writer":"codex","analyst":"zcode"})
        server.action("/api/agents/remove",{"id":"writer"})
        state=server.studio.action({"op":"state"})
        self.assertEqual(state["flows"][0],flow)
        self.assertEqual(state["defaults"],{"analyst":"zcode"})
        self.assertEqual(server.action("/api/agents/history",{"id":"writer"})["records"][0]["session"],"dsh-1")

    def test_last_worker_can_be_removed_during_secretary_planning(self):
        tid=self.message()
        with self.assertRaisesRegex(ValueError,"秘书"):
            server.action("/api/agents/remove",{"id":"secretary"})
        for agent in server.DEFAULT_AGENTS:
            server.action("/api/agents/remove",{"id":agent["id"]})
        server.update(tid,"旧秘书回复",agent="writer",state="wait")
        self.assertEqual(server.snapshot()["tasks"][0]["agent"],"")
        new=server.action("/api/message",{"key":str(uuid.uuid4()),"text":"新留言"})
        with server.database() as db:
            self.assertEqual(server.read_task(db,new["id"])["agent"],"")

    def test_disable_and_approve_once(self):
        task_id = self.pending()
        approval = {"action": "approve", "id": task_id, "version": 0, "plugin": "zcode"}
        server.action("/api/plugin", {"plugin": ""})
        with self.assertRaises(ValueError):
            server.action("/api/task", approval)
        self.assertEqual(self.jobs, [])
        server.action("/api/plugin", {"plugin": "zcode"})
        server.action("/api/task", approval)
        with self.assertRaises(ValueError):
            server.action("/api/task", approval)
        self.assertEqual(len(self.jobs), 1)
        self.assertEqual(self.jobs[0][-1]["attachments"][0]["text"], "第一段")

    def test_executor_events_result_and_acceptance(self):
        task_id = self.pending()
        adapter = server.DATA / "test_adapter.py"
        lines = [
            {"type": "session", "session": "test-session", "model": "test-model"},
            {"type": "progress", "message": "正在处理材料"},
            {"type": "result", "text": "交付结果"},
        ]
        adapter.write_text("import sys\nsys.stdin.read()\n" + "".join(f"print({json.dumps(line, ensure_ascii=False)!r})\n" for line in lines))
        with patch.object(server, "plugins", return_value={"sample": ("测试插件", adapter)}):
            server.action("/api/plugin", {"plugin": "sample"})
            server.action("/api/task", {"action": "approve", "id": task_id, "version": 0, "plugin": "sample"})
            job, *arguments = self.jobs.pop(0)
            job(*arguments)
        task = server.snapshot()["tasks"][0]
        self.assertEqual(task["state"], "review")
        self.assertEqual(task["session"], "test-session")
        self.assertEqual(task["attachments"], ["资料.txt"])
        self.assertIn("正在处理材料", [entry["text"] for entry in task["log"]])
        self.assertEqual((server.directory(task_id) / "结果.md").read_text(), "交付结果")
        server.action("/api/task", {"action": "accept", "id": task_id, "version": 1})
        self.assertEqual(server.snapshot()["tasks"][0]["state"], "done")

    def test_stale_task_and_office_updates_are_rejected(self):
        task_id = self.pending()
        server.action("/api/task", {"action": "edit", "id": task_id, "version": 0, "plan": "提取一句重点",
                                   "agent": "analyst", "priority": "P1 优先"})
        with self.assertRaises(ValueError):
            server.action("/api/task", {"action": "approve", "id": task_id, "version": 0, "plugin": "zcode"})
        old = server.snapshot()["agents"]
        agents = old + [{"id": "tester", "name": "质检助理", "type": "analysis", "seat": 3,
                         "brief": "核对交付物", "skills": ["校验"]}]
        server.action("/api/agents", {"agents": agents, "previous": old})
        with self.assertRaises(ValueError):
            server.action("/api/agents", {"agents": agents, "previous": old})
        self.assertEqual(server.snapshot()["agents"][-1]["skills"], ["校验"])
