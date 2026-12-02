"""Non-interactive ChatGPT adapter. Keep model output separate from event messages."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def emit(kind, **data):
    print(json.dumps(dict(type=kind, **data), ensure_ascii=False), flush=True)


def run(request):
    model = request.get("model", "gpt-6.1-terra")
    with tempfile.TemporaryDirectory() as temp:
        output = Path(temp) / "answer"
        command = ["codex", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
                   "--sandbox", "read-only", "--disable", "shell_tool", "--json", "-m", model,
                   "--output-last-message", str(output), "-"]
        with subprocess.Popen(command, cwd=temp, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True) as proc:
            proc.stdin.write(request["prompt"])
            proc.stdin.close()
            for line in proc.stdout:
                event = json.loads(line)
                if event["type"] == "thread.started":
                    emit("session", model=model, session=event["thread_id"])
                elif event["type"] == "turn.started":
                    emit("progress", message="Codex 已开始处理任务")
                elif event["type"] in ("turn.failed", "error"):
                    err = event.get("error", event)
                    raise RuntimeError(str(err.get("message", "Codex 调用失败"))[:280])
            if proc.wait() or not output.is_file():
                raise RuntimeError("Codex 没有返回交付物，请检查登录与额度")
            emit("result", text=output.read_text())


if __name__ == "__main__":
    try:
        run(json.load(sys.stdin))
    except Exception as exc:
        emit("error", message=str(exc))
        sys.exit(1)
