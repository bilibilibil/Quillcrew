"""Exercise the project collaboration UI against a fresh server and Git repository."""
import argparse
from contextlib import contextmanager, nullcontext
from http.server import ThreadingHTTPServer
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
REQUEST = ('为 Signal Shelf 增加项目总览。拆成恰好两项无上游依赖的并行任务。'
           '后端只修改 backend/api.py，projects("summary") 根据现有 PROJECTS 动态返回 '
           '200 和 {total,active,paused}，保留所有列表筛选和错误响应。'
           '前端只修改 frontend/index.html，保留原有筛选，在 #summary 独立显示'
           '“全部 2 · 进行中 1 · 已暂停 1”，数字来自 GET /api/projects?status=summary；'
           '统计请求失败显示“统计暂不可用”，列表仍可使用。双方只读参考对方的上述文件。'
           '双方各声明一个 summary 接口，前端 consume、后端 provide，路径 /api/projects?status=summary、'
           '方法 GET、成功状态 200，字段 total、active、paused 均为 integer，errors 均为空数组。')

NOTE = ("统计请求失败后目前只能刷新页面。请在失败提示旁添加 #retry-summary 重试按钮，"
        "点击只重试统计请求；成功后移除按钮，保留现有列表和筛选状态。")


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


@contextmanager
def server(folder):
    env = dict(os.environ, AI_BOARD_DATA_DIR=str(folder))
    proc = subprocess.Popen([sys.executable, "-u", "server.py", "--port", "0"], cwd=ROOT,
                            env=env, stdout=subprocess.PIPE, text=True)
    try:
        address = proc.stdout.readline().strip()
        if not re.fullmatch(r"http://127\.0\.0\.1:[1-9]\d*/", address):
            raise RuntimeError("Quillcrew did not start")
        yield address
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        proc.stdout.close()


def install_demo(page, url):
    package = BytesIO()
    with ZipFile(package, "w") as archive:
        for name in ("adapter.py", "plugin.json"):
            archive.write(ROOT / "examples/offline-harness" / name, name)
    reply = page.request.post(url + "api/plugins/install", data=package.getvalue(),
                              headers={"Origin": url.rstrip("/"), "Content-Type": "application/zip"})
    assert reply.ok, reply.text()


def verify_page(page, repo):
    # Serve the merged page with its actual API. Override only the error-case request.
    sys.path.insert(0, str(repo))
    try:
        from app import Handler
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
            worker = threading.Thread(target=http.serve_forever, daemon=True)
            worker.start()
            try:
                page.goto(f"http://127.0.0.1:{http.server_port}/")
                expect(page.locator("#summary")).to_have_text(re.compile(r"全部\s*2\s*·\s*进行中\s*1\s*·\s*已暂停\s*1"))
                page.select_option("#status", "active")
                expect(page.locator("#projects li")).to_have_text(["Cedar"])
                page.route("**/api/projects?status=summary", lambda route: route.fulfill(status=503))
                page.reload()
                expect(page.locator("#summary")).to_contain_text("统计暂不可用")
                expect(page.locator("#projects li")).to_have_count(2)
                page.select_option("#status", "paused")
                expect(page.locator("#projects li")).to_have_text(["Ember"])
                page.unroute("**/api/projects?status=summary")
                page.click("#retry-summary")
                expect(page.locator("#summary")).to_contain_text(re.compile(r"全部\s*2"))
                expect(page.locator("#retry-summary")).to_have_count(0)
                expect(page.locator("#projects li")).to_have_text(["Ember"])
            finally:
                http.shutdown()
                worker.join()
    finally:
        sys.path.pop(0)


def exercise(page, url, repo, args):
    if not args.live:
        install_demo(page, url)
    page.goto(url + "studio.html")
    page.click("#connections")
    probe = args.frontend if args.live else "demo/frontend"
    page.select_option("#probeProfile", probe)
    expect(page.locator("#probeCaps")).to_contain_text("适配器握手")
    page.click("#probeButton")
    expect(page.locator("#probeResult")).to_contain_text("通过", timeout=100_000)
    page.locator("#connectionDialog [data-close]").click()
    page.click("#register")
    page.fill("#path", str(repo))
    page.fill("#test", "python3 check_summary.py")
    page.click("#projectForm .primary")
    expect(page.locator("#projectDialog")).not_to_be_visible()
    page.select_option("#secretary", args.secretary if args.live else "demo/planner")
    page.fill("#message", REQUEST)
    page.click("#send")
    page.wait_for_function("current()?.state === 'draft' || current()?.state === 'plan_error'", timeout=685_000)
    assert page.evaluate("current().state") == "draft", page.evaluate("current().current")
    initial = page.evaluate("current().items")
    front = next(i for i in initial if i["scope"].startswith("frontend"))
    back = next(i for i in initial if i["scope"].startswith("backend"))
    assert "backend/api.py" in front["readOnly"] and "frontend/index.html" in back["readOnly"]
    assert [s["role"] for s in front["interfaces"]] == ["consume"]
    assert [s["role"] for s in back["interfaces"]] == ["provide"]
    print("Secretary distinguished write paths, read-only references and the two interface roles.", flush=True)
    page.click("[data-op=edit]")
    rows = page.locator("[data-row]")
    expect(rows).to_have_count(2)
    for row in rows.all():
        scope = row.locator("[data-field=scope]").input_value()
        front = scope.startswith("frontend")
        assert front or scope.startswith("backend"), scope
        role = "frontend" if front else "backend"
        if front:
            row.locator('[data-spec=fields]').fill("total:string, active:integer, paused:integer")
        row.locator("[data-field=scope]").fill("frontend/index.html" if front else "backend/api.py")
        row.locator("[data-field=agent]").select_option("writer" if front else "analyst")
        row.locator("[data-field=profile]").select_option(getattr(args, role) if args.live else "demo/" + role)
        for dependency in row.locator("[data-dep]").all():
            dependency.uncheck()
    page.click("#save")
    page.wait_for_function("!editor.open && !busy && current().items.every(i => i.profile)")
    warning = page.locator(".contractWarnings").first
    expect(warning).to_contain_text("total string / integer")
    if args.workspace:
        warning.locator("..").screenshot(path=args.workspace / "contract-conflict.png")
    current_front = next(i for i in page.evaluate("current().items") if i["scope"].startswith("frontend"))
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.click(f'#item-{current_front["id"]} [data-op=approve]')
    assert page.evaluate("current().items.every(i=>i.state==='draft' && !i.branch)")
    # Verify the server also checks the discrepancy for clients that bypass this dialog.
    blocked = page.evaluate("""async id=>{
        try{await api('approve',{id:current().id,child:id,version:current().version});return ''}
        catch(e){return e.message}
    }""", current_front["id"])
    assert "接口冲突" in blocked
    page.click("[data-op=edit]")
    for row in page.locator("[data-row]").all():
        if row.locator("[data-field=scope]").input_value().startswith("frontend"):
            row.locator('[data-spec=fields]').fill("total:integer, active:integer, paused:integer")
    page.click("#save")
    page.wait_for_function("!editor.open && !busy && current().conflicts.length===0")
    print("Conflict was visible before approval, rejected by the server, then corrected.", flush=True)
    items = page.evaluate("current().items")
    assert len({i["agent"] for i in items}) == len({i["profile"] for i in items}) == 2
    assert all(i["state"] == "draft" and not i.get("branch") for i in items)
    for item in items:
        page.click(f'#item-{item["id"]} [data-op=approve]')
        page.wait_for_function("id => !busy && current().items.find(i=>i.id===id).state !== 'draft'", arg=item["id"])
    backend, front = sorted(items, key=lambda i: i["scope"])
    flow_id = page.evaluate("current().id")

    def from_seat(item):
        page.click(f'#item-{item["id"]} .assigneeLink')
        expect(page.locator("#originCard h3")).to_have_text(item["title"])
        expect(page.locator("#originCard p").first).not_to_be_empty()
        if args.screenshot and item == backend:
            page.locator(".officeRoom").first.screenshot(path=args.screenshot, animations="disabled")
        page.wait_for_function("""id => backendState?.officeTasks.some(i=>i.id===id && ['review','error'].includes(i.state))""",
                               arg=item["id"], timeout=685_000)
        assert page.locator("#originCard a.primary").count(), page.locator("#originCard").inner_text()
        inbox_link = page.locator(f'#attentionList a[href="/studio.html#{flow_id}/{item["id"]}/diff"]')
        expect(inbox_link).to_contain_text("待审 Diff")
        page.click("#originCard a.primary")
        expect(page.locator("#review[open] #patch")).to_contain_text(item["scope"])

    def commit(item):
        page.click("#confirm")
        page.wait_for_function("id => !busy && current().items.find(i=>i.id===id).state==='committed'", arg=item["id"])

    from_seat(backend)
    commit(backend)
    backend_record = page.evaluate("id => current().items.find(i=>i.id===id)", backend["id"])
    print("Backend approved and committed.", flush=True)
    from_seat(front)
    line = page.locator("#patch .diffLine.plus").filter(has_text="统计暂不可用").first
    line.locator("[data-line]").click()
    page.fill("#noteText", NOTE)
    page.click("#noteForm button")
    expect(page.locator("#patch .inlineNote")).to_have_text(NOTE)
    expect(page.locator("#confirm")).to_be_disabled()
    page.click("#reviseReview")
    page.wait_for_function("id => !busy && current().items.find(i=>i.id===id).state==='draft'", arg=front["id"])
    page.goto(url + "?view=office")
    target = f'/studio.html#{flow_id}/{front["id"]}'
    page.locator(f'#attentionList a[href="{target}"]').click()
    page.click(f'#item-{front["id"]} [data-op=approve]')
    page.wait_for_function("id => !busy && current().items.find(i=>i.id===id).attempt===2", arg=front["id"])
    print("Round two dispatched with the inline note.", flush=True)
    from_seat(front)
    expect(page.locator("#reviewRound")).to_have_value("2/changes")
    expect(page.locator("#patch")).to_contain_text("retry-summary")
    page.select_option("#reviewRound", "1/full")
    expect(page.locator("#patch .inlineNote")).to_have_text(NOTE)
    code = page.locator("#patch .diffLine").evaluate_all(
        "lines => lines.flatMap(line => [...line.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent))")
    assert not any("retry-summary" in line for line in code)
    page.select_option("#reviewRound", "2/changes")
    page.locator("[data-resolve]").click()
    expect(page.locator("#reviewNotes")).to_contain_text("第 2 轮已确认")
    commit(front)
    assert page.evaluate("id => current().items.find(i=>i.id===id)", backend["id"]) == backend_record
    print("Both rounds reviewed. Backend approval, event log and commit are identical.", flush=True)
    approved = page.evaluate("current().items")
    assert len({i["branch"] for i in approved}) == 2
    for i in approved:
        approval = i["approval"]
        assert approval["readOnly"] and approval["writePaths"] == [i["scope"]]
        assert git(repo, "diff", "--name-only", i["start"], i["commit"]).splitlines() == approval["writePaths"]
        assert all(git(repo, "rev-parse", i["start"] + ":" + path) == git(repo, "rev-parse", i["commit"] + ":" + path)
                   for path in approval["readOnly"])
    assert all(i.get("session") and i["approval"]["profile"] == i["profile"] for i in approved)
    assert git(repo, "rev-parse", "HEAD") == page.evaluate("current().project.base")
    page.click("[data-op=test]")
    page.wait_for_function("['tested','failed'].includes(current()?.state)")
    assert page.evaluate("current().state") == "tested", page.evaluate("current().output")
    page.click('[data-op=diff][data-id=""]')
    for item in items:
        expect(page.locator("#patch")).to_contain_text(item["scope"])
    page.click("#confirm")
    page.wait_for_function("current()?.state === 'done'")
    assert git(repo, "rev-parse", "main") == page.evaluate("current().head")
    assert git(repo, "status", "--porcelain") == ""
    print("Accepted flow", flow_id, "frontend", front["id"], "backend", backend["id"], flush=True)
    page.goto(url + "?view=office")
    expect(page.locator("#attentionList")).to_contain_text("当前没有待处理事项")
    verify_page(page, repo)
    print("Accepted and merged to main. Summary, filter and service failure verified in Chromium.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="use authenticated model CLIs; may consume quota")
    parser.add_argument("--secretary", default="codex/gpt-6.1-terra")
    parser.add_argument("--frontend", default="zcode/" + os.getenv("BOARD_GLM_MODEL", "GLM-5.4"))
    parser.add_argument("--backend", default="deepseek/headless-default")
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--workspace", type=Path, help="retain the sample Git repository and office data in a new directory")
    args = parser.parse_args()
    if args.workspace:
        args.workspace.mkdir(parents=True, exist_ok=False)
    with (nullcontext(args.workspace) if args.workspace else tempfile.TemporaryDirectory()) as temp:
        repo = Path(temp).resolve() / "Signal Shelf"
        subprocess.run([sys.executable, str(ROOT / "scripts/init_example.py"), str(repo)], check=True)
        with server(repo.parent / "data") as url, sync_playwright() as pw:
            browser = pw.chromium.launch(channel=os.getenv("QUILLCREW_BROWSER_CHANNEL"))
            try:
                page = browser.new_page(viewport={"width": 1360, "height": 900})
                page.set_default_timeout(15000)
                exercise(page, url, repo, args)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
