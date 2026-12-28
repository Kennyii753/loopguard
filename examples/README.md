# 测试语料

在已安装 Loopguard 的仓库根目录中运行以下命令。

```sh
loopguard demo
loopguard check "请再想一想。请再想一想。请再想一想。" --json
loopguard filter examples/distill_sample.jsonl -o clean.jsonl --rejected review.jsonl
```

[distill_sample.jsonl](distill_sample.jsonl) 使用 UTF-8，每行含 `id`、`prompt`、`response`。

| 编号 | 样本 | 均衡模式 |
| --- | --- | --- |
| sample-001 | 灭火器谜语 | 拦截 |
| sample-002 | 知识蒸馏 | 保留 |
| sample-003 | 换词套句 | 拦截 |
| sample-004 | 快速排序代码 | 保留 |
| sample-005 | 反复复述提问 | 拦截 |
| sample-006 | HTTP 状态码表格 | 保留 |

预期输出 `kept=3 rejected=3`。拦截记录在 `review.jsonl` 的 `record` 字段，诊断在 `loopguard` 字段。请使用新的输出路径，工具拒绝覆盖现有文件。

[regression.jsonl](regression.jsonl) 另含 12 条手写用例，`expected_stop` 是预期布尔值。这些样例用于回归检查，不能代表真实模型上的准确率。
