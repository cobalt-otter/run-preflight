# RunPreflight · AI 编程任务开工检查

用一条离线命令生成回执。每项检查都带有状态、证据来源和必要的下一步。你可以分别看到申请的模型、当前进程可以读取的内容，以及还缺什么证据。

[打开独立中文教程](quickstart.zh-CN.html) · [English](README.md) · [观测格式](docs/observations.md)

## 三步上手

1. 安装 Python 3.9 或更高版本。本机有 Git 2.39 或更高版本时，可以同时检查仓库。
2. 从 [发布页](https://github.com/cobalt-otter/run-preflight/releases) 下载并解压 `run-preflight-1.0.0.zip`，在解压目录打开终端。
3. 执行下面的合成示例。Windows 用户把 `python3` 换成 `py -3`，源码用户把 `run-preflight.pyz` 换成 `run_preflight.py`。

```sh
python3 run-preflight.pyz --observations examples/demo.json --run-id demo-01 --github-repo example/demo --model demo-model --effort high --require model
```

示例回执中，`model` 显示 **verified**。合成记录有模型名，缺少推理强度字段，所以 `effort` 为 **unknown**。记录说明该次运行无法使用持久 Goal，因此 `goal` 为 **blocked**。GitHub 连接器能够读取仓库；本机的历史推送记录则显示凭据缺失。

## 检查自己的目录

```sh
python3 run-preflight.pyz --target "." --expect-cwd "." --format json
```

`--target` 指定被检查目录。`--expect-cwd` 对照启动命令时的实际工作目录。默认隐藏本地路径；需要在自己的终端查看路径时，加 `--show-paths`。目录存在、实际列出目录条目、写入权限分别出现在独立行。写入和网络连通性保留为未知。

新增 `--format markdown` 可输出适合 GitHub Actions Job Summary 的转义 Markdown 表格。注意：不加 `--require` 时退出码 0 只代表回执生成成功（Markdown 表头会明确标为 `REPORT ONLY`）；只有指定 `--require CHECK` 后才会在未满足门禁时返回 1。

返回码 **0** 表示已正常生成回执。多次使用 `--require 检查名` 可设置必要条件；任一项未验证时返回 **1**。输入格式错误返回 **2**。要求 `git_status` 只表示已查到 Git 状态；请在详情中查看 clean 或 dirty。

## 范围与隐私

本工具不安装依赖，不启动推理，不读取令牌或浏览器会话，不执行推送，也不试写目标目录。Git 检查涵盖普通工作树中的索引及已跟踪文件，跳过未跟踪文件和子模块工作树。链接工作树、复杂配置、过滤器或分离索引会限制可得结论。

观测文件上限为 32 KiB，只接受明确列出的脱敏字段。命令传入的运行标识与仓库名必须匹配，相关外部证据才会生效。提供者对观测的真实性和时效性负责。真实任务缺少该次执行的元数据时，模型或推理强度应保留为未知。

[MITNC-1.0 许可证](LICENSE) · [依赖说明](NOTICE.md) · [更新记录](CHANGELOG.md)
