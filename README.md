# SIPL · 信号与系统学习助手

**Signal Intelligence & Processing Learning Agent** 是一款中文 Windows 桌面应用。录制或导入一段声音，查看波形、频谱和语谱图，试听处理结果，再带着这些数据问 AI 教师，或打开源码看计算过程。

[下载 Windows x64 安装包](https://github.com/evernal66-ship-it/SIPL/releases/latest/download/SIPL-Setup-Win64.msi) · [免安装单文件版](https://github.com/evernal66-ship-it/SIPL/releases/latest/download/SIPL-Win64.exe) · [完整 ZIP](https://github.com/evernal66-ship-it/SIPL/releases/latest/download/SIPL-Win64.zip) · [查看发布记录和校验值](https://github.com/evernal66-ship-it/SIPL/releases) · [在官网试听示例](https://evernal66-ship-it.github.io/SIPL/)

![SIPL 信号处理工作台，合成示例的波形与分析结果](media/workbench.png)

## 第一次打开

1. 使用 Windows 10 或 11 x64，预留至少 2 GB 空间。电脑需有 [.NET Framework 4.8](https://dotnet.microsoft.com/download/dotnet-framework/net48) 和 [Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)。无需另装 Python。
2. 双击 `SIPL-Setup-Win64.msi` 安装，从桌面或开始菜单打开「SIPL 公用版」。免安装版可直接运行 `SIPL-Win64.exe`。如果下载的是 ZIP，请先完整解压到较短的目录，再运行 `SIPL\SIPL.exe`。GitHub 的绿色 Code 按钮只提供源码，不含本机模型和运行环境。
3. 首次打开选择「先跳过」或「去配置」。跳过后仍可分析和转写音频、检索资料、做题和查看内置题解。**大部分 AI 分步讲解、连续追问和录音智能解读需要配置模型。**
4. 点「信号处理」，用内置四秒示例认识频谱和语音段。也可以打开「AI 教学 → 练习室」，选择章节并试做一道题。

程序目前未数字签名。下载前核对仓库地址，下载后用 PowerShell 执行 `Get-FileHash .\SIPL-Win64.exe -Algorithm SHA256`，与同一版本的 `SHA256SUMS.txt` 比较。请保留系统安全防护。完整解压版可运行 `Check.cmd` 验算文件和离线功能。

## 可以做什么

| 工作区 | 用法 |
| --- | --- |
| 信号处理 | 导入或录制音频，观察时域波形、频谱、STFT 语谱图，比较滤波和降噪，标出候选语音段并尝试普通话转写。没有参考标注的新录音不报告正确率。 |
| 源码讲解 | 对照公式、实际程序和示例数据，理解分帧、选窗、滤波、事件合并与逐帧评测。 |
| AI 教学 | 用中文提问，在提问框切换已配置服务和支持的推理强度。结合本地关键词与 BGE 中文向量检索相关讲义。 |
| 练习室 | 查看提示、解法、订正和相似题。本机按错题和练习进度调整复习顺序。 |
| 资料库 | 搜索公开课程和中文导读，也可导入自己有权使用的 PDF。 |

![练习室的院校与年份筛选](media/practice.png)

题库按郑君里《信号与系统》第 1 至 5、7、8 章编排，共 **1,555 个作答单元**。其中 297 个是考研真题小问，来自 7 所内地高校的 20 份试卷，可筛选学校、年份、章节和题型。另有 304 个课后习题或独立小问、44 个课本例题与教学示例、910 个自编练习（91 组题型，每组 10 个变式）。

在「教材与题库 → 期末 B 卷」中可逐页查看福州大学 2021–2022 学年第一学期原卷和 21 道独立复算，卷面答案与复算结论有差异的地方会单列说明。该卷未重复计入练习室题量。

## 使用自己的模型

在「设置 → 账号与模型」配置自己的账号或密钥。软件不提供共享额度。可用模型、推理强度、工具支持与费用由平台和账号决定。接口或别名变更时，请核对服务商控制台显示的型号。

| 入口 | 配置方法 |
| --- | --- |
| ChatGPT | 在浏览器里授权，按账号返回的模型列表选择。 |
| OpenAI API | 填写开发者平台密钥和支持 Responses API 的模型 ID。 |
| DeepSeek | 填写开放平台密钥及有权限的模型 ID。 |
| 豆包 | 使用火山方舟北京区域密钥及 `doubao-` 模型 ID 或 `ep-` 接入点。 |
| GLM | 使用智谱开放平台通用 API 密钥及 `glm-` 模型 ID。 |

启用在线模型后，进入 AI 教学提问页或点击“换一批”会使用当前模型额度生成三道课内问题。仅发送内置主题和出题要求，不附带对话、个人资料或录音。可在设置里关闭，未配置模型或生成失败时使用本机推荐。

在线服务会接收完成对应请求所需的问题、提示和相关上下文。新录音自动解读默认关闭，开启后会发送测量摘要并可能消耗个人额度。AI 解答、转写和噪声识别均可能出错，重要结论请对照原始信号、计算和教材复核。

## 本机记录和隐私

桌面版将设置和学习记录保存在当前 Windows 用户的 `%LOCALAPPDATA%\SIPL-Public\profile`。模型授权由 Windows DPAPI 加密。分享软件请转发原始发行包，勿分享本机数据目录。

首次打开预先勾选改进计划，可取消勾选或按 Esc 拒绝。点击同意后，才会发送功能次数、章节练习计数和讲解评价，仅用于改进 SIPL。统计不含录音、问答正文、文件、密钥或设备标识。开启「设置 → 隐私与用量 → 保密模式」可关闭在线模型、自动解读和使用统计。[完整说明](SIPL/隐私说明.txt)

## 构建和许可

- [从源码构建](BUILD.md) · [生成安装包](installer/README.md) · [统计服务接口](worker/README.md) · [使用说明](SIPL/00-使用说明.txt)
- 原创程序代码采用 [MIT 许可证](LICENSE.txt)。自编练习采用 CC BY 4.0。MIT OpenCourseWare 课程和改编采用 CC BY-NC-SA 4.0，Rice 例题改编采用 CC BY 3.0。试卷、教材、模型、组件、字体及媒体按各自许可使用。
- **含公开课程的完整学习包限非商业分享**。请保留署名、来源、许可与改编说明。具体范围见[来源与使用范围](SIPL/来源与使用范围.txt)。
- 反馈问题时请提供版本、复现步骤和脱敏后的错误提示。请勿上传私人录音、原始聊天、登录凭据或本机配置。
