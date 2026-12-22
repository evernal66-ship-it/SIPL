using System;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Drawing;
using System.Security.Cryptography;
using System.Diagnostics;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Text;

[assembly: AssemblyTitle("SIPL 公用版")]
[assembly: AssemblyDescription("SIPL 语音分析智能体 · Windows 便携应用")]
[assembly: AssemblyProduct("Signal Intelligence & Processing Learning Agent")]
[assembly: AssemblyVersion("2.0.0.0")]

namespace SignalDeskPortable {
    internal sealed class FirstOpen : Form {
        private static readonly string Folder=Path.Combine((Environment.GetEnvironmentVariable("LOCALAPPDATA") ?? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData)),"SIPL-Public","app");
        private readonly Label note;
        private readonly ProgressBar progress;
        private readonly string target;

        private static string Digest(Stream stream) {
            using (var sha=SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-","").ToLowerInvariant();
        }
        private static bool Same(string dir,string file,string expected) {
            string path=Path.Combine(dir,file);
            if (!File.Exists(path)) return false;
            using (var input=File.OpenRead(path)) return Digest(input)==expected;
        }
        private static bool Ready(string dir) {
            if (!Directory.Exists(dir) || (File.GetAttributes(dir)&FileAttributes.ReparsePoint)!=0) return false;
            return Same(dir,"checksums.json",Build.Manifest) && Same(dir,"SIPL.exe",Build.MainApp)
                && Same(dir,"desktop_host.py",Build.Host) && Same(dir,@"runtime\python.exe",Build.Python)
                && Same(dir,"Microsoft.Web.WebView2.Core.dll",Build.Core) && Same(dir,"Microsoft.Web.WebView2.WinForms.dll",Build.UI)
                && Same(dir,"WebView2Loader.dll",Build.Loader);
        }
        private static string Destination() {
            // 同级已有其他版本或用户文件时，另建一份。所有写入均使用 CreateNew。
            for (int i=0;i<25;++i) {
                string name=Build.Manifest.Substring(0,16)+(i==0?"":"-"+i);
                string root=Path.Combine(Folder,name);
                if ((!Directory.Exists(root) && !File.Exists(root)) || Ready(root)) return root;
            }
            throw new IOException();
        }
        private static void Run(string dir) {
            if (!Ready(dir)) throw new IOException();
            var info=new ProcessStartInfo(Path.Combine(dir,"SIPL.exe"));
            info.WorkingDirectory=dir;
            info.UseShellExecute=false;
            using (var p=Process.Start(info)) { if (p==null) throw new IOException(); }
        }
        private static void Problem() {
            MessageBox.Show("没有完成启动。请在系统盘预留至少 1.5 GB 空间，并检查本机用户目录权限。也可使用 ZIP 完整解压版。","SIPL 公用版",MessageBoxButtons.OK,MessageBoxIcon.Warning);
        }
        [STAThread]
        private static void Main() {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try {
                string id;
                using (var src=new MemoryStream(Encoding.UTF8.GetBytes(Folder.ToUpperInvariant()))) id=Digest(src).Substring(0,24);
                bool single;
                using (var gate=new System.Threading.Mutex(true,@"Local\SIPL.Prepare."+id,out single)) {
                    if (!single) return;
                    string dir=Destination();
                    if (Directory.Exists(dir)) Run(dir);
                    else Application.Run(new FirstOpen(dir));
                }
            } catch (Exception) { Problem(); }
        }
        private FirstOpen(string dir) {
            target=dir;
            SuspendLayout();
            AutoScaleDimensions=new SizeF(96F,96F);
            AutoScaleMode=AutoScaleMode.Dpi;
            Text="SIPL  ·  首次启动";
            Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            FormBorderStyle=FormBorderStyle.FixedDialog;
            ClientSize=new Size(500,202);
            ControlBox=false;
            StartPosition=FormStartPosition.CenterScreen;
            BackColor=Color.FromArgb(247,249,253);
            ForeColor=Color.FromArgb(22,40,73);
            Font=new Font("Microsoft YaHei UI",10);
            var heading=new Label { Text="正在准备 SIPL 公用版",Bounds=new Rectangle(26,21,448,42),Font=new Font("Microsoft YaHei UI",16,FontStyle.Bold)};
            note=new Label { Text="检查应用文件…",Bounds=new Rectangle(28,71,446,35) };
            progress=new ProgressBar { Minimum=0,Maximum=1000,Bounds=new Rectangle(30,108,440,9),Style=ProgressBarStyle.Continuous };
            var where=new Label { Text="只需准备一次。模型设置和学习记录保存在当前 Windows 账户下。",ForeColor=Color.FromArgb(75,93,120),Bounds=new Rectangle(28,137,443,53),Font=new Font("Microsoft YaHei UI",9.5f) };
            Controls.AddRange(new Control[]{heading,note,progress,where});
            ResumeLayout(true);
            Shown+=Begin;
        }
        private async void Begin(object sender,EventArgs e) {
            try {
                var report=new Progress<int>(delegate(int amount) {
                    if (IsDisposed || Disposing) return;
                    progress.Value=amount;
                    note.Text=amount==1000 ? "正在打开 SIPL…" :
                        "展开本机计算环境和课程资料　"+(amount/10).ToString()+"%";
                });
                await Task.Run(delegate { Extract(report); });
                Run(target);
            } catch (Exception) { Problem(); }
            finally { Close(); }
        }
        private void Extract(IProgress<int> report) {
            using (Stream raw=Assembly.GetExecutingAssembly().GetManifestResourceStream("SignalDesk.Payload")) {
                if (raw==null || Digest(raw)!=Build.Bundle) throw new InvalidDataException();
                raw.Position=0;
                using (var archive=new ZipArchive(raw,ZipArchiveMode.Read,false,Encoding.UTF8)) {
                    if (Directory.Exists(target) || File.Exists(target)) throw new IOException();
                    Directory.CreateDirectory(target);
                    string prefix=Path.GetFullPath(target)+Path.DirectorySeparatorChar;
                    int count=archive.Entries.Count,i=0;
                    long copied=0;
                    foreach (var item in archive.Entries) {
                        if (!item.FullName.StartsWith("SIPL/",StringComparison.Ordinal)) throw new InvalidDataException();
                        string relative=item.FullName.Substring("SIPL/".Length).Replace('/',Path.DirectorySeparatorChar);
                        string dest=Path.GetFullPath(Path.Combine(target,relative));
                        if (!dest.StartsWith(prefix,StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException();
                        Directory.CreateDirectory(Path.GetDirectoryName(dest));
                        using (var input=item.Open())
                        using (var output=new FileStream(dest,FileMode.CreateNew,FileAccess.Write,FileShare.None,65536)) {
                            input.CopyTo(output);
                            if (output.Length!=item.Length) throw new IOException();
                        }
                        copied+=item.Length;
                        ++i;
                        if (i%42==0) report.Report((int)(500L*i/count + 499L*copied/Build.Bytes));
                    }
                    if (copied!=Build.Bytes || i!=Build.Count) throw new InvalidDataException();
                }
            }
            report.Report(1000);
        }
    }
}
