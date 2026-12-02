"""Loopback message board. Models run only through the secretary and executor adapters."""
import argparse
import fcntl
import json
import mimetypes
import os
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

sys.modules.setdefault("server", sys.modules[__name__])
import studio
import plugin_install

from secretary import PRIORITIES, interpret

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "页面原型"
DATA = Path(os.environ.get("AI_BOARD_DATA_DIR", ROOT / "本机数据")).resolve()
LOCK = threading.RLock()
DEFAULT_AGENTS = [
    {"id": "writer", "name": "文档助理", "type": "writing", "brief": "整理简报、会议纪要与文档。", "seat": 1},
    {"id": "analyst", "name": "研究助理", "type": "analysis", "brief": "分析资料，归纳结论与依据。", "seat": 2},
]
STATIC = {"index.html", "agents.js", "office.js", "agents.css", "office.css", "studio.html", "studio.js", "studio.css", "agent-config.js", "harness-manager.js", "workspace.css", "workspace-icons.js"}


def stamp():
    return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")


def note(task, message):
    task["current"] = message
    task["log"].append({"time": stamp(), "text": message})


def required(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("输入为空或超过长度限制")
    return value.strip()


def plugins():
    found = {}
    for path in [*sorted((ROOT / "plugins").glob("*/plugin.json")), *sorted((DATA / "plugins").glob("*/plugin.json"))]:
        try:
            info = json.loads(path.read_text())
            plugin_install.capabilities(info)
            entry = (path.parent / info["entry"]).resolve()
            if (info["protocol"] == 1 and info["id"] == path.parent.name
                    and re.fullmatch(r"[a-z0-9_-]+", info["id"])
                    and info["id"] not in found and entry.is_relative_to(path.parent.resolve()) and entry.is_file()):
                found[info["id"]] = (required(info["name"], 80), entry)
        except (KeyError, ValueError, OSError, TypeError):
            continue
    return found


@contextmanager
def database():
    with LOCK:
        db = sqlite3.connect(DATA / "board.sqlite")
        try:
            with db:
                yield db
        finally:
            db.close()


def setting(db, key, fallback):
    row = db.execute("select value from settings where key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else fallback


def save_setting(db, key, value):
    db.execute("insert or replace into settings values(?,?)", (key, json.dumps(value, ensure_ascii=False)))


def persist(db, task):
    db.execute("update tasks set body=? where id=?", (json.dumps(task, ensure_ascii=False), task["id"]))


def read_task(db, tid):
    row = db.execute("select body from tasks where id=?", (tid,)).fetchone()
    if not row:
        raise ValueError("任务不存在")
    return json.loads(row[0])


def update(tid, message, **changes):
    with database() as db:
        task = read_task(db, tid)
        if message != task["current"]:
            note(task, message)
        if "agent" in changes and not any(a["id"] == changes["agent"] for a in setting(db, "agents", DEFAULT_AGENTS)):
            changes["agent"] = ""
        task.update(changes)
        if task["state"] == "done" and not task.get("approvals"):
            agent = next((a for a in setting(db, "agents", DEFAULT_AGENTS) if a["id"] == task["agent"]), None)
            if agent:
                task["closedRole"] = dict(agent, defaultProfile=setting(db, "studioDefaults", {}).get(agent["id"], ""))
        persist(db, task)


def directory(tid):
    target = DATA / "任务" / str(tid)
    target.mkdir(parents=True, exist_ok=True)
    return target


def secretary_job(tid, raw, agents, attachments):
    try:
        card = interpret(raw, agents, directory(tid), attachments)
        state = {"task": "wait", "clarify": "clarify", "memo": "done", "answer": "done"}[card.pop("intent")]
        message = {"wait": "ChatGPT 已提交任务卡，等待审批", "clarify": "ChatGPT 等待你补充信息",
                   "done": "ChatGPT 已处理留言"}[state]
        update(tid, message, **card, state=state)
    except Exception as error:
        update(tid, str(error)[:400], state="plan_error")


def stop_group(proc, sig):
    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        pass


def executor_job(tid, plugin, approval):
    try:
        name, entry = plugin
        prompt = ("请执行这张已经人工审批的任务卡。依据执行说明和会话内提供的材料完成交付。"
                  "若缺少必要信息，请明确指出。直接返回交付文本，留言板会将其保存为文件。\n"
                  + json.dumps({"执行说明": approval["plan"], "原留言": approval["raw"], "附件": approval["attachments"],
                                "角色": approval["agent"]["brief"],
                                "技能": approval["agent"].get("skills", [])}, ensure_ascii=False))
        update(tid, f"正在连接 {name}")
        # Local installed plugins are trusted code. Pass the task through stdin.
        with subprocess.Popen([sys.executable, str(entry)], cwd=directory(tid), text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              start_new_session=True) as proc:
            timer = threading.Timer(650, stop_group, args=(proc, signal.SIGKILL))
            timer.start()
            try:
                request = {"action": "run", "prompt": prompt}
                if approval.get("model"):
                    request["model"] = approval["model"]
                proc.stdin.write(json.dumps(request, ensure_ascii=False))
                proc.stdin.close()
                result = None
                for line in proc.stdout:
                    event = json.loads(line)
                    kind = event["type"]
                    if kind == "session":
                        model = required(event["model"], 120)
                        if approval.get("model") and model != approval["model"]:
                            raise ValueError("执行会话的模型与审批配置不符")
                        update(tid, "执行会话已建立 · " + model, state="run", session=required(event["session"], 200), model=model)
                    elif kind == "progress":
                        update(tid, required(event["message"], 800))
                    elif kind == "result":
                        result = required(event["text"], 2_000_000)
                    elif kind == "error":
                        raise RuntimeError(str(event.get("message", "插件报告错误"))[:400])
                if proc.wait() or result is None:
                    raise RuntimeError("执行插件已退出，未收到完整结果")
            finally:
                if proc.poll() is None:
                    stop_group(proc, signal.SIGKILL)
                timer.cancel()
        (directory(tid) / "结果.md").write_text(result, encoding="utf-8")
        update(tid, "执行结果已保存，等待验收", state="review", result=result)
    except Exception as error:
        update(tid, str(error)[:400], state="exec_error")


def background(function, *args):
    threading.Thread(target=function, args=args, daemon=True).start()


def public_task(body):
    task = json.loads(body)
    task["attachments"] = [item["name"] for item in task.get("attachments", [])]
    task["runs"] = [{"role": a["agent"], "profile": a.get("profile") or a["plugin"], "at": a.get("at")}
                    for a in task.pop("approvals", [])]
    return task


def snapshot():
    with database() as db:
        project_flows = studio.flows(db)
        return {"defaults": setting(db, "studioDefaults", {}), "archivedAgents": setting(db, "archivedAgents", []), "officeTasks": studio.office(project_flows), "attention": studio.attention(project_flows), "tasks": [public_task(row[0]) for row in db.execute("select body from tasks order by id desc")],
                "agents": setting(db, "agents", DEFAULT_AGENTS), "active": setting(db, "active", "zcode"),
                "plugins": [{"id": key, "name": value[0]} for key, value in plugins().items()]}


def change_agents(db, current, body):
    incoming = body["agents"]
    if body.get("previous") != current:
        raise ValueError("工位已更新，请刷新后再试")
    if not isinstance(incoming, list) or not incoming or len(incoming) > 256:
        raise ValueError("Agent 列表无效")
    archived_ids = {a["id"] for a in setting(db, "archivedAgents", [])}
    ids, names, seats = set(), set(), set()
    for agent in incoming:
        aid = agent["id"]
        name = required(agent["name"], 28)
        seat = agent["seat"]
        required(agent["brief"], 320)
        skills = agent.get("skills", [])
        if not isinstance(skills, list) or len(skills) > 8:
            raise ValueError("每个 Agent 最多配置 8 项技能")
        for skill in skills:
            required(skill, 32)
        if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", aid) or aid == "secretary" or aid in ids or aid in archived_ids
                or name in ("ChatGPT 秘书", "AI 秘书") or name in names or type(seat) is not int or not 0 < seat < 1024
                or seat in seats or agent["type"] not in ("writing", "analysis", "coding")):
            raise ValueError("工位或 Agent 配置无效")
        ids.add(aid)
        names.add(name)
        seats.add(seat)
    if not {agent["id"] for agent in current} <= ids:
        raise ValueError("已有角色仍关联历史任务")
    save_setting(db, "agents", incoming)


def edit_agent(db, agents, body):
    aid = required(body["id"], 80)
    agent = next((a for a in agents if a["id"] == aid), None)
    if not agent:
        raise ValueError("该执行 Agent 已离开工位")
    defaults = setting(db, "studioDefaults", {})
    previous = defaults.get(aid, "")
    if body.get("previous") != agent or body.get("previousDefault") != previous:
        raise ValueError("工位配置已更新，请重新打开编辑窗口")
    default = body["default"]
    if not isinstance(default, str):
        raise ValueError("请选择有效的默认模型")
    if default and default != previous:
        studio.enabled(db, default)
    updated = dict(agent, name=required(body["name"], 28), brief=required(body["brief"], 320),
                   skills=body["skills"])
    change_agents(db, agents, {"previous": agents, "agents": [updated if a["id"] == aid else a for a in agents]})
    # Older completed text cards without an approval only provide the last known role.
    for (raw,) in db.execute("select body from tasks").fetchall():
        task = json.loads(raw)
        if (task.get("agent") == aid and task["state"] in ("done", "returned")
                and not task.get("approvals") and not task.get("closedRole")):
            task["closedRole"] = dict(agent)
            task["legacyRole"] = True
            persist(db, task)
    defaults[aid] = default
    save_setting(db, "studioDefaults", defaults)


def remove_agent(db, agents, aid):
    if aid == "secretary":
        raise ValueError("秘书是固定岗位")
    archived = setting(db, "archivedAgents", [])
    agent = next((a for a in agents if a["id"] == aid), None)
    if agent is None:
        if any(a["id"] == aid for a in archived):
            return
        raise ValueError("工位不存在")
    records = []
    busy = []

    def remember(task, flow=None):
        if task.get("agent") == aid:
            if task["state"] in ("connecting", "run"):
                busy.append(task["title"])
            records.append({**{k:task[k] for k in ("id", "title", "state", "session", "model", "profile",
                                                    "current", "branch", "commit", "log", "runs") if k in task},
                            "flow":flow})
            if flow and task.get("approval"):
                records[-1]["runs"] = [dict(role=task["approval"]["role"], profile=task["approval"]["profile"])]
        for prior in task.get("history", []):
            if prior.get("approval", {}).get("role", {}).get("id") == aid:
                records.append(dict(id=task["id"], title=task["title"], flow=flow, runs=[dict(role=prior["approval"]["role"], profile=prior["approval"].get("profile"))], **{
                    k:prior[k] for k in ("session","branch","commit","log") if k in prior}))

    for (body,) in db.execute("select body from tasks order by id desc"):
        remember(public_task(body))
    for flow in studio.flows(db):
        for item in flow["items"]:
            remember(item, flow["id"])
    if busy:
        raise ValueError("正在执行「" + "」「".join(busy) + "」，任务结束后可删除")
    save_setting(db, "agentHistory:" + aid, records)
    save_setting(db, "archivedAgents", [*archived, dict(agent, deletedAt=stamp())])
    save_setting(db, "agents", [a for a in agents if a["id"] != aid])
    defaults = setting(db, "studioDefaults", {})
    defaults.pop(aid, None)
    save_setting(db, "studioDefaults", defaults)


def change_task(task, body, agents, active, default="", selection=None):
    op = body["action"]
    state = task["state"]
    if body.get("version") != task["version"]:
        raise ValueError("任务卡已更新，请核对最新版本")
    next_job = None
    if op == "edit" and state in ("wait", "exec_error"):
        plan = required(body["plan"], 12000)
        if body["priority"] not in PRIORITIES or body["agent"] not in {a["id"] for a in agents}:
            raise ValueError("无效的优先级或执行人")
        if task["priority"] != body["priority"]:
            task["reason"] = "你已调整优先级"
        task.update(plan=plan, priority=body["priority"], agent=body["agent"], state="wait")
        note(task, "任务卡已修改，等待审批")
    elif op == "approve" and state in ("wait", "exec_error"):
        installed = plugins()
        if selection:
            active = selection["plugin"]
        if (active not in installed or body.get("plugin") != active
                or (body.get("profile") or "") != default):
            raise ValueError("请确认页面上选中的执行插件")
        agent = next((a for a in agents if a["id"] == task["agent"]), None)
        if not agent:
            raise ValueError("请先指派在岗 Agent，再批准执行")
        approval = {"at": stamp(), "version": task["version"], "raw": task["raw"], "plan": task["plan"],
                    "priority": task["priority"], "agent": dict(agent, defaultProfile=default), "plugin": active,
                    "profile": default, "model": selection["model"] if selection else None,
                    "attachments": task.get("attachments", [])}
        task.setdefault("approvals", []).append(approval)
        task.update(state="connecting", plugin=active, pluginName=installed[active][0], session=None, model=None)
        note(task, "你已批准 · " + installed[active][0])
        next_job = (executor_job, task["id"], installed[active], approval)
    elif op == "return" and state == "wait":
        agent = next((a for a in agents if a["id"] == task["agent"]), None)
        if agent:
            task["closedRole"] = dict(agent, defaultProfile=default)
        task["state"] = "returned"
        note(task, "你已退回这张任务卡")
    elif op in ("retry_plan", "clarify") and state in ("plan_error", "clarify"):
        if op == "clarify":
            task["raw"] = required(task["raw"] + "\n\n补充：" + required(body["text"], 2000), 12000)
        task["state"] = "planning"
        note(task, "正在请求 ChatGPT 解读")
        next_job = (secretary_job, task["id"], task["raw"], agents, task.get("attachments", []))
    elif op == "accept" and state == "review":
        task["state"] = "done"
        note(task, "你已验收结果")
    else:
        raise ValueError("该状态不支持此操作，请刷新确认")
    task["version"] += 1
    return next_job


def validate_attachments(files):
    if not isinstance(files, list) or len(files) > 5:
        raise ValueError("最多可附带 5 份文本文件")
    attachments = []
    for item in files:
        name = required(item["name"], 120)
        text = required(item["text"], 40000)
        if "\x00" in text or "/" in name or "\\" in name:
            raise ValueError("附件必须是文本文件")
        attachments.append({"name": name, "text": text})
    if sum(len(item["text"]) for item in attachments) > 40000:
        raise ValueError("附件文本总长不能超过 4 万字符")
    return attachments


def action(path, body):
    if path == "/api/studio":
        return studio.action(body)
    next_job = None
    task_id = None
    with database() as db:
        agents = setting(db, "agents", DEFAULT_AGENTS)
        active = setting(db, "active", "zcode")
        if path == "/api/plugin":
            key = body["plugin"]
            if key != "" and key not in plugins():
                raise ValueError("插件未安装")
            save_setting(db, "active", key)
        elif path == "/api/agents/edit-options":
            disabled = setting(db, "studioDisabled", [])
            return {"profiles": [p for p in studio.profiles() if p["plugin"] not in disabled]}
        elif path == "/api/agents/edit":
            edit_agent(db, agents, body)
        elif path == "/api/agents/remove":
            remove_agent(db, agents, required(body["id"], 80))
        elif path == "/api/agents/history":
            return {"records": setting(db, "agentHistory:" + required(body["id"], 80), [])}
        elif path == "/api/agents":
            change_agents(db, agents, body)
        elif path == "/api/message":
            raw = required(body["text"], 2000)
            key = str(uuid.UUID(body["key"]))
            row = db.execute("select id from tasks where request_key=?", (key,)).fetchone()
            if row:
                return {"id": row[0]}
            attachments = validate_attachments(body.get("attachments", []))
            task_id = db.execute("insert into tasks(request_key,body) values(?,?)", (key, "{}")).lastrowid
            task = {"id": task_id, "raw": raw, "title": raw[:28], "state": "planning", "plan": "",
                    "agent": agents[0]["id"] if agents else "", "priority": "待分级", "reason": "", "scope": "文本交付",
                    "result": "", "version": 0, "log": [], "icon": "file", "color": "",
                    "attachments": attachments}
            note(task, "留言已保存，正在请求 ChatGPT 解读")
            persist(db, task)
            next_job = (secretary_job, task_id, raw, agents, attachments)
        elif path == "/api/task":
            task_id = int(body["id"])
            task = read_task(db, task_id)
            default = setting(db, "studioDefaults", {}).get(task["agent"], "")
            selection = None
            if body["action"] == "approve" and default:
                if not active:
                    raise ValueError("请先启用执行插件")
                selection = studio.enabled(db, default)
            next_job = change_task(task, body, agents, active, default, selection)
            persist(db, task)
        else:
            raise ValueError("未知操作")
    if next_job:
        background(*next_job)
    return {"id": task_id}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data, content="application/json; charset=utf-8"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        port = self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def do_GET(self):
        if not self.local():
            return self.reply(403, {"error": "仅限本机"})
        path = urlsplit(self.path).path
        if path == "/api/state":
            return self.reply(200, snapshot())
        name = path.lstrip("/") or "index.html"
        if name not in STATIC:
            return self.reply(404, {"error": "找不到页面"})
        content = mimetypes.guess_type(name)[0]
        data = (WEB / name).read_bytes()
        if name == "index.html":
            data = data.replace(b'<html lang="zh-CN">', b'<html lang="zh-CN" data-mode="live">', 1)
        self.reply(200, data, content + "; charset=utf-8")

    def do_POST(self):
        origin = "http://" + self.headers.get("Host", "")
        package = self.path == "/api/plugins/install"
        expected = "application/zip" if package else "application/json"
        if (not self.local() or self.headers.get("Origin") != origin
                or self.headers.get_content_type() != expected):
            return self.reply(403, {"error": "请求来源无效"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= (plugin_install.MAX_PACKAGE if package else 512_000):
                raise ValueError("请求大小无效")
            raw = self.rfile.read(length)
            if package:
                with LOCK:
                    result = plugin_install.install(raw, DATA / "plugins", ROOT / "plugins")
            else:
                result = action(self.path, json.loads(raw))
            self.reply(200, result)
        except (KeyError, ValueError, TypeError, AttributeError) as error:
            self.reply(409, {"error": str(error)[:180]})


def start(port):
    os.umask(0o077)
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / "service.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
            with database() as db:
                db.execute("create table if not exists tasks(id integer primary key, request_key text unique, body text not null)")
                db.execute("create table if not exists settings(key text primary key, value text)")
                studio.recover(db)
                for (body,) in db.execute("select body from tasks").fetchall():
                    task = json.loads(body)
                    if task["state"] in ("planning", "connecting", "run"):
                        task["state"] = "plan_error" if task["state"] == "planning" else "exec_error"
                        note(task, "服务曾中断。请核对任务会话后决定是否重试")
                        persist(db, task)
            print(f"http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8770)
    start(parser.parse_args().port)
