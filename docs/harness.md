# 接入一个 Harness

每个插件是一个目录，内含 `plugin.json` 和 Python 入口。可用 `python3 -m zipfile -c harness.zip 插件目录` 打包，在「工位与连接」安装。安装时校验清单和脚本语法。相同 ID 会提示冲突。可运行的协议示例见 [offline-harness](../examples/offline-harness)。

```json
{"protocol":1,"id":"my-harness","name":"My Harness","entry":"adapter.py","models":["my-model"],
 "capabilities":{"connectionTest":"session","cancel":false,"resume":false,"quotaReport":false}}
```

## 能力声明

| 清单字段 | 含义 |
| --- | --- |
| `connectionTest` | `none`、`session` 或 `receipt`。握手模式收到 `action: "check"` 后应返回 `{"type":"ready","model":"请求的模型 ID"}` 并正常退出；回执模式使用一次普通 `run` 验证随机校验词。 |
| `cancel` | 布尔值，说明适配器是否支持主动取消正在执行的模型任务。 |
| `resume` | 布尔值，说明适配器是否支持用原会话继续执行。 |
| `quotaReport` | 布尔值，说明适配器是否能返回提供方的结构化额度状态。支持时发送 `{"type":"quota","status":"exhausted"}` 或 `rate_limited`。 |

能力由适配器作者声明，Quillcrew 会校验字段类型并在连接面板显示。旧插件仍可执行任务，缺失的能力默认关闭。当前面板提供连接测试；取消和续接为能力信息。内置适配器均未开放原生取消或原会话续接。额度事件记录提供方报告的状态和观察时间。

## 调用与事件

项目协作每次调用会启动一个入口进程，从标准输入传入 JSON 对象，包含 `action: "run"`、`model` 和 `prompt`。每行标准输出是一条 JSON 事件，应即时刷新缓冲区。适配器可发送以下事件。

| type | 字段及作用 |
| --- | --- |
| session | `session` 记录会话 ID，`model` 应与审批模型一致 |
| progress | `message` 显示在任务卡和办公室 |
| result | `text` 为最终文本。项目秘书返回含 priority、reason、contract、items 的 JSON 文本，开发岗位返回含 files 的 JSON 文本 |
| error | `message` 为面向用户的错误信息，进程以非零状态结束 |

普通留言工作台同样发送 `action: "run"`，未指派具体模型时请求可省略 `model`。通用插件可为这种请求选择默认模型。内置 ZCode 适配器额外支持独立的 `check` 请求。插件的标准输出、错误信息和任务会话中均应避免写入密钥。页面登记模型 ID 只添加选项，实际可用性取决于连接端的账号和模型配置。

项目开发调用的工作目录是独立临时目录。标准输入里的 `writePaths` 对应可写范围，`files` 为其中已有的文本，`readOnlyFiles` 单独提供参考内容。插件返回交付清单，宿主核对路径并写入任务工作区。安装的 Python 适配器仍以当前本机账户运行。
