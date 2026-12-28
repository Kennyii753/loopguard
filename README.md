# Loopguard

**小模型开始复读时，及时停住输出。** 适合检查蒸馏数据、回放异常回答，或接在本机的 OpenAI 兼容服务和 Ollama 前面。

> “灭火、灭火器、谜语、灭火、灭火器、谜语……”

这条 [完整样本](examples/distill_sample.jsonl) 有 77 个字符。均衡模式下，第 66 个字符触发截断，后面 11 个字符不会再转发。如果继续读完，复读指数会从 76 升到 **91/100**。

[![Loopguard 复读检测台，显示复读走势和截断预览](docs/preview.png)](docs/index.html)

### 先试一下

下载源码后，直接用浏览器打开 [docs/index.html](docs/index.html)。输入内容只在浏览器内处理。切换样本、拖动阈值、按「模拟流式输出」，可以观察分数何时越线。网页使用本地 JavaScript，模拟时不会调用模型。

需要命令行或 Python API 时，在仓库根目录用 Python 3.10+ 安装。运行时只依赖标准库。

```sh
python -m pip install .
loopguard demo
loopguard check "灭火、灭火器、谜语、灭火、灭火器、谜语、灭火、灭火器、谜语。" --json
```

也可以用 `python -m loopguard` 代替 `loopguard`。支持从标准输入读取一条回答。加 `--fail-on-loop` 后，检出循环返回退出码 1，参数或输入错误返回 2。

### 批量清洗蒸馏数据

```sh
loopguard filter examples/distill_sample.jsonl -o clean.jsonl --rejected review.jsonl
```

默认读取每行的 `response` 及可选的 `prompt`。可用 `--field output --prompt-field instruction` 改字段。正常记录原样写入，待复核记录保留原数据、行号和判定证据。输出文件必须是新路径。遇到坏行会报行号并停止，之前写入的部分会保留。建议先检查 [样例与预期](examples/README.md)，在自己的数据上校准阈值。

### Python 接入

```python
from loopguard import StreamGuard, analyze

answer = "灭火、灭火器、谜语、" * 5
result = analyze(answer, prompt="讲个消防笑话")
print(result.score, result.evidence)
print(answer[:result.stop_at])  # 未触发时 stop_at 为 None，保留全文

guard = StreamGuard(preset="balanced")
sent = 0
for chunk in [answer[:7], answer[7:19], answer[19:]]:
    state = guard.feed(chunk)
    keep = len(chunk) if not state.should_stop else state.stop_at - sent
    print(chunk[:keep], end="", flush=True)
    sent += keep
    if state.should_stop:
        break  # 接真实流时也要关闭生成器或网络连接
else:
    state = guard.finish()  # 检查结尾没有标点的最后一句
```

每条回答创建一个 `StreamGuard`。`feed()` 一旦触发就锁定结果，跨块统计，偏移按原文 Unicode 码点计算。`stop_at` 是可保留的字符数，包含触发字符。已发出的内容无法撤回。`analyze()` 返回全文峰值和峰值证据，另外记录首次越线位置。证据中的 `start` 和 `end` 对应原文左闭右开切片。

### 本机代理

先启动你的模型服务。以下两条命令任选其一，默认监听 `127.0.0.1:8088`。

```sh
# Ollama 默认上游
loopguard proxy --upstream http://127.0.0.1:11434

# OpenAI 兼容上游示例
loopguard proxy --upstream http://127.0.0.1:8000/v1 --preset code-friendly
```

| 客户端 | 客户端地址 | 流式接口 |
| --- | --- | --- |
| Ollama | `http://127.0.0.1:8088` | `/api/chat`、`/api/generate` |
| OpenAI 兼容 SDK | `http://127.0.0.1:8088/v1` | `/v1/chat/completions`、`/v1/completions` |

例如，已安装 OpenAI Python SDK 时可这样调用。把环境变量设成自己上游的模型名与凭据，密钥由客户端传入，只连接可信上游。

```python
import os
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8088/v1", api_key=os.environ["OPENAI_API_KEY"])
with client.chat.completions.create(
    model=os.environ["MODEL_NAME"],
    messages=[{"role": "user", "content": "讲个消防笑话"}],
    stream=True,
) as stream:
    for part in stream:
        if part.choices:
            print(part.choices[0].delta.content or "", end="")
```

- OpenAI 请求需要 `stream=true`，Ollama 默认流式。只支持单候选，非流式回答直接透传。还支持 `GET /v1/models` 和 `GET /api/tags`。
- 仅检查可见文本。工具调用参数和思考字段不参与评分。命中时关闭上游连接，保留当前块的安全前缀，并发出 `length` 终止事件。OpenAI 流另发 `[DONE]`。终止事件含 `loopguard` 字段，其中有 `reason`、`kind`、`score`、`stop_at`。
- 主动截断时通常拿不到上游的最终用量，服务端是否停止推理取决于其断连处理。截断后的 JSON 或代码可能不完整，使用前请校验。
- 这是本机开发代理。请求体最多 16 MiB，单个事件最多 2 MiB，I/O 超时 120 秒。客户端需提供 Content-Length。暂不支持压缩流、Responses API、并行多候选或请求分块上传。不要作为公网网关部署。

### 指数如何计算

默认阈值为 70，可切换 `strict`（60）、`balanced`（70）或 `code-friendly`（90）。`--threshold 1..100` 或 Python 的 `threshold=` 可以覆盖预设。指数是各规则历史最高分，表示观察到的重复强度，不能当成概率。

| 信号 | 规则 |
| --- | --- |
| `ngram` | 跟踪最长 96 个归一化字符的连续周期。周期为 1、2、3、4 及以上时，分别重复 10、5、4、3 遍达到 76 分 |
| `template` | 去掉开头序号，比较相邻长句的字符二元组，Dice 相似度至少 0.6 时累计。连续 3 句得 60 分，4 句得 85 分 |
| `echo` | 跟踪 4–96 字的归一化提问，在短窗口内第 3 次复述得 75 分 |
| `recurrence` | 在最多 192 字内追踪不重叠的 6 字片段，出现 5 次且平均占用不超过 18 字时得 75 分 |

匹配忽略大小写、空白和多数标点。跳过三反引号代码块，遇到表格分隔符、等号或花括号会重置局部匹配。纯数字不计入周期与短语回环。诗歌、固定格式和有意重复可能误报，代码块内部复读、改写绕圈或单纯离题可能漏报。**答非所问只能通过复述或回环迹象推测，无法直接判定语义相关性。**

### 开发与部署

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
```

代理集成测试使用本机模拟服务，无需 API Key 或 GPU。装有 Node.js 18+ 时，测试还会比较 Python 和浏览器对同一语料的分数、规则、证据和偏移。静态演示无需构建，可将 GitHub Pages 的发布目录设为当前发布分支的 `/docs`。

[MIT License](LICENSE)
