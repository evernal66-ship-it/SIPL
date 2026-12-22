# 构建 SIPL 公用版

## 在 Windows 上构建

需要 Windows 10/11 x64、.NET Framework 4.8 和 Windows 元数据文件、PowerShell、64 位 Python 3.12 或 3.13，另需 WebView2 运行桌面应用。为源码、依赖、发行文件和解包后的测试副本预留约 4 GB。建议使用较短的路径。

下载 [v2.0.0 完整 ZIP](https://github.com/evernal66-ship-it/SIPL/releases/download/v2.0.0/SIPL-Win64.zip) 和 [SHA256SUMS.txt](https://github.com/evernal66-ship-it/SIPL/releases/download/v2.0.0/SHA256SUMS.txt)。若检出其他版本，请使用该版本配套资源。先核对 ZIP 摘要，再在一份全新的源码目录中运行下列命令。

```powershell
Get-FileHash -LiteralPath 'D:\Downloads\SIPL-Win64.zip' -Algorithm SHA256
.\build.ps1 -Archive 'D:\Downloads\SIPL-Win64.zip' -Target .\release
```

- `restore_assets.py` 在写入前比对 `assets.lock.json` 中列出的文件。只恢复内置 Python、依赖、WebView2 DLL、ONNX 模型、分词文件和公开课程资源及期末 B 卷。忽略 ZIP 内的应用源码、桌面程序及清单。若遇同名文件内容不同则停止。
- `SIPL/desktop/build.ps1` 与 `build-pdf.ps1` 调用 Windows 自带的 C# 编译器构建桌面主程序及 PDF 导入工具。
- `release.py` 检查资源、题库、图示和禁止带入的文件，生成完整 ZIP，逐项验证后再把它嵌入自解包 EXE，同时输出 SHA-256。请使用不存在的输出目录。
- 构建依赖同版本发行资源，尚未提供从上游重新量化全部模型或重建课程页图的流水线。编译和压缩时间戳可能改变文件摘要。用于构建的依赖版本见 [runtime_versions.txt](SIPL/runtime_versions.txt)。

需要制作 Windows 安装包时，按[安装包构建说明](installer/README.md)使用已校验的发行 ZIP 和 WiX 3.14.1。

## 验收

将新生成的 ZIP 解压到空目录，执行 `SIPL\Check.cmd`。它先逐项校验文件，再使用隔离数据和模拟服务执行测试。需要另做桌面验收时，分别点「先跳过」「设置」「练习室」「信号处理」，用合成示例查看波形、频谱和语谱图。测试连接可能消耗你的模型额度，离线验收无需点击。

使用 Node.js 24 可运行 `node worker/test.mjs`。它只用内存 SQLite 和本地产生的临时测试数据，不需要云账号。

## 目录

| 路径 | 内容 |
| --- | --- |
| `SIPL/desktop/` | Windows 桌面外壳、解包和 PDF 导入 |
| `SIPL/desktop_host.py`、`SIPL/web/` | 本机接口、单窗口、设置和图表 |
| `SIPL/speech/`、`SIPL/course/` | 信号处理、语音工具、实验和练习题库 |
| `SIPL/lesson06/`、`SIPL/lesson09/` | 讲义检索、教学与练习室 |
| `SIPL/model_services.py`、`SIPL/public_accounts.py` | 服务商协议和当前用户的模型配置 |
| `SIPL/local_learning.py`、`SIPL/usage_counts.py` | 本机推荐和独立可选的计数提交 |
| `docs/` | 可部署到 GitHub Pages 的静态站点 |
| `worker/` | 可选的按日汇总服务及其本地测试 |

自行发行时请先检查 `usage_counts.py` 的 `ENDPOINT`，没有自己的合法接收端时应保持为空。替换接收地址后原先的同意不会沿用。请在同意前保持关闭，解释用途、字段、保留时间和退出方式。发布时只分发全新构建结果及许可文件，不要打包运行过的用户目录。
