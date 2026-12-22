# SIPL 公用版 Windows 安装包

单个 `SIPL-Setup-Win64.msi` 包含完整版 ZIP 内的应用、运行环境、题库和本地模型。安装向导使用简体中文，面向 Windows 10/11 x64。运行应用需要 .NET Framework 4.8 与 Microsoft Edge WebView2。建议系统盘预留 2 GB。

## 安装和卸载

1. 从同一版发行页核对安装包的 SHA-256。此安装包未签名，请保留 Windows 安全防护。
2. 双击 MSI，按向导安装到当前用户的 `%LOCALAPPDATA%\Programs\SIPL-Public`。安装本身不需要模型密钥或在线下载组件。组织管理的电脑仍可能对 MSI 安装施加限制。
3. 从桌面或开始菜单打开「SIPL 公用版」。首次运行可先跳过模型设置，使用本地分析和练习。在线讲解需使用自己的模型账号或 API 密钥。
4. 在 Windows「设置 → 应用」中选择「SIPL 公用版」卸载。学习记录和连接设置保留在 `%LOCALAPPDATA%\SIPL-Public\profile`。如果要移除密钥，请在卸载前先通过应用设置操作。

完整学习包限非商业用途。请参阅[来源与使用范围](../SIPL/来源与使用范围.txt)及[隐私说明](../SIPL/隐私说明.txt)。

## 由完整 ZIP 构建 MSI

需要 Windows x64、Python 3.12 或更新版本、[WiX 3.14.1 的 wix314-binaries.zip](https://github.com/wixtoolset/wix3/releases/download/wix3141rtm/wix314-binaries.zip)，以及由[公用版构建流程](../BUILD.md)生成的 `SIPL-Win64.zip`。使用自己构建或已核对来源和哈希的发行 ZIP。工作目录宜短，预留 3 GB。无须全局安装 WiX。

下列命令从仓库根目录执行，假定 WiX 压缩包在当前目录、应用 ZIP 和校验值在 `release` 目录。输出目录必须是新目录。

```powershell
$line = (Select-String -LiteralPath .\release\SHA256SUMS.txt -Pattern '  SIPL-Win64\.zip$').Line
if (-not $line) { throw 'Missing release digest' }
python -B -X utf8 .\installer\make_msi.py .\release\SIPL-Win64.zip .\wix314-binaries.zip .\build\setup --sha256 $line.Split(' ')[0]
```

工具包校验值固定为 `6ac824e1642d6f7277d0ed7ea09411a508f6116ba6fae0aa5f2c7daa2ff43d31`。安装器使用 WiX 的 `WixUI_Minimal` 与内置简体中文资源。默认压缩为 MSZIP，加入 `--compression high` 可尝试更耗时的 LZX 压缩。

构建脚本输出 `SIPL-Setup-Win64.msi`、`MSI-SHA256.txt` 和 `verification/report.json`。发布时仅需 MSI 及其校验值。不要将构建目录作为发布包。若更改正式版本，请同步更新应用使用说明首行的三段版本号和程序版本，避免 Windows Installer 将不同版本识别为同一产品。

## 验证范围

脚本在写入前检查 ZIP 的路径、文件类型和清单，逐文件核对 SHA-256，在新目录生成安装器。随后以只读模式检查 Windows Installer 数据库中的目标目录、快捷方式、组件归属、HKCU 标记、卸载动作、中文界面和单一嵌入柜。校验器用系统 `expand.exe` 在独立目录展开内嵌 CAB，按文件 ID 逐一复查摘要。整个过程不会运行 MSI、启动 SIPL、请求模型或写入用户的安装配置。此检查覆盖安装包内容，正式发布前还可用独立测试机检查交互安装、启动与卸载。

可使用以下命令重新核对可信的本地构建结果。最后的参数需要一个尚未使用的目录。

```powershell
python -B -X utf8 .\installer\verify_msi.py .\release\SIPL-Win64.zip .\build\setup\SIPL-Setup-Win64.msi .\build\check-again
```
