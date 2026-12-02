"""One Harness invocation for development and connection checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import credential


def emit(kind, **data):
    print(json.dumps(dict(type=kind, **data), ensure_ascii=False), flush=True)


def failure(reason):
    # Provider diagnostics may contain request headers. Return classified messages only.
    message = str(reason).lower()
    if any(s in message for s in ("missing_credential", "no api key", "401", "unauthorized", "invalid api key")):
        return "DeepSeek 凭据缺失或认证失败，请检查工位与连接"
    if any(s in message for s in ("quota", "balance", "insufficient", "402", "429", "rate_limit", "rate limit")):
        return "DeepSeek 额度不足或请求受限，请检查账户额度后重试"
    return "DeepSeek 运行失败，请检查 Harness 的模型设置、网络或账户状态"


def run(request):
    bundled = Path("/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh")
    cli = os.getenv("BOARD_DSH_CLI") or (str(bundled) if bundled.is_file() else "dsh")
    env = os.environ.copy()
    command = [cli, "--profile", "headless"]
    key = credential.load()
    if key:
        env["DEEPSEEK_API_KEY"] = key
    elif not env.get("DEEPSEEK_API_KEY") and (Path(env.get("DSH_HOME", Path.home()/".dsh"))/".credentials.yaml").is_file():
        command += ["--patch", str(Path(__file__).with_name("stored-auth.yml").resolve())]
    model = request.get("model", "headless-default")
    with tempfile.TemporaryDirectory() as work:
        if model != "headless-default":
            overlay = Path(work) / "task-model.yml"
            overlay.write_text(json.dumps([{"id": "agent-default-model",
                                            "config": {"provider": "deepseek-official", "model": model}}]))
            command += ["--patch", str(overlay)]
        command += ["--json", "--permission-mode", "read-only", "--approval-policy", "never", "-"]
        with subprocess.Popen(command, cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env, text=True) as proc:
            exchange(proc, request["prompt"], model)


def exchange(proc, prompt, model):
    proc.stdin.write(prompt)
    proc.stdin.close()
    result = None
    for line in proc.stdout:
        e = json.loads(line)
        if e["type"] == "session":
            emit("session", model=model, session=e["sessionId"])
        elif e["type"] == "status":
            emit("progress", message=f"DeepSeek · {e['phase']} · 第 {e.get('step', 1)} 步")
        elif e["type"] in ("final", "error"):
            if e["type"] == "error" or e.get("reason", {}).get("kind") != "completed":
                reason = e.get("reason") or e.get("message")
                message = failure(reason)
                if message.startswith("DeepSeek 额度不足"):
                    limited = any(word in str(reason).lower() for word in ("429", "rate_limit", "rate limit"))
                    emit("quota", status="rate_limited" if limited else "exhausted")
                raise ValueError(message)
            result = e.get("text")
    if proc.wait() or not result:
        raise ValueError("Harness 没有返回完整答复，请检查 headless --json 入口")
    emit("result", text=result)


if __name__ == "__main__":
    try:
        run(json.load(sys.stdin))
    except FileNotFoundError:
        emit("error", message="找不到 DeepSeek Harness CLI")
        sys.exit(1)
    except Exception as exc:
        emit("error", message=str(exc) if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError)
             else "DeepSeek Harness 返回无效事件或无法启动")
        sys.exit(1)
