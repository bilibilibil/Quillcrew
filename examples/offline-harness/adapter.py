"""Deterministic protocol-v1 example for the Signal Shelf summary exercise."""
import json
import sys
import uuid


def emit(kind, **fields):
    print(json.dumps({"type": kind, **fields}, ensure_ascii=False), flush=True)


def answer(model, data):
    frontend = "frontend/index.html"
    backend = "backend/api.py"
    if model == "planner":
        api = {"key": "summary", "method": "GET", "path": "/api/projects?status=summary",
               "status": 200, "errors": [], "fields": {"total": "integer", "active": "integer", "paused": "integer"}}
        return {"priority": "P2", "reason": "可按接口约定并行开发。", "contract": "GET /api/projects?status=summary 返回 total、active、paused。",
                "items": [{"title": "展示项目总览", "writePaths": [frontend], "readOnly": [backend], "interfaces": [dict(api, role="consume")], "goal": "保留筛选，新增独立统计与错误提示。", "after": []},
                          {"title": "计算项目统计", "writePaths": [backend], "readOnly": [frontend], "interfaces": [dict(api, role="provide")], "goal": "根据现有项目动态统计。", "after": []}]}
    if model == "frontend":
        path = frontend
        if data.get("reviewNotes"):
            notes = [note["text"] for note in data["reviewNotes"]]
            if not any("#retry-summary" in text for text in notes):
                raise ValueError("演示返工支持在统计失败时添加 #retry-summary 重试按钮")
            source = data["files"][path].replace("target.textContent = '统计暂不可用';", """target.textContent = '统计暂不可用';
        const retry = document.createElement('button');
        retry.id = 'retry-summary';
        retry.textContent = '重试';
        retry.addEventListener('click', loadSummary);
        target.append(retry);""")
            return {"files": [{"path": path, "content": source}]}
        source = data["files"][path].replace("  <ul", '  <p id="summary" aria-live="polite"></p>\n  <ul', 1)
        code = """    async function loadSummary() {
      const target = document.getElementById('summary');
      try {
        const reply = await fetch('/api/projects?status=summary');
        if (!reply.ok) throw new Error('summary');
        const {total, active, paused} = await reply.json();
        target.textContent = `全部 ${total} · 进行中 ${active} · 已暂停 ${paused}`;
      } catch {
        target.textContent = '统计暂不可用';
      }
    }
    loadSummary();
"""
        source = source.replace("    statusSelect.addEventListener", code + "    statusSelect.addEventListener")
    elif model == "backend":
        path = backend
        source = data["files"][path].replace('    if status == "":', '''    if status == "summary":
        counts = {state: sum(p["status"] == state for p in PROJECTS) for state in ("active", "paused")}
        return 200, {"total": len(PROJECTS), **counts}
    if status == "":''')
    else:
        raise ValueError("Unknown demo model")
    return {"files": [{"path": path, "content": source}]}


if __name__ == "__main__":
    try:
        request = json.load(sys.stdin)
        model = request["model"]
        if request["action"] == "check":
            emit("ready", model=model)
        else:
            emit("session", model=model, session=str(uuid.uuid4()))
            emit("progress", message="离线演示正在生成 Signal Shelf 示例交付")
            data = json.loads(request["prompt"].rsplit("\n", 1)[1])
            emit("result", text=json.dumps(answer(model, data), ensure_ascii=False))
    except (KeyError, IndexError, ValueError) as error:
        emit("error", message=f"离线演示仅支持 Signal Shelf 总览练习：{error}")
        sys.exit(1)
