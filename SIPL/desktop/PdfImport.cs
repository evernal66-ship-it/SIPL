using System;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Windows.Data.Pdf;
using Windows.Foundation;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage;
using Windows.Storage.Streams;

// Standalone Windows 10/11 utility. Only two local paths enter this process.
internal static class PdfImport
{
    const int Target = 1920;
    const uint PageLimit = 1500;
    static readonly Encoding Utf8 = new UTF8Encoding(false);
    static readonly Regex HanGap = new Regex(
        @"(?<=[\u3400-\u9fff\uf900-\ufaff])[\t \u3000]+(?=[\u3400-\u9fff\uf900-\ufaff])");
    static readonly Regex PunctGap = new Regex(
        @"[\t \u3000]+(?=[，。！？、：；）】》」』％])|(?<=[（【《「『，。！？、：；])[\t \u3000]+");
    static readonly Regex HanPhrase = new Regex(
        @"[\u3400-\u9fff\uf900-\ufaff]{2,}");
    static string problem = "导入失败，请检查文件和系统组件。";

    [MTAThread]
    static int Main(string[] args)
    {
        Console.OutputEncoding = Utf8;
        try
        {
            if (args.Length != 2 || !IsLocalPath(args[0]) || !IsLocalPath(args[1]))
                return Error("请提供本机 PDF 文件与空输出目录的绝对路径。");
            string input = Path.GetFullPath(args[0]);
            string folder = Path.GetFullPath(args[1]);
            if (!".pdf".Equals(Path.GetExtension(input),StringComparison.OrdinalIgnoreCase)
                || !File.Exists(input))
                return Error("找不到指定的 PDF 文件。");
            if (!Directory.Exists(folder))
                return Error("请先创建空输出目录。");
            problem = "无法检查输出目录，请确认目录可访问。";
            foreach (string ignored in Directory.EnumerateFileSystemEntries(folder))
                return Error("输出目录必须为空，已有文件不会被覆盖。");
            problem = "无法读取 PDF，请检查本机文件权限。";
            using (var guard = new FileStream(input,FileMode.Open,FileAccess.Read,FileShare.Read))
            {
                if (ContainsProtectionMarker(guard))
                    return Error("PDF 含权限保护标记，无法导入。");
                problem = "Windows PDF 或文字识别组件不可用。";
                return Run(input,folder);
            }
        }
        catch (Exception ex)
        {
            // Exception text often contains a path. Do not print it.
            int code = ex.HResult;
            if (code == unchecked((int)0x8007052B) || code == unchecked((int)0x8007052E)
                || code == unchecked((int)0x80070056))
                return Error("PDF 受密码保护，无法导入。");
            if (code == unchecked((int)0x80070070) || code == unchecked((int)0x80070027))
                return Error("磁盘空间不足。");
            return Error(problem);
        }
    }

    static bool IsLocalPath(string path)
    {
        if (String.IsNullOrWhiteSpace(path) || path.Length < 3 ||
            !Char.IsLetter(path[0]) || path[1] != ':' ||
            (path[2] != '\\' && path[2] != '/') || path.IndexOf(':',2) >= 0) return false;
        var kind = new DriveInfo(path.Substring(0,1)).DriveType;
        return kind == DriveType.Fixed || kind == DriveType.Removable ||
               kind == DriveType.CDRom || kind == DriveType.Ram;
    }

    static int Error(string message)
    {
        Console.WriteLine("ERROR " + message);
        return 1;
    }

    // WinRT's IsPasswordProtected can be false on owner-protected PDFs that open
    // without a user password. Reject PDF encryption markers conservatively before
    // rendering. This is not a full PDF permissions parser.
    static bool ContainsProtectionMarker(Stream input)
    {
        byte[] buf = new byte[65536];
        const string token = "/Encrypt";
        int matched=0, count;
        while ((count=input.Read(buf,0,buf.Length))>0)
        {
            for (int i=0; i<count; ++i)
            {
                char value=(char)buf[i];
                if (matched==token.Length)
                {
                    if (value<=32 || "()<>[]{}/%".IndexOf(value)>=0) return true;
                    matched=0;
                }
                if (value==token[matched]) ++matched;
                else matched=(value=='/' ? 1 : 0);
            }
        }
        return matched==token.Length;
    }

    // Windows metadata is split across OS winmd files. Avoid a build dependency
    // on the optional Windows SDK's combined Windows.winmd.
    static T Complete<T>(IAsyncOperation<T> action)
    {
        var signal = new TaskCompletionSource<bool>();
        action.Completed = (source,state) => signal.TrySetResult(true);
        signal.Task.Wait();
        return action.GetResults();
    }

    static void Complete(IAsyncAction action)
    {
        var signal = new TaskCompletionSource<bool>();
        action.Completed = (source,state) => signal.TrySetResult(true);
        signal.Task.Wait();
        action.GetResults();
    }

    static int Run(string input, string folder)
    {
        problem = "无法打开 PDF，请检查文件权限和完整性。";
        StorageFile source = Complete(StorageFile.GetFileFromPathAsync(input));
        using (var stream = Complete(source.OpenReadAsync()))
        {
            problem = "PDF 受保护、格式不受支持或文件损坏。";
            PdfDocument pdf = Complete(PdfDocument.LoadFromStreamAsync(stream));
            if (pdf.IsPasswordProtected) return Error("PDF 受密码保护，无法导入。");
            uint count = pdf.PageCount;
            if (count < 1 || count > PageLimit) return Error("只支持 1 至 1500 页的 PDF。");
            Console.WriteLine("TOTAL " + count.ToString(CultureInfo.InvariantCulture));
            problem = "Windows 文字识别组件不可用。";
            OcrEngine chinese = null, english = null;
            foreach (var language in OcrEngine.AvailableRecognizerLanguages)
            {
                string tag = language.LanguageTag;
                if (tag.StartsWith("zh",StringComparison.OrdinalIgnoreCase) &&
                    (chinese == null || tag.IndexOf("Hans",StringComparison.OrdinalIgnoreCase)>=0))
                    chinese = OcrEngine.TryCreateFromLanguage(language) ?? chinese;
                if (english == null && tag.StartsWith("en",StringComparison.OrdinalIgnoreCase))
                    english = OcrEngine.TryCreateFromLanguage(language);
            }
            for (uint i=0; i<count; ++i)
            {
                problem = "无法读取当前 PDF 页面。";
                using (PdfPage page = pdf.GetPage(i))
                {
                    string stem = Path.Combine(folder,(i+1).ToString("D4",CultureInfo.InvariantCulture));
                    ConvertPage(page,stem,chinese,english);
                }
                Console.WriteLine("PAGE " + (i+1).ToString(CultureInfo.InvariantCulture));
            }
        }
        Console.WriteLine("DONE");
        return 0;
    }

    static void ConvertPage(PdfPage page, string stem, OcrEngine chinese, OcrEngine english)
    {
        double width = page.Size.Width, height = page.Size.Height;
        if (!(width > 0 && height > 0) || Double.IsInfinity(width) || Double.IsInfinity(height))
            throw new InvalidDataException();
        double factor = Target/Math.Max(width,height);
        var options = new PdfPageRenderOptions();
        options.DestinationWidth = (uint)Math.Max(1, Math.Round(width*factor));
        options.DestinationHeight = (uint)Math.Max(1, Math.Round(height*factor));
        options.BitmapEncoderId = BitmapEncoder.JpegEncoderId;
        string result = String.Empty;
        using (var jpg = new InMemoryRandomAccessStream())
        {
            problem = "无法渲染当前 PDF 页面。";
            Complete(page.RenderToStreamAsync(jpg, options));
            if (jpg.Size<4) throw new InvalidDataException();
            if (chinese != null || english != null)
            {
                problem = "本页文字识别失败，请检查 Windows 语言组件。";
                jpg.Seek(0);
                var decoder = Complete(BitmapDecoder.CreateAsync(jpg));
                using (var bitmap = Complete(decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8,BitmapAlphaMode.Ignore)))
                    result = Recognize(bitmap,chinese,english);
            }
            problem = "不能写入本页文件，请检查磁盘空间、目录和路径长度。";
            jpg.Seek(0);
            using (var reader = new DataReader(jpg.GetInputStreamAt(0)))
            {
                uint size = checked((uint)jpg.Size);
                if (Complete<uint>(reader.LoadAsync(size)) != size) throw new InvalidDataException();
                byte[] bytes = new byte[size];
                reader.ReadBytes(bytes);
                using (var file = new FileStream(stem+".jpg", FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    file.Write(bytes,0,bytes.Length);
            }
        }
        using (var file = new FileStream(stem+".txt",FileMode.CreateNew, FileAccess.Write, FileShare.None))
        using (var writer = new StreamWriter(file,Utf8))
            writer.Write(result);
    }

    static string Recognize(SoftwareBitmap bitmap, OcrEngine chinese, OcrEngine english)
    {
        OcrResult primary = Complete((chinese ?? english).RecognizeAsync(bitmap));
        if (chinese!=null && english!=null)
        {
            int han=0, latin=0;
            foreach (char c in primary.Text)
            {
                if (c>='\u3400' && c<='\u9fff') ++han;
                else if ((c>='A' && c<='Z') || (c>='a' && c<='z')) ++latin;
            }
            // Retain Chinese on bilingual pages, where English-only recognition drops text.
            bool hasPhrase = HanPhrase.IsMatch(HanGap.Replace(primary.Text,String.Empty));
            if (han==0 || (!hasPhrase && latin>6*han))
            {
                var other = Complete(english.RecognizeAsync(bitmap));
                if (!String.IsNullOrWhiteSpace(other.Text)) primary=other;
            }
        }
        var output = new StringBuilder();
        foreach (var line in primary.Lines)
        {
            string clean = HanGap.Replace(line.Text.Trim(),String.Empty);
            clean = PunctGap.Replace(clean,String.Empty);
            if (clean.Length>0) output.AppendLine(clean);
        }
        return output.ToString();
    }
}
