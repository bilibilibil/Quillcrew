# 接入一个 Harness

每个插件是一个目录，内含 `plugin.json` 和 Python 入口。可用 `python3 -m zipfile -c harness.zip 插件目录` 打包，在「工位与连接」安装。安装时校验清单和脚本语法。相同 ID 会提示冲突。可运行的协议示例见 [offline-harness](../examples/offline-harness)。

```json
{"protocol":1,"id":"my-harness","name":"My Harness","entry":"adapter.py","models":["my-model"]}
```

项目协作每次调用会启动一个入口进程，从标准输入传入 JSON 对象，包含 `action: "run"`、`model` 和 `prompt`。每行标准输出是一条 JSON 事件，应即时刷新缓冲区。适配器可发送以下事件。

| type | 字段及作用 |
| --- | --- |
| session | `session` 记录会话 ID，`model` 应与审批模型一致 |
| progress | `message` 显示在任务卡和办公室 |
| result | `text` 为最终文本。项目秘书返回含 priority、reason、contract、items 的 JSON 文本，开发岗位返回含 files 的 JSON 文本 |
| error | `message` 为面向用户的错误信息，进程以非零状态结束 |

普通留言工作台同样发送 `action: "run"`，未指派具体模型时请求可省略 `model`。通用插件可为这种请求选择默认模型。内置 ZCode 适配器额外支持独立的 `check` 请求。插件的标准输出、错误信息和任务会话中均应避免写入密钥。页面登记模型 ID 只添加选项，实际可用性取决于连接端的账号和模型配置。
