"""Board executor v1. Only structured progress and final text cross stdout."""
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

RESOURCES = Path("/Applications/ZCode.app/Contents/Resources")
settings_file = Path(__file__).with_name("settings.local.json")
SETTINGS = json.loads(settings_file.read_text()) if settings_file.is_file() else {}
MODEL = os.environ.get("BOARD_GLM_MODEL", SETTINGS.get("model", "GLM-5.4"))
PROVIDER = os.environ.get("BOARD_GLM_PROVIDER", SETTINGS.get("provider", "zai-api"))


def emit(kind, **fields):
    print(json.dumps({"type": kind, **fields}, ensure_ascii=False), flush=True)


def launch():
    cli = os.environ.get("BOARD_ZCODE_CLI") or shutil.which("zcode")
    command = [cli] if cli else [shutil.which("node") or "node", str(RESOURCES / "glm/zcode.cjs")]
    env = os.environ.copy()
    env.setdefault("ZCODE_MODEL_RETRY_MAX_RETRIES", "2")
    bundled = RESOURCES / "config/provider/zcode-builtin.json"
    personal = Path.home() / ".zcode/v2/provider_config.json"
    if bundled.is_file():
        env.setdefault("ZCODE_BUILTIN_PROVIDER_CONFIG_FILE", str(bundled))
    if personal.is_file():
        env.setdefault("ZCODE_PERSONAL_PROVIDER_CONFIG_FILE", str(personal))
    return subprocess.Popen(command + ["app-server", "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, env=env)


def timeout(*_):
    raise TimeoutError("ZCode 连接或执行超时")


def run(request):
    model = request.get("model", MODEL)
    with launch() as proc:
        def send(obj):
            proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            proc.stdin.flush()

        def call(seq, method, params):
            send({"id": seq, "method": method, "params": params})

        selection = {"providerId": PROVIDER, "modelId": model}
        level = os.environ.get("BOARD_GLM_REASONING", SETTINGS.get("reasoning", "enabled"))
        if level:
            selection["options"] = {"reasoningLevel": level}
        work = os.getcwd()
        ready_only = request["action"] == "check"
        sid = None
        response = ""
        last = None

        def progress(text):
            nonlocal last
            if text != last:
                emit("progress", message=text)
                last = text

        try:
            call(1, "session/create", {"workspace": {"workspacePath": work, "workspaceKey": work},
                 "model": selection, "mode": "build", "toolAllowlist": [], "mcpServers": [],
                 "titleGenerationEnabled": False, "dynamicWorkflowEnabled": False, "persistence": "deferred"})
            for line in proc.stdout:
                event = json.loads(line)
                if "method" in event and "id" in event:
                    # This adapter never grants tool permissions on the user's behalf.
                    send({"id": event["id"], "error": {"code": -32601, "message": "Unsupported client request"}})
                    continue
                if isinstance(event.get("error"), dict):
                    raise RuntimeError(str(event["error"].get("message", "ZCode 协议错误"))[:300])
                if event.get("id") == 1:
                    snapshot = event["result"]
                    actual = snapshot["settings"]["model"]["current"]
                    if (actual["modelId"], actual["providerId"]) != (model, PROVIDER):
                        raise RuntimeError("ZCode 返回的模型与选定模型不一致")
                    sid = snapshot["session"]["sessionId"]
                    if ready_only:
                        emit("ready", model=model, provider=PROVIDER)
                        return
                    emit("session", session=sid, model=model)
                    call(2, "session/subscribe", {"sessionId": sid, "deliveryKind": "desktop-continuous"})
                elif event.get("id") == 2:
                    call(3, "session/send", {"sessionId": sid, "modelSelection": selection, "content": request["prompt"]})
                elif event.get("method") == "session/event":
                    item = event["params"]
                    if item.get("sessionId") != sid:
                        continue
                    kind, data = item["type"], item.get("payload", {})
                    if kind == "turn.started":
                        progress("ZCode 已开始执行")
                    elif kind == "model.streaming":
                        if data.get("kind") == "text_delta":
                            response += data.get("delta", "")
                            progress("GLM 正在生成答复")
                        elif data.get("kind") == "reasoning_delta":
                            progress("GLM 正在分析任务")
                    elif kind == "tool.updated":
                        progress("ZCode 工具事件 · " + str(data.get("toolName", "工具"))[:60] + " · " + str(data.get("kind", ""))[:40])
                    elif kind == "permission.requested":
                        raise RuntimeError("该任务需要额外工具权限，请修改任务范围后重新审批")
                    elif kind == "turn.failed":
                        failure = data.get("error")
                        message = failure.get("message") if isinstance(failure, dict) else failure
                        raise RuntimeError(str(data.get("message") or message or "GLM 请求失败")[:240])
                    elif kind == "turn.completed":
                        answer = data.get("response") or response
                        if not isinstance(answer, str) or not answer.strip():
                            raise RuntimeError("ZCode 已结束，本次没有可交付的回复")
                        emit("result", text=answer)
                        return
            raise RuntimeError("ZCode 进程已断开，请检查安装、模型配置与网络")
        finally:
            if proc.poll() is None:
                proc.stdin.close()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()


if __name__ == "__main__":
    try:
        signal.signal(signal.SIGALRM, timeout)
        request = json.load(sys.stdin)
        signal.alarm(15 if request["action"] == "check" else 600)
        run(request)
    except Exception as error:
        emit("error", message=str(error))
        sys.exit(1)
