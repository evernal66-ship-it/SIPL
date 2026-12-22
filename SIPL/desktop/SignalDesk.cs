using System;
using System.IO;
using System.Drawing;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using System.Threading.Tasks;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Collections.Generic;
using System.Reflection;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: AssemblyTitle("SIPL")]
[assembly: AssemblyProduct("SIPL")]
[assembly: AssemblyDescription("信号处理与 AI 教学 · 信号与系统")]
[assembly: AssemblyVersion("2.0.1.0")]
[assembly: AssemblyFileVersion("2.0.1.0")]

namespace SIPLDesktop {
    internal sealed class App : IDisposable {
        internal static readonly string Root = Path.GetDirectoryName(Application.ExecutablePath);
        internal static readonly Color Ink = Color.FromArgb(25,29,38);
        internal static readonly Color Green = Color.FromArgb(20,95,218);
        internal static readonly Color Paper = Color.FromArgb(247,248,251);
        internal static readonly Color Muted = Color.FromArgb(86,98,116);
        internal static readonly Icon Logo = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        internal static Font FontOf(float pt, bool bold) {
            return new Font("Microsoft YaHei UI",pt,bold ? FontStyle.Bold : FontStyle.Regular,GraphicsUnit.Point);
        }
        [STAThread]
        private static void Main() {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
            Application.ThreadException += delegate { Alert("窗口遇到异常。请先保存可用的结果，再重新打开 SIPL。"); };
            string name = "Local\\SIPL.Public.Desktop." + System.Security.Principal.WindowsIdentity.GetCurrent().User.Value;
            try {
                bool created;
                using (var wake = new System.Threading.EventWaitHandle(false,System.Threading.EventResetMode.AutoReset,name,out created)) {
                    if (!created) { wake.Set(); return; }
                    using (var app = new App()) {
                        var reg = System.Threading.ThreadPool.RegisterWaitForSingleObject(wake,
                            delegate { app.OnUI(delegate { app.BringBack(); }); },null,-1,false);
                        try { Application.Run(app.home); }
                        finally { reg.Unregister(null); }
                    }
                }
            } catch (Exception) { Alert("无法打开桌面程序。请把完整程序放在可写文件夹中，并检查本机 .NET Framework 4.8 和 Microsoft Edge WebView2 运行时。"); }
        }
        internal static void Alert(string msg) {
            MessageBox.Show(msg,"SIPL",MessageBoxButtons.OK,MessageBoxIcon.Information);
        }
        private readonly Form home;
        private readonly Dictionary<string,DeskPane> panes = new Dictionary<string,DeskPane>();
        private DeskPane current;
        internal string AcceptedRun { get; private set; }
        private Process worker;
        private bool closing, failed;
        private string guard;
        internal string Origin { get; private set; }
        internal Task<CoreWebView2Environment> EnvironmentTask { get; private set; }
        internal App() {
            home = new Form { Text="SIPL", Icon=Logo, StartPosition=FormStartPosition.Manual,
                              BackColor=Paper, Font=FontOf(10,false), KeyPreview=true };
            var area=Screen.FromPoint(Cursor.Position).WorkingArea;
            float scale;
            using (var g=home.CreateGraphics()) scale=g.DpiX/96f;
            int w=Math.Min((int)(1490*scale),(int)(area.Width*.93));
            int h=Math.Min((int)(1010*scale),(int)(area.Height*.95));
            home.MinimumSize=new Size(Math.Min((int)(780*scale),w),Math.Min((int)(540*scale),h));
            home.Bounds=new Rectangle(area.Left+(area.Width-w)/2,area.Top+(area.Height-h)/2,w,h);
            if (area.Width/scale<1280 || area.Height/scale<795) home.WindowState=FormWindowState.Maximized;
            current=panes["/"]=new DeskPane(this,"/");
            home.Controls.Add(current);
            home.Shown += delegate { Start(); };
            home.FormClosing += delegate { closing = true; };
        }
        private void BringBack() {
            var top = Form.ActiveForm ?? home;
            if (top.IsDisposed) return;
            if (top.WindowState == FormWindowState.Minimized) top.WindowState = FormWindowState.Normal;
            top.Show();
            top.BringToFront();
            top.Activate();
        }
        private void OnUI(Action next) {
            try { if (!closing && home.IsHandleCreated && !home.IsDisposed) home.BeginInvoke(next); }
            catch (InvalidOperationException) {}
        }
        internal void Failure(string message) {
            if (closing || failed) return;
            failed = true;
            MessageBox.Show(home,message,"SIPL · 未能启动",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            home.Close();
        }
        private void Start() {
            try {
                string data = Path.Combine((Environment.GetEnvironmentVariable("LOCALAPPDATA") ?? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData)),"SIPL-Public","profile","window");
                Directory.CreateDirectory(data);
                var opts = new CoreWebView2EnvironmentOptions();
                opts.Language = "zh-CN";
                EnvironmentTask = CoreWebView2Environment.CreateAsync(null,data,opts);
                var start = new ProcessStartInfo(Path.Combine(Root,"runtime","python.exe"),"-B -X utf8 -u desktop_host.py");
                start.WorkingDirectory = Root;
                start.UseShellExecute = false;
                start.CreateNoWindow = true;
                start.RedirectStandardInput = true;
                start.RedirectStandardOutput = true;
                start.RedirectStandardError = true;
                start.StandardOutputEncoding = new UTF8Encoding(false);
                start.StandardErrorEncoding = new UTF8Encoding(false);
                worker = new Process();
                worker.StartInfo = start;
                worker.EnableRaisingEvents = true;
                worker.Exited += delegate { OnUI(delegate { Failure("本机计算进程已退出。请检查程序是否解压完整，或运行 Check.cmd 核对文件。"); }); };
                worker.OutputDataReceived += delegate(object sender,DataReceivedEventArgs evt) {
                    if (evt.Data != null) OnUI(delegate { Message(evt.Data); });
                };
                // 不保存模型、问题、标准输出或错误日志。
                worker.ErrorDataReceived += delegate {};
                if (!worker.Start()) throw new IOException();
                worker.BeginErrorReadLine();
                worker.BeginOutputReadLine();
                var timer = new Timer { Interval=60000 };
                timer.Tick += delegate {
                    timer.Stop(); timer.Dispose();
                    if (Origin==null) Failure("等待计算进程超过一分钟。请运行 Check.cmd 核对文件，再打开应用。");
                };
                timer.Start();
            } catch (Exception) {
                Failure("无法启动。请检查程序文件是否齐全，文件夹是否可写，以及是否装有 Microsoft Edge WebView2 运行时。");
            }
        }
        private void Message(string line) {
            if (closing || failed) return;
            string[] m = line.Split('\t');
            if (m[0] == "READY" && m.Length == 3 && Origin == null) {
                int port;
                if (!int.TryParse(m[1],out port) || port<1 || port>65535 || !Regex.IsMatch(m[2],"^[0-9a-f]{64}$")) return;
                guard = m[2];
                Origin = "http://127.0.0.1:" + port + "/";
                panes["/"].Display(Origin);
            } else if (m[0]=="FAILED") {
                Failure("计算服务无法启动。请检查文件夹写入权限，或运行 Check.cmd 进行本机自检。");
            }
        }
        internal bool Owns(string url) {
            return Origin != null && url != null && url.StartsWith(Origin,StringComparison.Ordinal);
        }
        internal void Authorize(object sender, CoreWebView2WebResourceRequestedEventArgs e) {
            if (Owns(e.Request.Uri)) e.Request.Headers.SetHeader("X-SignalDesk-App",guard);
        }
        internal void AcceptRun(string id) {
            if (!Regex.IsMatch(id, "^[0-9a-f]{32}$")) return;
            AcceptedRun=id;
            DeskPane classroom;
            if (panes.TryGetValue("/classroom",out classroom)) classroom.NotifyRecording();
        }
        private static string WindowTitle(string caption) {
            return caption=="主页" ? "SIPL" : "SIPL · "+caption;
        }
        internal void SetPaneTitle(DeskPane source, string caption) {
            if (source==current && (caption=="主页" || caption=="信号处理" || caption=="AI 教学" || caption=="教材与题库"))
                home.Text=WindowTitle(caption);
        }
        internal void Open(string url) {
            if (closing || !Owns(url)) return;
            string path=new Uri(url).AbsolutePath;
            if (path!="/" && path!="/guide" && path!="/classroom") return;
            // Each module keeps its own document in the same form. Returning does not
            // re-import a recording, reset a student's draft, or discard the current report.
            DeskPane panel;
            bool first = !panes.TryGetValue(path,out panel) || panel.IsDisposed;
            if (first) {
                panel = new DeskPane(this,path);
                panes[path]=panel;
                home.Controls.Add(panel);
            }
            if (current!=panel) {
                if (current!=null && !current.IsDisposed) current.HidePane();
                current=panel;
                panel.Visible=true;
                panel.BringToFront();
            }
            string fragment=new Uri(url).Fragment;
            home.Text = WindowTitle(path=="/guide" ? "源码讲解" :
                        path=="/classroom" ? (fragment.StartsWith("#library") ? "教材与题库" : "AI 教学") :
                        fragment=="#audio" ? "信号处理" : "主页");
            if (first) panel.Display(url);
            else panel.Reveal(url);
        }
        internal void Portal(string message) {
            string address;
            switch (message) {
                case "keys-doubao": address="https://console.volcengine.com/ark/region:ark+cn-beijing/apiKey"; break;
                case "models-doubao": address="https://console.volcengine.com/ark/region:ark+cn-beijing/endpoint"; break;
                case "keys-glm": address="https://bigmodel.cn/usercenter/proj-mgmt/apikeys"; break;
                case "keys-deepseek": address="https://platform.deepseek.com/api_keys"; break;
                case "keys-api": address="https://platform.openai.com/api-keys"; break;
                default: return;
            }
            try { Process.Start(new ProcessStartInfo(address) {UseShellExecute=true}); }
            catch (Exception) { Alert("请前往所选平台的官方控制台获取 API 密钥。"); }
        }
        internal void AccountChanged(bool keepKey=false) {
            foreach (var panel in panes.Values) panel.NotifyChanged();
        }
        internal void Usage() {
            try {
                Process.Start(new ProcessStartInfo("https://chatgpt.com/settings/usage") {UseShellExecute=true});
            } catch (Exception) { Alert("请在 ChatGPT 设置中打开“用量”查看。"); }
        }
        public void Dispose() {
            closing = true;
            if (worker==null) return;
            try {
                if (!worker.HasExited) {
                    try { worker.StandardInput.WriteLine("STOP"); worker.StandardInput.Close(); }
                    catch (IOException) {}
                    if (!worker.WaitForExit(5000) && !worker.HasExited) worker.Kill();
                }
            } catch (InvalidOperationException) {}
            finally { worker.Dispose(); }
        }
    }

    internal sealed class DeskPane : UserControl {
        private readonly App host;
        private readonly string page;
        private readonly WebView2 view;
        private readonly Panel cover;
        private readonly Label progress;
        private string desired;
        private bool loaded;
        internal DeskPane(App parent, string path) {
            host=parent;
            page=path;
            Dock=DockStyle.Fill;
            BackColor=App.Paper;
            float scale;
            using (var g=CreateGraphics()) scale=g.DpiX/96f;
            view=new WebView2 { Dock=DockStyle.Fill,DefaultBackgroundColor=App.Paper };
            cover=new Panel { Dock=DockStyle.Fill,BackColor=App.Paper };
            var center=new Panel { Size=new Size((int)(500*scale),(int)(172*scale)) };
            var pic=new PictureBox { Image=App.Logo.ToBitmap(),SizeMode=PictureBoxSizeMode.Zoom,Size=new Size((int)(45*scale),(int)(45*scale)) };
            pic.Location=new Point((center.Width-pic.Width)/2,4);
            var title=new Label { Text="SIPL", Font=App.FontOf(23,true),ForeColor=App.Ink,
                TextAlign=ContentAlignment.MiddleCenter,Bounds=new Rectangle(0,(int)(51*scale),center.Width,(int)(54*scale)) };
            progress=new Label { Text="正在启动本机语音分析与课堂…",Font=App.FontOf(10,false),ForeColor=App.Muted,
                TextAlign=ContentAlignment.MiddleCenter,Bounds=new Rectangle(0,(int)(108*scale),center.Width,(int)(32*scale)) };
            center.Controls.AddRange(new Control[]{pic,title,progress});
            cover.Controls.Add(center);
            cover.Resize += delegate { center.Location=new Point((cover.Width-center.Width)/2,(cover.Height-center.Height)/2); };
            Controls.Add(view); Controls.Add(cover); cover.BringToFront();
        }
        internal async void Display(string url) {
            desired=url;
            progress.Text="正在打开工作区…";
            try {
                var environment = await host.EnvironmentTask;
                if (IsDisposed || Disposing) return;
                var options = environment.CreateCoreWebView2ControllerOptions();
                options.IsInPrivateModeEnabled=true;
                await view.EnsureCoreWebView2Async(environment,options);
                if (IsDisposed || Disposing) return;
                var core=view.CoreWebView2;
                core.Settings.AreDevToolsEnabled=false;
                core.Settings.AreDefaultContextMenusEnabled=false;
                core.Settings.IsStatusBarEnabled=false;
                core.Settings.IsPasswordAutosaveEnabled=false;
                core.Settings.IsGeneralAutofillEnabled=false;
                core.Settings.IsWebMessageEnabled=true;
                core.Settings.AreHostObjectsAllowed=false;
                core.Settings.IsSwipeNavigationEnabled=false;
                core.AddWebResourceRequestedFilter(host.Origin+"*", CoreWebView2WebResourceContext.All,
                    CoreWebView2WebResourceRequestSourceKinds.All);
                core.WebResourceRequested+=host.Authorize;
                core.NavigationStarting+=Navigate;
                core.NewWindowRequested+=delegate(object sender,CoreWebView2NewWindowRequestedEventArgs a) {
                    a.Handled=true;
                    string target=a.Uri;
                    if (host.Owns(target)) BeginInvoke(new Action(delegate { host.Open(target); }));
                };
                core.WebMessageReceived+=delegate(object sender,CoreWebView2WebMessageReceivedEventArgs a) {
                    if (!host.Owns(a.Source) || new Uri(a.Source).AbsolutePath!=page || page=="/guide") return;
                    string message;
                    try { message=a.TryGetWebMessageAsString(); } catch (ArgumentException) { return; }
                    if (message==null) return;
                    if (page=="/" && message.StartsWith("accepted-run:",StringComparison.Ordinal)) host.AcceptRun(message.Substring(13));
                    if (message.StartsWith("title:",StringComparison.Ordinal)) host.SetPaneTitle(this,message.Substring(6));
                    if ((message.StartsWith("keys-") || message=="models-doubao") && Visible)
                        BeginInvoke(new Action(delegate { host.Portal(message); }));
                    if (message=="account-changed") host.AccountChanged();
                    if (message=="effort-changed") host.AccountChanged(true);
                    if (message=="chatgpt-usage" && Visible) BeginInvoke(new Action(delegate { host.Usage(); }));
                };
                core.PermissionRequested+=delegate(object sender,CoreWebView2PermissionRequestedEventArgs e) {
                    // 麦克风仅限当前工作台。交给 WebView2 显示用户许可提示，应用不自动授权。
                    if (page=="/" && Visible && host.Owns(e.Uri) && e.PermissionKind==CoreWebView2PermissionKind.Microphone && e.IsUserInitiated) {
                        e.SavesInProfile=false;
                        e.State=CoreWebView2PermissionState.Default;
                    } else e.State=CoreWebView2PermissionState.Deny;
                };
                core.DownloadStarting+=Download;
                core.NavigationCompleted+=delegate(object sender,CoreWebView2NavigationCompletedEventArgs e) {
                    if (IsDisposed || Disposing) return;
                    if (e.IsSuccess && e.HttpStatusCode<400) {
                        bool first=!loaded;
                        loaded=true;
                        cover.Visible=false;
                        if (page=="/classroom") NotifyRecording();
                        if (first && desired!=null && core.Source!=desired) Reveal(desired);
                        if (Visible) view.Focus();
                    } else if (!loaded && e.WebErrorStatus!=CoreWebView2WebErrorStatus.OperationCanceled) {
                        progress.Text="页面未加载。请关闭后重新打开应用，或运行 Check.cmd。";
                    }
                };
                core.Navigate(desired);
            } catch (Exception) {
                if (IsDisposed || Disposing) return;
                if (page=="/") host.Failure("无法创建应用窗口。请检查 Microsoft Edge WebView2 运行时和文件夹写入权限。可使用 Start.cmd 打开浏览器版。");
                else { App.Alert("未能加载此页，已保留工作台。"); host.Open(host.Origin); Dispose(); }
            }
        }
        internal void HidePane() {
            Tell("desk-hidden");
            Visible=false;
        }
        internal void Reveal(string target) {
            desired=target;
            if (!loaded || view.CoreWebView2==null) return;
            Uri uri=new Uri(target);
            if (page=="/") {
                Tell(uri.Fragment=="#audio" ? "show-audio":"show-home");
            } else if (page=="/classroom") {
                NotifyRecording();
                Tell("route:"+uri.Fragment);
            } else if (view.CoreWebView2.Source!=target && uri.Fragment!="") view.CoreWebView2.Navigate(target);
            if (Visible) view.Focus();
        }
        private void Navigate(object sender,CoreWebView2NavigationStartingEventArgs e) {
            string target=e.Uri;
            if (!host.Owns(target)) {
                // 下载由程序生成的本地 Blob，WebView2 会触发 DownloadStarting。
                if (!target.StartsWith("blob:"+host.Origin,StringComparison.Ordinal)) e.Cancel=true;
                return;
            }
            string path=new Uri(target).AbsolutePath;
            if (path==page || path.StartsWith("/api/export/",StringComparison.Ordinal)) return;
            e.Cancel=true;
            BeginInvoke(new Action(delegate { host.Open(target); }));
        }
        private void Download(object sender,CoreWebView2DownloadStartingEventArgs e) {
            string filename=Path.GetFileName(e.ResultFilePath);
            string ext=Path.GetExtension(filename).ToLowerInvariant();
            if (ext!=".zip" && ext!=".wav" && ext!=".json" && ext!=".jsonl" && ext!=".png" && ext!=".html" && ext!=".csv" && ext!=".txt" && ext!=".srt") { e.Cancel=true; return; }
            var defer=e.GetDeferral();
            e.Handled=true;
            BeginInvoke(new Action(delegate {
                try {
                    using (var dialog=new SaveFileDialog()) {
                        dialog.Title="保存分析结果";
                        dialog.FileName=filename;
                        dialog.DefaultExt=ext.TrimStart('.');
                        dialog.Filter=ext.Substring(1).ToUpperInvariant()+" 文件 (*"+ext+")|*"+ext;
                        dialog.AddExtension=true;
                        dialog.RestoreDirectory=true;
                        dialog.OverwritePrompt=true;
                        if (dialog.ShowDialog(FindForm())!=DialogResult.OK) { e.Cancel=true; return; }
                        e.ResultFilePath=dialog.FileName;
                        var job=e.DownloadOperation;
                        job.StateChanged+=delegate {
                            if (IsDisposed || Disposing) return;
                            if (job.State==CoreWebView2DownloadState.Completed) Tell("saved");
                            else if (job.State==CoreWebView2DownloadState.Interrupted) Tell("save-failed");
                        };
                    }
                } catch (Exception) { e.Cancel=true; Tell("save-failed"); }
                finally { defer.Complete(); }
            }));
        }
        private void Tell(string msg) {
            if (loaded && !IsDisposed && !Disposing && view.CoreWebView2!=null) view.CoreWebView2.PostWebMessageAsString(msg);
        }
        internal void NotifyChanged() { Tell("settings-updated"); }
        internal void NotifyRecording() { Tell("accepted-run:"+(host.AcceptedRun??"")); }
    }
}
