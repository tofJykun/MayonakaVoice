// MayonakaVoice release bootstrapper. Compiled with Windows .NET Framework C# 5.
// The index and every expected digest are embedded. No remote executable or manifest is trusted.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

namespace MayonakaSetup
{
    internal sealed class Volume
    {
        internal string Name, Hash;
        internal long Size;
    }

    internal sealed class Package
    {
        internal string Tag, Hash;
        internal long Size, Expanded;
        internal int Longest, Entries;
        internal readonly List<Volume> Parts = new List<Volume>();
        internal const string Archive = "MayonakaVoice-Windows-x64.zip";
        internal const string Project = "https://github.com/tofJykun/MayonakaVoice";
        internal string BaseUrl { get { return Project + "/releases/download/" + Tag + "/"; } }
        internal static Package Embedded()
        {
            using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("package.txt"))
            using (var reader = new StreamReader(stream, Encoding.ASCII))
            {
                var fields = reader.ReadLine().Split(' ');
                var p = new Package {
                    Tag = fields[0], Size = long.Parse(fields[1], CultureInfo.InvariantCulture),
                    Hash = fields[2], Expanded = long.Parse(fields[3], CultureInfo.InvariantCulture),
                    Longest = int.Parse(fields[4]), Entries = int.Parse(fields[5])
                };
                string line;
                while ((line = reader.ReadLine()) != null)
                {
                    var items = line.Split(' ');
                    string name = Archive + "." + (p.Parts.Count + 1).ToString("D3", CultureInfo.InvariantCulture);
                    if (items[0] != name) throw new InvalidDataException("Invalid volume order.");
                    p.Parts.Add(new Volume { Name=name, Size=long.Parse(items[1]), Hash=items[2] });
                }
                if (p.Parts.Count == 0 || p.Parts.Sum(x => x.Size) != p.Size)
                    throw new InvalidDataException("Invalid volume list.");
                return p;
            }
        }
    }

    // Present the verified volumes to ZipArchive as one seekable file. Files remain locked
    // against writes from the first hash check until extraction ends. No second ZIP on disk.
    internal sealed class PartsStream : Stream
    {
        private readonly List<FileStream> files = new List<FileStream>();
        private readonly List<long> offsets = new List<long>();
        private long size, pos;
        private int index;
        internal FileStream Add(string path)
        {
            var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, 65536);
            files.Add(file);
            offsets.Add(size);
            size += file.Length;
            return file;
        }
        public override bool CanRead { get { return true; } }
        public override bool CanWrite { get { return false; } }
        public override bool CanSeek { get { return true; } }
        public override long Length { get { return size; } }
        public override long Position { get { return pos; } set { Seek(value, SeekOrigin.Begin); } }
        public override long Seek(long n, SeekOrigin origin)
        {
            long target;
            checked {
                switch (origin) {
                    case SeekOrigin.Begin: target=n; break;
                    case SeekOrigin.Current: target=pos+n; break;
                    case SeekOrigin.End: target=size+n; break;
                    default: throw new ArgumentOutOfRangeException("origin");
                }
            }
            if (target < 0) throw new IOException("Negative position.");
            return pos=target;
        }
        public override int Read(byte[] bytes, int offset, int count)
        {
            if (bytes == null) throw new ArgumentNullException("bytes");
            if (offset < 0 || count < 0 || count > bytes.Length-offset) throw new ArgumentOutOfRangeException();
            int read=0;
            while (read<count && pos<size)
            {
                while (index+1<files.Count && offsets[index+1] <= pos) index++;
                while (index>0 && offsets[index] > pos) index--;
                var file=files[index];
                long start=pos-offsets[index];
                if (file.Position!=start) file.Position=start;
                int n=file.Read(bytes, offset+read, (int)Math.Min(count-read, file.Length-start));
                if (n==0) throw new EndOfStreamException();
                read+=n;
                pos+=n;
            }
            return read;
        }
        public override void Flush() {}
        public override void SetLength(long n) { throw new NotSupportedException(); }
        public override void Write(byte[] bytes,int offset,int count) { throw new NotSupportedException(); }
        protected override void Dispose(bool disposing)
        {
            if (disposing) foreach (var file in files) file.Dispose();
            base.Dispose(disposing);
        }
    }

    internal sealed class Installer
    {
        internal Package Data = Package.Embedded();
        internal string Source = AppDomain.CurrentDomain.BaseDirectory;
        internal bool Chinese, Offline;
        internal Action<int,string> Report = (p,t) => {};
        internal CancellationToken Stop;
        internal Action<Volume,string,Action<long>> Downloader;
        private readonly byte[] buffer = new byte[512*1024];

        internal Installer() { Downloader=Download; }
        internal string T(string cn, string en) { return Chinese ? cn : en; }
        private static string Hex(byte[] hash) { return BitConverter.ToString(hash).Replace("-","").ToLowerInvariant(); }
        private static bool Trusted(Uri u)
        {
            return u.Scheme == Uri.UriSchemeHttps && u.IsDefaultPort && u.UserInfo.Length==0 &&
                (u.Host.Equals("github.com",StringComparison.OrdinalIgnoreCase) ||
                 u.Host.EndsWith(".githubusercontent.com",StringComparison.OrdinalIgnoreCase) ||
                 u.Host.Equals("github-production-release-asset-2e65be.s3.amazonaws.com", StringComparison.OrdinalIgnoreCase));
        }
        internal static HttpWebResponse OpenAsset(Uri uri, CancellationToken cancel)
        {
            for (int hops=0;hops<=6;hops++)
            {
                cancel.ThrowIfCancellationRequested();
                if (!Trusted(uri)) throw new InvalidDataException("Unexpected download host.");
                var request=(HttpWebRequest)WebRequest.Create(uri);
                request.UserAgent="MayonakaVoice-Setup/1.0";
                request.Timeout=30000;
                request.ReadWriteTimeout=45000;
                request.AllowAutoRedirect=false;
                request.AutomaticDecompression=DecompressionMethods.None;
                HttpWebResponse response;
                using (cancel.Register(request.Abort))
                    response=(HttpWebResponse)request.GetResponse();
                int code=(int)response.StatusCode;
                if (code==200) return response;
                using (response)
                {
                    string location=response.Headers["Location"];
                    if (code<300 || code>=400 || string.IsNullOrEmpty(location))
                        throw new IOException("HTTP "+code);
                    uri=new Uri(uri, location);
                }
            }
            throw new IOException("Too many redirects.");
        }
        private void Download(Volume v, string tmp, Action<long> progress)
        {
            using (var response=OpenAsset(new Uri(Data.BaseUrl+v.Name),Stop))
            using (Stop.Register(response.Close))
            using (var input=response.GetResponseStream())
            using (var output=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            using (var hash=SHA256.Create())
            {
                if (response.ContentLength>=0 && response.ContentLength!=v.Size)
                    throw new InvalidDataException(T("服务器返回的文件大小不符。","Unexpected download length."));
                long done=0;
                for (;;)
                {
                    Stop.ThrowIfCancellationRequested();
                    int n=input.Read(buffer,0,buffer.Length);
                    if (n==0) break;
                    done+=n;
                    if (done>v.Size) throw new InvalidDataException("Oversize response.");
                    hash.TransformBlock(buffer,0,n,buffer,0);
                    output.Write(buffer,0,n);
                    progress(done);
                }
                hash.TransformFinalBlock(buffer,0,0);
                if (done!=v.Size || Hex(hash.Hash)!=v.Hash)
                    throw new InvalidDataException(T("下载校验不通过。","Download checksum mismatch."));
            }
        }
        private void Fetch(Volume v, string file, int index, long done)
        {
            for (int attempt=1;;attempt++)
            {
                Stop.ThrowIfCancellationRequested();
                string tmp=file+"."+Guid.NewGuid().ToString("N")+".tmp";
                try
                {
                    Action<long> progress = bytes => Report((int)((done+bytes)*65/Data.Size),
                        T("下载分卷 ","Downloading part ")+(index+1)+" / "+Data.Parts.Count+
                        (attempt>1?T(" · 重试 "," · Retry ")+(attempt-1):"")+"    "+bytes*100/v.Size+"%");
                    progress(0);
                    Downloader(v,tmp,progress);
                    Stop.ThrowIfCancellationRequested();
                    File.Move(tmp,file);
                    return;
                }
                catch (Exception ex)
                {
                    Stop.ThrowIfCancellationRequested();
                    var web=ex as WebException;
                    var response=web==null?null:web.Response as HttpWebResponse;
                    int code=0;
                    if (response!=null) { code=(int)response.StatusCode; response.Close(); }
                    if (attempt>=3 || code==404 || code==403 || ex is UnauthorizedAccessException)
                        throw new IOException(v.Name+Environment.NewLine+T(
                            "下载失败。请确认该版本已公开发布并能连接 GitHub。可将此分卷放到安装器旁重试。",
                            "Download failed. Check the release is public and GitHub is reachable. You can save this part beside Setup and retry.")
                            +Environment.NewLine+ex.Message,ex);
                    Stop.WaitHandle.WaitOne(1000*attempt);
                }
                finally { if (File.Exists(tmp)) File.Delete(tmp); }
            }
        }

        private void CheckPart(FileStream stream, Volume part, HashAlgorithm archive, long done)
        {
            using (var hash=SHA256.Create())
            {
                if (stream.Length!=part.Size) throw BadPart(stream.Name);
                for (;;)
                {
                    Stop.ThrowIfCancellationRequested();
                    int n=stream.Read(buffer,0,buffer.Length);
                    if (n==0) break;
                    hash.TransformBlock(buffer,0,n,buffer,0);
                    archive.TransformBlock(buffer,0,n,buffer,0);
                    Report((int)((done+stream.Position)*65/Data.Size),
                        T("校验 ","Checking ")+part.Name);
                }
                hash.TransformFinalBlock(buffer,0,0);
                if (Hex(hash.Hash)!=part.Hash) throw BadPart(stream.Name);
            }
        }
        private IOException BadPart(string path)
        {
            return new IOException(T("此分卷不完整或校验不符。请只移走或重新下载这个文件，然后重试。",
                "This part is incomplete or has the wrong checksum. Move it aside or download it again, then retry.")
                + Environment.NewLine+path);
        }
        private void VerifyAndExtract(string cache, string stage, List<string> cached)
        {
            long done=0;
            using (var stream=new PartsStream())
            using (var whole=SHA256.Create())
            {
                for (int i=0;i<Data.Parts.Count;i++)
                {
                    Stop.ThrowIfCancellationRequested();
                    Volume p=Data.Parts[i];
                    string file=Path.Combine(Source,p.Name);
                    if (!File.Exists(file))
                    {
                        if (Offline) throw new FileNotFoundException(T("离线模式缺少分卷。","Missing offline volume.")+Environment.NewLine+file);
                        Directory.CreateDirectory(cache);
                        if ((File.GetAttributes(cache)&FileAttributes.ReparsePoint)!=0)
                            throw new IOException("The cache must be a regular directory.");
                        file=Path.Combine(cache,p.Name);
                        if (!File.Exists(file)) Fetch(p,file,i,done);
                        cached.Add(file);
                    }
                    CheckPart(stream.Add(file),p,whole,done);
                    done+=p.Size;
                }
                whole.TransformFinalBlock(buffer,0,0);
                if (stream.Length!=Data.Size || Hex(whole.Hash)!=Data.Hash)
                    throw new InvalidDataException(T("整包校验失败，已停止。","The full ZIP checksum does not match."));
                if (stage!=null) Extract(stream,stage);
            }
        }
        private void Extract(PartsStream combined, string stage)
        {
            long done=0;
            string prefix=Path.GetFullPath(Path.Combine(stage,"MayonakaVoice"))+Path.DirectorySeparatorChar;
            using (var zip=new ZipArchive(combined,ZipArchiveMode.Read,true))
            {
                if (zip.Entries.Count!=Data.Entries) throw new InvalidDataException("Wrong entry count.");
                foreach (var entry in zip.Entries)
                {
                    Stop.ThrowIfCancellationRequested();
                    string name=entry.FullName;
                    if (!name.StartsWith("MayonakaVoice/",StringComparison.Ordinal) || name.Contains("\\") ||
                        name.Contains(":") || name.Split('/').Any(s => s=="" || s=="." || s==".."))
                        throw new InvalidDataException("Invalid archive path.");
                    string file=Path.GetFullPath(Path.Combine(stage,name));
                    if (!file.StartsWith(prefix,StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("Invalid destination.");
                    Directory.CreateDirectory(Path.GetDirectoryName(file));
                    using (var input=entry.Open())
                    using (var output=new FileStream(file,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                    {
                        for (;;)
                        {
                            Stop.ThrowIfCancellationRequested();
                            int n=input.Read(buffer,0,buffer.Length);
                            if (n==0) break;
                            done+=n;
                            if (done>Data.Expanded || output.Position+n>entry.Length)
                                throw new InvalidDataException("Unexpected extracted length.");
                            output.Write(buffer,0,n);
                            Report(65+(int)(done*34/Data.Expanded),T("展开文件  ","Extracting  ")+entry.Name);
                        }
                        if (output.Length!=entry.Length) throw new InvalidDataException("Incomplete entry.");
                    }
                }
            }
            if (done!=Data.Expanded || !File.Exists(Path.Combine(prefix,"MayonakaVoice.exe")))
                throw new InvalidDataException("Incomplete distribution.");
        }

        internal string Install(string destination, bool checkOnly)
        {
            Stop.ThrowIfCancellationRequested();
            string root=Path.GetFullPath(destination);
            string parent=root.TrimEnd(Path.DirectorySeparatorChar);
            string target=Path.Combine(root,"MayonakaVoice");
            string cache=Path.Combine(root,".mv-"+Data.Tag+"-"+Data.Hash.Substring(0,10));
            string stage=Path.Combine(root,".mv-"+Guid.NewGuid().ToString("N").Substring(0,16));
            if (checkOnly && !Offline) throw new ArgumentException("Check-only requires offline mode.");
            if (!checkOnly)
            {
                if (File.Exists(target) || Directory.Exists(target))
                    throw new IOException(T("已有 MayonakaVoice 文件夹。为保护数据，请另选一个空位置。","MayonakaVoice already exists. Select a different parent folder to keep your data safe.")
                        + Environment.NewLine+target);
                if (stage.Length+Data.Longest+2>=260)
                    throw new IOException(T("安装路径过长，请选择更短的路径。","Choose a shorter installation path."));
                Directory.CreateDirectory(root);
                if (Directory.Exists(stage) || File.Exists(stage)) throw new IOException("Staging folder already exists.");
                long need=Data.Expanded+100L*1024*1024;
                foreach (var p in Data.Parts)
                {
                    if (File.Exists(Path.Combine(Source,p.Name))) continue;
                    if (Offline) throw new FileNotFoundException(T("离线模式缺少分卷。","Missing offline volume.")+Environment.NewLine+p.Name);
                    if (!File.Exists(Path.Combine(cache,p.Name))) need+=p.Size;
                }
                string volume=Path.GetPathRoot(root);
                if (volume.Length>=2 && volume[1]==':' && new DriveInfo(volume).AvailableFreeSpace<need)
                    throw new IOException(T("目标磁盘空间不足。安装期间请预留约 4.5 GiB。","Not enough space. Allow about 4.5 GiB for installation."));
            }
            var cached=new List<string>();
            bool ownStage=false;
            try
            {
                if (!checkOnly) { Directory.CreateDirectory(stage); ownStage=true; }
                VerifyAndExtract(cache,checkOnly?null:stage,cached);
                Stop.ThrowIfCancellationRequested();
                if (!checkOnly)
                {
                    Directory.Move(Path.Combine(stage,"MayonakaVoice"),target);
                    foreach (string file in cached)
                    {
                        try { File.Delete(file); } catch (IOException) {} catch (UnauthorizedAccessException) {}
                    }
                    if (cached.Count>0)
                        try { Directory.Delete(cache,false); } catch (IOException) {} catch (UnauthorizedAccessException) {}
                }
                Report(100,T("完成","Complete"));
                return target;
            }
            finally
            {
                if (ownStage && Path.GetDirectoryName(stage).TrimEnd(Path.DirectorySeparatorChar)==parent && Directory.Exists(stage) &&
                    (File.GetAttributes(stage)&FileAttributes.ReparsePoint)==0)
                    try { Directory.Delete(stage,true); } catch (IOException) {} catch (UnauthorizedAccessException) {}
            }
        }
    }
}
