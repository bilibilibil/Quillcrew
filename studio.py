"""Local project coordination. One versioned plan, branch and event trail per delivery."""
import ast
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import signal
import subprocess
import sys
import threading
import uuid

import plugin_install
import server as board


def command(argv, cwd, timeout=60):
    try:
        run = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(str(exc)) from exc
    if run.returncode:
        raise ValueError((run.stderr or run.stdout or "命令失败").strip()[-1600:])
    return run.stdout


def git(path, *args):
    return command(["git", "-c", "core.hooksPath=/dev/null", *args], path).rstrip("\n")


def repo_info(path):
    root = Path(path).expanduser().resolve()
    if not root.is_dir() or Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError("请选择 Git 项目根目录")
    return dict(path=str(root), branch=git(root, "symbolic-ref", "--short", "HEAD"),
                base=git(root, "rev-parse", "HEAD"), recent=git(root, "log", "-4", "--oneline"), dirty=git(root, "status", "--short")[:1600])


def profiles(db=None):
    if db is None:
        with board.database() as connection:
            return profiles(connection)
    custom = board.setting(db, "customModels", {})
    result = []
    for key, (name, entry) in board.plugins().items():
        manifest_path = board.ROOT / "plugins" / key / "plugin.json"
        if not manifest_path.is_file():
            manifest_path = board.DATA / "plugins" / key / "plugin.json"
        manifest = json.loads(manifest_path.read_text())
        models = manifest.get("models", [])
        if key == "zcode":
            config = entry.with_name("settings.local.json")
            settings = json.loads(config.read_text()) if config.exists() else {}
            models = [os.getenv("BOARD_GLM_MODEL") or settings.get("model", "GLM-5.4")]
        for model in dict.fromkeys([*models, *custom.get(key, [])]):
            result.append(dict(id=key + "/" + model, plugin=key, model=model, name=name + " · " + model))
    return result


def profile(key):
    for item in profiles():
        if item["id"] == key:
            return item
    raise ValueError("所选连接或模型已变更，请刷新")


def enabled(db, key):
    item = profile(key)
    if item["plugin"] in board.setting(db, "studioDisabled", []):
        raise ValueError("连接已停用，请重新指派")
    return item


def event(record, message):
    record["current"] = message
    record.setdefault("log", []).append(dict(time=board.stamp(), text=message))


def save(db, flow):
    board.save_setting(db, "flow:" + flow["id"], flow)


def read(db, fid):
    flow = board.setting(db, "flow:" + fid, None)
    if not flow:
        raise ValueError("项目留言不存在")
    return flow


def flows(db):
    return [json.loads(row[0]) for row in db.execute(
        "select value from settings where key like 'flow:%' order by rowid desc")]


def child(flow, cid):
    for item in flow["items"]:
        if item["id"] == cid:
            return item
    raise ValueError("子任务不存在")


def change(fid, cid=None, message=None, **fields):
    with board.database() as db:
        flow = read(db, fid)
        record = child(flow, cid) if cid else flow
        record.update(fields)
        if message and record.get("current") != message:
            event(record, message)
        save(db, flow)


def structured_reply(text):
    # Some CLIs wrap the object in a Markdown block or prefix a delivery note.
    decoder = json.JSONDecoder()
    for match in re.finditer(r"(?:^|\n)[ \t]*(\{)", text.strip()):
        try:
            value, _ = decoder.raw_decode(text.strip()[match.start(1):])
        except ValueError:
            continue
        if isinstance(value, dict) and ("items" in value or "files" in value):
            return value
    raise ValueError("无法识别结构化返回")


def model_text(selection, prompt, where, progress, timeout=660):
    entry = board.plugins()[selection["plugin"]][1]
    with subprocess.Popen([sys.executable, str(entry)], cwd=where, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
                          text=True) as proc:
        timer = threading.Timer(timeout, board.stop_group, (proc, signal.SIGKILL))
        timer.start()
        try:
            proc.stdin.write(json.dumps(dict(action="run", prompt=prompt, model=selection["model"])))
            proc.stdin.close()
            result = None
            for line in proc.stdout:
                data = json.loads(line)
                if data["type"] == "session":
                    if data["model"] != selection["model"]:
                        raise ValueError("会话模型与审批不一致")
                    progress("会话已建立 · " + data["model"], session=data["session"])
                elif data["type"] == "progress":
                    progress(str(data["message"])[:400])
                elif data["type"] == "error":
                    raise ValueError(data["message"][:800])
                elif data["type"] == "result":
                    result = board.required(data["text"], 2_000_000)
            if proc.wait() or not result:
                raise ValueError("模型进程结束，缺少完整交付")
            return result
        finally:
            timer.cancel()
            if proc.poll() is None:
                board.stop_group(proc, signal.SIGKILL)


def call_model(selection, prompt, where, progress):
    result = model_text(selection, prompt, where, progress)
    try:
        return structured_reply(result)
    except ValueError:
        diagnostic = board.DATA / "项目协作" / "连接诊断"
        diagnostic.mkdir(parents=True, exist_ok=True)
        path = diagnostic / (uuid.uuid4().hex + ".txt")
        path.write_text(result)
        raise ValueError("模型回复缺少有效交付 JSON，原始返回已保存：" + str(path))


connection_lock = threading.Lock()


def deepseek_connection(body):
    if "deepseek" not in board.plugins():
        raise ValueError("请先安装 DeepSeek Harness 插件")
    from plugins.deepseek import credential
    if not connection_lock.acquire(blocking=False):
        raise ValueError("DeepSeek 正在测试或更新连接，请稍候")
    try:
        op = body["op"]
        if op in ("deepseek_save", "deepseek_clear"):
            if op == "deepseek_save":
                credential.save(body.get("key"))
            else:
                credential.clear()
            with board.database() as db:
                board.save_setting(db, "deepseekCheck", None)
        saved = credential.exists()
        if saved:
            source = "Quillcrew · macOS 钥匙串"
        elif os.environ.get("DEEPSEEK_API_KEY"):
            source = "服务环境变量"
        else:
            source = "Harness 本机配置"
        if op == "deepseek_test":
            token = "QUILL_" + uuid.uuid4().hex[:12].upper()
            try:
                result = model_text(profile("deepseek/headless-default"),
                                    "仅返回以下校验词，不使用工具：" + token,
                                    board.DATA, lambda *args, **kwargs: None, timeout=90)
                ok = result.strip() == token
                message = "模型回执已核验" if ok else "收到模型答复，但校验词不匹配"
            except (OSError, ValueError) as exc:
                ok = False
                message = str(exc)[:180] if isinstance(exc, ValueError) else "无法启动 DeepSeek 插件"
            with board.database() as db:
                board.save_setting(db, "deepseekCheck", dict(ok=ok, message=message, at=board.stamp(), source=source))
        with board.database() as db:
            return dict(saved=saved, source=source, check=board.setting(db, "deepseekCheck", None))
    finally:
        connection_lock.release()


def safe_path(value):
    value = board.required(value, 220)
    parts = value.split("/")
    if (any(x in ("", ".", "..") or x.lower().startswith(".git") for x in parts)
            or "\\" in value or ":" in value or any(ord(c) < 32 for c in value)):
        raise ValueError("请输入项目内相对文件或目录")
    return value


def plan(fid):
    try:
        with board.database() as db:
            flow = read(db, fid)
        project = flow["project"]
        names = git(project["path"], "ls-tree", "-r", "--name-only", project["base"]).splitlines()
        prompt = ('你是工程秘书。根据留言和基线文件名拆分工作，可并行交付的前后端应各有一项。'
                  '只返回 JSON 对象，结构 {"priority":"P2","reason":"分级和拆分理由","contract":"共同接口约定",'
                  '"items":[{"title":"工作标题","scope":"一个实际相对目录或文件","goal":"可验收的目标","after":[]}]}。after 填上游任务序号（从 1 开始，只能引用前项）。'
                  '优先级 P1 紧急 P2 常规 P3 待排期。scope 不得为项目根。不要调用工具。\n'
                  + json.dumps(dict(message=flow["raw"], files=names[:800]), ensure_ascii=False))
        folder = board.DATA / "项目协作" / fid
        folder.mkdir(parents=True, exist_ok=True)
        card = call_model(profile(flow["secretary"]), prompt, folder,
                          lambda msg, **kw: change(fid, message=msg, **kw))
        if card["priority"] not in ("P1", "P2", "P3") or not 1 <= len(card["items"]) <= 20:
            raise ValueError("秘书拆分格式无效")
        items = [draft(item) for item in card["items"]]
        for index, (item, suggested) in enumerate(zip(items, card["items"])):
            parents = suggested.get("after", [])
            if not isinstance(parents, list) or any(type(n) is not int or not 1 <= n <= index for n in parents):
                raise ValueError("秘书返回了无效的上游依赖")
            item["depends"] = [items[n-1]["id"] for n in dict.fromkeys(parents)]
        retaining = bool(flow["items"])
        change(fid, message="新的秘书建议已保存，保留手动任务清单" if retaining else "秘书已提交建议，等待手动指派",
               state="draft", items=flow["items"] if retaining else items,
               reason=board.required(card["reason"], 4000), priority=card["priority"],
               contract=flow["contract"] if retaining else board.required(card["contract"], 8000), suggestion=card)
    except Exception as exc:
        change(fid, message=str(exc)[:1000], state="draft" if flow.get("items") else "plan_error")


def draft(data):
    return dict(id=uuid.uuid4().hex[:10], title=board.required(data["title"], 100),
                scope=safe_path(data["scope"]), goal=board.required(data["goal"], 6000),
                state="draft", agent="", profile="", depends=[], attempt=0, log=[])


def read_context(work, scope):
    names = git(work, "ls-files", "-z", "--", ":(literal)" + scope).split("\0")
    files = {}
    total = 0
    for name in filter(None, names):
        file = Path(work, name)
        if file.resolve() != file or not file.is_file() or file.stat().st_size > 100000:
            continue
        try:
            content = file.read_text()
        except UnicodeError:
            continue
        total += len(content)
        if total > 140000:
            raise ValueError("指派范围过大，请缩小文件范围后重试")
        files[name] = content
    return files


def apply_files(work, scope, files):
    if not isinstance(files, list) or not 1 <= len(files) <= 80:
        raise ValueError("缺少文件交付")
    pending = {}
    work = Path(work).resolve()
    for item in files:
        name = safe_path(item["path"])
        target = work / name
        if (not PurePosixPath(name).is_relative_to(scope) or target.resolve() != target
                or not isinstance(item["content"], str) or target in pending or target.is_dir()):
            raise ValueError("文件超出审批范围或路径无效：" + name)
        pending[target] = item["content"]
    for target, content in pending.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)


def branchwork(flow, tag):
    branch = "quillcrew/" + flow["id"] + "/" + tag
    work = board.DATA / "项目协作" / flow["id"] / tag
    git(flow["project"]["path"], "worktree", "add", "-b", branch, str(work), flow["project"]["base"])
    return branch, work


def difference(work):
    patch = git(work, "diff", "--no-ext-diff", "--no-textconv", "--binary", "HEAD", "--")
    if len(patch) > 2_000_000:
        raise ValueError("Diff 过大，请缩小任务范围")
    return patch


def snapshot_tree(flow, item):
    work = item["work"]
    git(work, "add", "--", ":(literal)" + item["scope"])
    tree = git(work, "write-tree")
    changed = git(work, "diff", "--name-only", "-z", "--no-renames", item["start"], tree, "--")
    if any(not PurePosixPath(path).is_relative_to(item["scope"]) for path in changed.split("\0") if path):
        raise ValueError("交付包含审批范围外的文件，请核对工作区")
    # Keep uncommitted deliveries reachable after worktree changes and Git GC.
    ref = f"refs/quillcrew/reviews/{flow['id']}/{item['id']}/{item['attempt']}"
    git(work, "update-ref", ref, tree)
    return tree


def prior_delivery(item):
    return next((r for r in reversed(item.get("history", [])) if r.get("tree") and r.get("start")), None)


def review_diff(flow, item, body):
    attempt = body.get("attempt", item["attempt"])
    rounds = [*item.get("history", []), item]
    record = next((r for r in rounds if r.get("attempt") == attempt and r.get("start")), None)
    if not record:
        raise ValueError("该轮没有留存可查看的 Diff")
    target = record.get("tree") or record.get("commit")
    mode = body.get("mode", "full")
    base = record["start"]
    if mode == "changes":
        prior = prior_delivery({"history": rounds[:rounds.index(record)]})
        if not prior:
            raise ValueError("缺少上一轮交付")
        base = prior["tree"]
    elif mode != "full":
        raise ValueError("未知的比较方式")
    if target:
        patch = git(flow["project"]["path"], "-c", "core.quotePath=false", "diff", "--no-color",
                    "--no-renames", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/",
                    base, target, "--", ":(literal)" + record["approval"]["scope"])
    elif record is item and item["state"] == "review":
        patch = difference(item["work"])
    else:
        raise ValueError("该轮没有留存可查看的 Diff")
    return dict(diff=patch, digest=hashlib.sha256(patch.encode()).hexdigest(),
                anchors=diff_anchors(patch), attempt=attempt)


def diff_anchors(patch):
    anchors = {}
    old_path = new_path = None
    in_hunk = False
    for index, line in enumerate(patch.split("\n")):
        if line.startswith("diff --git "):
            in_hunk = False
            old_path = new_path = None
        elif line.startswith("@@ "):
            hunk = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
            in_hunk = bool(hunk)
            if hunk:
                old, new = map(int, hunk.groups())
        elif not in_hunk and line.startswith(("--- ", "+++ ")):
            name = line[4:].rstrip("\t")
            if name.startswith('"'):
                name = ast.literal_eval(name)
            if line.startswith("--- "):
                old_path = name.removeprefix("a/")
            else:
                new_path = name.removeprefix("b/")
        elif in_hunk and line.startswith(("+", "-")):
            added = line[0] == "+"
            anchors[index] = dict(path=new_path if added else old_path,
                                  side="new" if added else "old", line=new if added else old)
            new += int(added)
            old += int(not added)
        elif in_hunk and line.startswith(" "):
            old += 1
            new += 1
    return anchors


def record_note(flow, item, body):
    if item["state"] != "review" or item["attempt"] != body.get("attempt"):
        raise ValueError("仅可批注当前待审交付")
    review = review_diff(flow, item, body)
    row = body.get("row")
    if (type(row) is not int or row not in review["anchors"] or review["digest"] != body.get("digest")):
        raise ValueError("变更行已更新，请重新打开 Diff")
    notes = item.setdefault("notes", [])
    if len(notes) >= 200:
        raise ValueError("此任务批注已达 200 条")
    notes.append(dict(**review["anchors"][row], id=uuid.uuid4().hex, attempt=item["attempt"],
                      mode=body.get("mode", "full"), digest=review["digest"], row=row,
                      code=review["diff"].split("\n")[row][1:][:2000],
                      text=board.required(body.get("text"), 2000), at=board.stamp()))


def develop(fid, cid):
    try:
        with board.database() as db:
            flow = read(db, fid)
        item = child(flow, cid)
        branch, work = branchwork(flow, cid + "-" + str(item["attempt"]))
        for dep in item["depends"]:
            make_commit(work, "merge", "--no-edit", child(flow, dep)["commit"])
        start = git(work, "rev-parse", "HEAD")
        change(fid, cid, "独立工作区已创建", branch=branch, work=str(work), start=start)
        previous = prior_delivery(item)
        notes = [note for note in item.get("notes", []) if not note.get("resolvedIn")]
        if previous and previous["approval"]["scope"] == item["scope"]:
            pathspec = ":(literal)" + item["scope"]
            if git(work, "diff", "--name-only", previous["start"], start, "--", pathspec):
                raise ValueError("上游已改变返工范围内的文件，请按新基线重新规划")
            git(work, "restore", "--source=" + previous["tree"], "--staged", "--worktree", "--", pathspec)
        if notes:
            change(fid, cid, f"正在按第 {notes[-1]['attempt']} 轮的审阅批注返工")
        files = read_context(work, item["scope"])
        prompt = ('你是获批的开发 Agent，根据下方留言、接口和子任务完成代码。如有 reviewNotes，请在提供的上一轮文件上逐条落实反馈。'
                  '只提交该范围内需要修改或新增的文本文件。'
                  '返回单个 JSON 对象 {"files":[{"path":"项目根相对路径","content":"完整文件内容"}]}。'
                  '不要返回 Markdown 或调用工具。\n' + json.dumps(dict(request=flow["raw"],
                  contract=flow["contract"], task=item["goal"], role=item["approval"]["role"],
                  scope=item["scope"], files=files, reviewNotes=notes), ensure_ascii=False))
        answer = call_model(profile(item["profile"]), prompt, work,
                            lambda msg, **kw: change(fid, cid, msg, **kw))
        apply_files(work, item["scope"], answer["files"])
        git(work, "add", "-N", "--", ":(literal)" + item["scope"])
        patch = difference(work)
        if not patch:
            raise ValueError("模型交付没有产生代码变更")
        change(fid, cid, "代码已写入任务分支，等待审阅 Diff", state="review",
               tree=snapshot_tree(flow, dict(item, work=str(work), start=start)), digest=hashlib.sha256(patch.encode()).hexdigest())
    except Exception as exc:
        change(fid, cid, str(exc)[:1000], state="error")


def make_commit(work, *args):
    return git(work, "-c", "user.name=Quillcrew", "-c", "user.email=local@quillcrew.invalid",
               "-c", "commit.gpgSign=false", *args)


def integrate(fid):
    work = None
    try:
        with board.database() as db:
            flow = read(db, fid)
        branch, work = branchwork(flow, "integration-" + str(flow["round"]))
        change(fid, message="正在合并已审阅的提交", integration=str(work), integrationBranch=branch)
        for item in flow["items"]:
            make_commit(work, "merge", "--no-edit", item["commit"])
        change(fid, message="正在联调工作区执行验收命令")
        output = subprocess.run(flow["project"]["test"], cwd=work, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace", timeout=150)
        head = git(work, "rev-parse", "HEAD")
        if output.returncode or git(work, "status", "--porcelain"):
            change(fid, message="联调未通过，请查看输出并返工", state="failed", output=output.stdout[-14000:])
        else:
            change(fid, message="联调通过，等待确认合并", state="tested", output=output.stdout[-14000:], head=head)
    except Exception as exc:
        change(fid, message=str(exc)[:1200], state="failed")


def office(project_flows):
    rows = []
    for flow in project_flows:
        for item in [flow, *flow["items"]]:
            if item is flow and flow["state"] != "planning":
                continue
            if item is not flow and not item["agent"]:
                continue
            rows.append(dict(id=item["id"], flow=flow["id"], agent=item.get("agent", "secretary"),
                             title=item.get("title", flow["raw"][:60]), state=item["state"],
                             attempt=item.get("attempt", 0), feedback=[n["text"] for n in item.get("notes", []) if not n.get("resolvedIn")],
                             current=item.get("current", "等待审批"), model=item.get("profile") or flow["secretary"],
                             project=Path(flow["project"]["path"]).name, branch=item.get("branch", ""),
                             updatedAt=item["log"][-1]["time"] if item.get("log") else None))
    return rows


def attention(project_flows):
    rows = []
    for flow in project_flows:
        project = Path(flow["project"]["path"]).name
        def add(record, kind, target):
            rows.append(dict(project=project, title=record.get("title") or flow["raw"][:80],
                             kind=kind, target=target, updatedAt=(record.get("log") or flow["log"])[-1]["time"]))
        base = "/studio.html#" + flow["id"]
        state = flow["state"]
        if state in ("plan_error", "failed", "tested"):
            add(flow, {"plan_error": "执行受阻", "failed": "执行受阻", "tested": "待验收"}[state],
                base + ("/integration" if state != "plan_error" else ""))
        if state != "draft":
            continue
        states = {i["id"]: i["state"] for i in flow["items"]}
        if states and all(v == "committed" for v in states.values()):
            add(flow, "待联调", base + "/integration")
        for item in flow["items"]:
            kind = {"draft": "待我审批", "review": "待审 Diff", "error": "执行受阻"}.get(item["state"])
            if kind and not (item["state"] == "draft" and any(states[d] != "committed" for d in item["depends"])):
                target = base + "/" + item["id"]
                add(item, kind, target + ("/diff" if item["state"] == "review" else ""))
    return rows


def recover(db):
    for flow in flows(db):
        if flow["state"] in ("planning", "testing"):
            flow["state"] = "plan_error" if flow["state"] == "planning" else "failed"
            event(flow, "本机服务中断，可以重新执行")
        for item in flow["items"]:
            if item["state"] == "run":
                item["state"] = "error"
                event(item, "本机服务中断，原分支保留，可重新审批")
        save(db, flow)


def configure(items, body, agents):
    roles = {a["id"] for a in agents}
    incoming = body["items"]
    if not 1 <= len(incoming) <= 30:
        raise ValueError("请保留 1 至 30 项工作")
    ids = [x["id"] for x in incoming]
    if len(set(ids)) != len(ids) or any(not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", x) for x in ids):
        raise ValueError("子任务标识无效")
    output = []
    for data in incoming:
        old = next((i for i in items if i["id"] == data["id"]), None)
        values = dict(title=board.required(data["title"], 100), goal=board.required(data["goal"], 6000),
                      scope=safe_path(data["scope"]), profile=data["profile"], agent=data["agent"],
                      depends=list(dict.fromkeys(data["depends"])))
        if values["agent"] and values["agent"] not in roles and not (old and old["agent"] == values["agent"]):
            raise ValueError("未知 Agent")
        if values["profile"]:
            profile(values["profile"])
        if not set(values["depends"]) <= set(ids):
            raise ValueError("依赖任务已移除")
        if old and any(not n.get("resolvedIn") for n in old.get("notes", [])) and values["scope"] != old["scope"]:
            raise ValueError("返工范围须覆盖原批注，请保留原修改范围")
        if old and old["state"] != "draft" and any(old[k] != v for k,v in values.items()):
            raise ValueError("仅可编辑草稿，请先退回返工")
        output.append(dict(old or draft(data), **values, id=data["id"]))
    if any((i["state"] != "draft" or i.get("notes")) and i["id"] not in ids for i in items):
        raise ValueError("已审批的子任务不可移除")
    graph = {i["id"]: i["depends"] for i in output}
    finished = set()
    def visit(key, path):
        if key in finished:
            return
        if key in path:
            raise ValueError("子任务依赖不能成环")
        for dep in graph[key]:
            visit(dep, path | {key})
        finished.add(key)
    for key in graph:
        visit(key, set())
    return output


def action(body):
    op = body["op"]
    if op in ("deepseek_status", "deepseek_test", "deepseek_save", "deepseek_clear"):
        return deepseek_connection(body)
    job = None
    result = {}
    with board.database() as db:
        projects = board.setting(db, "projects", [])
        agents = board.setting(db, "agents", board.DEFAULT_AGENTS)
        if op == "harnesses":
            return {"harnesses":[dict(id=k, name=v[0]) for k,v in board.plugins().items()]}
        if op == "add_model":
            plugin = body.get("plugin")
            if plugin not in board.plugins():
                raise ValueError("请先安装对应的 Harness 插件")
            model = plugin_install.model_id(body.get("model"))
            custom = board.setting(db, "customModels", {})
            key = plugin + "/" + model
            if key not in {p["id"] for p in profiles(db)}:
                custom.setdefault(plugin, []).append(model)
                board.save_setting(db, "customModels", custom)
            return {"id": key}
        if op == "connections":
            if ("previousDefaults" in body and body["previousDefaults"] != board.setting(db, "studioDefaults", {})
                    or "previousDisabled" in body and body["previousDisabled"] != board.setting(db, "studioDisabled", [])):
                raise ValueError("工位或连接已更新，请重新打开配置窗口")
            disabled = body["disabled"]
            defaults = body["defaults"]
            if (not isinstance(disabled, list) or not set(disabled) <= set(board.plugins())
                    or not isinstance(defaults, dict) or not set(defaults) <= {a["id"] for a in agents}):
                raise ValueError("连接配置无效")
            for value in defaults.values():
                if value:
                    profile(value)
            board.save_setting(db, "studioDisabled", disabled)
            board.save_setting(db, "studioDefaults", defaults)
            return {}
        if op == "state":
            return dict(projects=projects, agents=agents, harnesses=[dict(id=k,name=v[0]) for k,v in board.plugins().items()], archivedAgents=board.setting(db, "archivedAgents", []), profiles=profiles(), flows=flows(db),
                        disabled=board.setting(db,"studioDisabled",[]), defaults=board.setting(db,"studioDefaults",{}),
                        default=board.setting(db, "planner", "codex/gpt-6.1-terra"))
        if op == "project":
            project = repo_info(body["path"])
            test = shlex.split(board.required(body["test"], 800))
            if not test:
                raise ValueError("请输入项目验收命令")
            project.update(test=test, id=hashlib.sha256(project["path"].encode()).hexdigest()[:16])
            board.save_setting(db, "projects", [project] + [p for p in projects if p["id"] != project["id"]])
            return dict(id=project["id"])
        if op == "default":
            board.save_setting(db, "planner", enabled(db, body["secretary"])["id"])
            return {}
        if op == "new":
            key = str(uuid.UUID(body["key"]))
            existing = board.setting(db, "request:" + key, None)
            if existing:
                return dict(id=existing)
            project = next((p for p in projects if p["id"] == body["project"]), None)
            if not project:
                raise ValueError("请先登记项目")
            project = dict(project, **repo_info(project["path"]))
            fid = uuid.uuid4().hex[:12]
            flow = dict(id=fid, raw=board.required(body["raw"], 5000), secretary=enabled(db, body["secretary"])["id"],
                        project=project, state="planning", items=[], version=1, round=0, log=[])
            event(flow, "秘书正在读取需求和基线文件清单")
            board.save_setting(db, "request:" + key, fid)
            job = (plan, fid)
        else:
            fid = body["id"]
            flow = read(db, fid)
            if op == "diff":
                if body.get("child"):
                    item = child(flow, body["child"])
                    return review_diff(flow, item, body)
                else:
                    patch = git(flow["integration"], "diff", "--no-ext-diff", "--no-textconv",
                                flow["project"]["base"], flow["head"])
                return dict(diff=patch)
            if flow["version"] != body.get("version"):
                raise ValueError("任务已更新，请刷新")
            if (op == "retry_plan" and flow["state"] == "plan_error" or op == "replan"
                    and flow["state"] == "draft" and all(i["state"] == "draft" for i in flow["items"])):
                flow["secretary"] = enabled(db, body.get("secretary", flow["secretary"]))["id"]
                flow["state"] = "planning"
                event(flow, "已选择秘书重新解读")
                job = (plan, fid)
            elif op == "edit" and flow["state"] == "draft":
                flow["items"] = configure(flow["items"], body, agents)
                contract = board.required(body["contract"], 8000)
                if any(i["state"] != "draft" for i in flow["items"]) and contract != flow["contract"]:
                    raise ValueError("已有任务获批，接口约定已锁定")
                flow["contract"] = contract
                event(flow, "手动指派与任务清单已保存")
            elif op == "approve" and flow["state"] == "draft":
                item = child(flow, body["child"])
                if item["state"] != "draft" or not item["agent"] or not item["profile"]:
                    raise ValueError("请先保存工位与模型指派")
                if not any(a["id"] == item["agent"] for a in agents):
                    raise ValueError("请重新指派在岗 Agent，再批准开发")
                if any(child(flow, d)["state"] != "committed" for d in item["depends"]):
                    raise ValueError("请先审阅并提交上游子任务")
                enabled(db, item["profile"])
                repo = flow["project"]
                if git(repo["path"], "rev-parse", "refs/heads/" + repo["branch"]) != repo["base"]:
                    raise ValueError("目标分支已离开审批基线，请按新基线发起留言")
                item.update(state="run", attempt=item["attempt"]+1)
                agent = next(a for a in agents if a["id"] == item["agent"])
                default = board.setting(db, "studioDefaults", {}).get(agent["id"], "")
                item["approval"] = dict(role=dict(agent, defaultProfile=default),
                                        profile=item["profile"], base=flow["project"]["base"],
                                        scope=item["scope"], goal=item["goal"], contract=flow["contract"],
                                        dependencies=[child(flow,d)["commit"] for d in item["depends"]],
                                        version=flow["version"], at=board.stamp())
                event(item, "已批准，正在准备独立 Git 分支")
                job = (develop, fid, item["id"])
            elif op in ("note", "resolve_note") and flow["state"] == "draft":
                item = child(flow, body["child"])
                if op == "note":
                    record_note(flow, item, body)
                else:
                    note = next((n for n in item.get("notes", []) if n["id"] == body.get("note")), None)
                    if not note or item["state"] != "review" or item["attempt"] != body.get("attempt"):
                        raise ValueError("仅可在当前待审交付确认批注")
                    note.update(resolvedIn=item["attempt"], resolvedAt=board.stamp())
            elif op == "commit" and flow["state"] == "draft":
                item = child(flow, body["child"])
                if item["state"] != "review":
                    raise ValueError("任务尚未进入审阅")
                if any(not n.get("resolvedIn") for n in item.get("notes", [])):
                    raise ValueError("请先处理未解决的批注")
                work = item["work"]
                patch = difference(work)
                if hashlib.sha256(patch.encode()).hexdigest() != item["digest"] or git(work,"rev-parse","HEAD") != item["start"]:
                    raise ValueError("工作区已变，请退回后重新审阅")
                if git(work, "ls-files", "--others", "--exclude-standard"):
                    raise ValueError("工作区出现未审阅的新文件，请重新审阅")
                git(work, "add", "--", ":(literal)" + item["scope"])
                if item.get("tree") and git(work, "write-tree") != item["tree"]:
                    raise ValueError("提交内容与已审快照不一致，请重新审阅")
                make_commit(work, "commit", "-m", item["title"])
                item.update(commit=git(work, "rev-parse", "HEAD"), state="committed")
                event(item, "Diff 已确认，本地提交 " + item["commit"][:9])
            elif op == "revise" and flow["state"] in ("draft", "failed","tested"):
                item = child(flow, body["child"])
                if item["state"] not in ("review","error","committed") or any(
                        item["id"] in i["depends"] and i["state"] != "draft" for i in flow["items"]):
                    raise ValueError("请先退回已审批的下游任务")
                if not item.get("tree") and item.get("start"):
                    if item.get("commit"):
                        item["tree"] = git(item["work"], "rev-parse", item["commit"] + "^{tree}")
                    elif item["state"] == "review" and hashlib.sha256(difference(item["work"]).encode()).hexdigest() == item.get("digest"):
                        item["tree"] = snapshot_tree(flow, item)
                fields = ("approval", "branch", "work", "commit", "session", "digest", "start", "tree")
                history = {k: item.pop(k) for k in fields if k in item}
                item.setdefault("history", []).append(dict(history, log=item.pop("log"), attempt=item["attempt"]))
                item.update(state="draft", log=[])
                pending = sum(not n.get("resolvedIn") for n in item.get("notes", []))
                event(item, f"已退回返工，{pending} 条批注待处理" if pending else "已退回草稿，保留上一轮分支")
                flow["state"] = "draft"
            elif op == "test" and flow["state"] in ("draft","failed"):
                if not flow["items"] or any(i["state"] != "committed" for i in flow["items"]):
                    raise ValueError("请先确认每项子任务的提交")
                flow.update(state="testing", round=flow["round"]+1, output="")
                event(flow, "已启动联调")
                job = (integrate, fid)
            elif op == "merge" and flow["state"] == "tested":
                p = flow["project"]
                current = repo_info(p["path"])
                if (current["base"] != p["base"] or current["branch"] != p["branch"] or current["dirty"]
                        or git(flow["integration"], "rev-parse","HEAD") != flow["head"]):
                    raise ValueError("目标分支、基线或工作区已变，停止合并")
                git(p["path"], "merge", "--ff-only", flow["head"])
                flow["state"] = "done"
                event(flow, "已验收并合并到本地 " + p["branch"])
            else:
                raise ValueError("当前阶段不支持此操作")
            flow["version"] += 1
        save(db, flow)
        result["id"] = fid
    if job:
        board.background(*job)
    return result
