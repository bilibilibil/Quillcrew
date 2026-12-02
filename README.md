# Quillcrew · 同砚 AI 办公室

Quillcrew 是运行在本机的多 Agent 留言板。你把需求交给秘书，由它分级并拆成子任务；你决定每项任务交给哪个工位、使用哪个模型，以及哪些变更可以合并。点任务卡上的负责人，就能到办公室看进度，再从工位回到同一张卡审 Diff。

![Signal Shelf 演示中的办公室：一个工位等待审阅，另一个正在开发](docs/office.png)

## 从零启动

在 macOS 准备 Python 3.11 或更高版本、Git 2.28 或更高版本。从 GitHub 的 **Code** 菜单复制克隆地址，克隆后进入仓库根目录。应用使用 Python 标准库，网页无需构建。用下面两条命令创建一个独立的练习仓库并启动 Quillcrew。

```sh
python3 scripts/init_example.py "../Signal Shelf"
python3 server.py
```

初始化脚本会打印示例的绝对路径。打开终端中显示的本机地址，选择「项目协作」。默认端口为 8770，如果已被占用，可用 `python3 server.py --port 8771`。按 Ctrl+C 停止服务。再次启动会读取已有任务和审批记录。

## 第一次协作

可以用附带的离线插件走完审批和 Git 流程。它按固定规则完成下面的 Signal Shelf 练习，无需账户。先在**仓库根目录**打包插件。

```sh
mkdir -p .local
python3 -m zipfile -c .local/offline-harness.zip examples/offline-harness
```

1. 在「项目协作 → 工位与连接 → 安装插件或填写模型 ID」安装生成的 ZIP。在「登记项目」粘贴初始化脚本打印的路径，联调命令填 `python3 check_summary.py`。
2. 选择秘书 **离线演示 · planner**，发送这条留言：

   > 给 Signal Shelf 增加项目总览。拆成两项并行任务。后端仅修改 backend/api.py，根据现有项目为 GET /api/projects?status=summary 返回 total、active、paused。前端仅修改 frontend/index.html，在 #summary 展示“全部 2 · 进行中 1 · 已暂停 1”，数字来自统计接口；请求失败显示“统计暂不可用”。保留原有列表和筛选。

3. 打开「拆分与手动指派」。把前端交给「文档助理」，模型选 **离线演示 · frontend**；后端交给「研究助理」，模型选 **离线演示 · backend**。这两个工位是初始角色，也可在办公室创建自己的前后端 Agent。保存后逐项点「批准开发」。
4. 点任一子任务的负责人，到对应工位查看最近一步。交付后点「审这张卡的 Diff」，核对文件范围，再点「确认本地提交」。另一项也需单独审阅，此时示例仓库的 main 仍在基线提交上。
5. 点「运行联调」。通过后打开「审联调 Diff」，点「验收并合并到 main」。在示例仓库运行 `python3 app.py`，终端对应服务地址为 `http://127.0.0.1:8796/`。可检查项目总数、切换状态筛选。重新练习时，为初始化脚本指定新的空目录。

示例基线已有两个项目和五项筛选、页面与错误响应测试。`check_summary.py` 还检查新功能，所以在开发前运行会失败。任务审批后，每个子任务得到独立的 Git 分支和 worktree。联调通过、你确认且目标工作区仍干净、位于原基线时，才会快进合并。

## 审批前核对文件与接口

在「拆分与手动指派」逐项核对两份清单。可修改范围支持多个文件或目录，只读参考填写基线或已审上游提交中的 UTF-8 普通文件，每行一项。参考文件也可以位于可写目录内，此时只读优先。开发模型会分别收到可编辑内容与参考内容。服务在落盘前校验整份交付，并在提交前核对 Git 快照。独立工作区按审批基线及已审上游提交读取文件。

对同一前后端接口，分别选「调用接口」和「提供接口」，填写相同接口名称。系统在审批卡上对照双方声明的方法、路径、成功状态、响应字段类型及错误状态。例如，前端要求 `total:string` 而后端提供 `total:integer` 时，两张卡都会标出差异。可以返回编辑后再批准，也可以明确接受当前差异，确认内容会进入该次审批快照。实际返回值和页面行为由联调验收验证。

## 在办公室处理审阅和返工

办公室的「等我处理」汇总待审批、待审 Diff、执行受阻、待联调和待验收事项。点事项直达对应任务；从子任务负责人进入工位，可查看本轮进度、最近事件时间与待处理批注。

打开待审 Diff，点增加行或删除行前的行号，写下具体要求并保存。选择「退回该子任务返工」，核对原模型和范围后再批准。新工作区从上一轮交付的文件继续修改，未解决的批注随任务送给模型。其他独立子任务的审批与提交继续有效。

从工位点「审这张卡的 Diff」，第二轮默认比较上次交付。用「比较范围」切换任一留存轮次的完整改动。核对后逐条点「确认已修复」，再确认本地提交。每轮新交付在项目 Git 仓库的 `refs/quillcrew/reviews/` 下保留快照。升级前的返工记录仍可查看原有分支与会话，逐轮比较从有快照的交付开始。

## 接入真实模型

| 项目协作连接 | 使用前准备 |
| --- | --- |
| ChatGPT / Codex | 安装支持 `codex exec` 的 Codex CLI，在本机完成 ChatGPT 登录。在秘书列表选择账户可用的模型。 |
| ZCode / GLM | 在 ZCode 配置好提供方和模型。支持桌面版、PATH 中的 CLI，或通过 `BOARD_ZCODE_CLI` 指定程序。按需复制 `plugins/zcode/settings.example.json` 为同目录的 `settings.local.json`，填写自己的 provider 与 model；也可用 `BOARD_GLM_PROVIDER`、`BOARD_GLM_MODEL`、`BOARD_GLM_REASONING` 覆盖。 |
| DeepSeek Harness | 安装提供 headless JSON 事件的 Harness，配置 headless 账户，或在「工位与连接」保存专用凭据并测试连接。密钥写入 macOS 钥匙串。`BOARD_DSH_CLI` 可指定 dsh 的路径，`headless-default` 使用当前 headless 配置。 |

在「工位与连接」选择模型可查看其 Harness 声明的连接测试、取消、续接和额度回报能力。ZCode 使用会话握手，Codex 与 DeepSeek 的模型回执测试会发起短模型调用。DeepSeek 在提供方报告额度不足或限流时记录事件。

在「安装插件或填写模型 ID」可登记账号可用的其他模型。在办公室编辑 Agent 可调整职责、技能、名称和默认模型。项目子任务允许单独指定模型。审批时保存岗位快照，之后编辑或删除 Agent，仍可回看原任务和会话记录。普通「留言工作台」使用 Codex 秘书处理文本和附件，可切换秘书的入口位于「项目协作」。

## 数据与权限

服务监听本机回环地址。SQLite 任务库、交付物、连接诊断、已安装插件和工作区默认在 `本机数据/`，用 `AI_BOARD_DATA_DIR` 可指定独立数据目录。要保留历史 Diff，请一并保留任务数据库、项目仓库及其 worktree。备份前先停止服务。

在线秘书收到留言和基线文件名，开发模型收到需求、接口约定、可修改文件的文本和单独列出的只读参考文本。普通留言附件也会交给所选服务处理。第三方 Python 插件与登记的联调命令以当前本机用户权限运行，请使用自己信任的插件与项目。提交问题报告前检查日志、路径、截图和 Diff 中的个人信息。

## 开发与自测

```sh
python3 -m unittest discover -s tests -v
(cd examples/signal-shelf && python3 -m unittest discover -s tests -v)
python3 -m venv .venv
.venv/bin/python -m pip install -r tests/e2e/requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python tests/e2e/workflow.py
```

浏览器测试会创建临时 Git 仓库、独立数据库和随机本机端口，从页面发起任务，手动指派两个工位，审批、往返办公室、审两份 Diff 并验收。随后打开合并后的示例，验证统计、筛选、统计请求失败时的列表，以及按批注新增的重试按钮。用 `--workspace <新目录>` 可保留测试办公室和示例仓库供复核。可用 `QUILLCREW_BROWSER_CHANNEL=chrome` 选择已安装的 Chrome。

真实联调沿用这套步骤，使用本机 CLI 登录并消耗所选模型额度。前端默认读取 ZCode 的 `BOARD_GLM_MODEL` 环境变量或示例默认值，可传入已登记的完整连接 ID。

```sh
.venv/bin/python tests/e2e/workflow.py --live
```

CI 在 macOS 运行单元、示例和离线浏览器测试，在 Linux 用 Gitleaks 检查 Git 历史。测试无需配置模型账户。服务入口是 `server.py`，Git 工作流在 `studio.py`，文本秘书在 `secretary.py`，前端在 `页面原型/`。如需接入自己的工具，可从离线插件开始。[适配器协议与示例](docs/harness.md)

## 许可

[MIT License](LICENSE)
