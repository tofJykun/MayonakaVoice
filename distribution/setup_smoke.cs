// Exercise the exact installer with small local volumes. Never contacts a server.
using System;
using System.IO;
using System.Linq;
using System.Threading;
using System.Collections.Generic;
using MayonakaSetup;

internal class SetupSmoke
{
    static void Check(bool ok,string why) { if (!ok) throw new Exception(why); }
    static void Fail(Action run,string needle)
    {
        try { run(); }
        catch(Exception ex) {
            Check(ex.Message.IndexOf(needle,StringComparison.OrdinalIgnoreCase)>=0,ex.ToString());
            return;
        }
        throw new Exception("Expected error: "+needle);
    }
    static int Main(string[] args)
    {
        try { return Run(args); }
        catch (Exception error) { Console.Error.WriteLine(error); return 1; }
    }
    static int Run(string[] args)
    {
        string root=args[0], parts=Path.Combine(root,"parts"), local=Path.Combine(root,"local");
        Directory.CreateDirectory(local);
        var pack=Package.Embedded();
        Check(pack.Parts.Count>=4,"need enough tiny test volumes");
        string one=pack.Parts[0].Name, two=pack.Parts[1].Name, three=pack.Parts[2].Name;
        string dest=Path.Combine(root,"dest");
        var off=new Installer{Source=local,Offline=true};
        off.Downloader=(v,file,progress)=>{throw new Exception("Offline tried to connect");};
        Fail(()=>off.Install(root,true),one);
        byte[] bad=File.ReadAllBytes(Path.Combine(parts,one));
        bad[0]^=0x7f;
        string nearby=Path.Combine(local,one);
        File.WriteAllBytes(nearby,bad);
        Fail(()=>off.Install(root,true),"checksum");
        Check(File.ReadAllBytes(nearby).SequenceEqual(bad),"offline file must stay unchanged");
        File.Copy(Path.Combine(parts,one),nearby,true);
        Fail(()=>off.Install(dest,false),two);
        Check(!Directory.EnumerateFileSystemEntries(dest).Any(),"incomplete offline install created files");
        var verify=new Installer{Source=parts,Offline=true};
        verify.Install(root,true);
        verify.Data.Hash=new string('0',64);
        Fail(()=>verify.Install(root,true),"full ZIP checksum");
        var requests=new List<string>();
        var stop=new CancellationTokenSource();
        var first=new Installer{Source=local,Stop=stop.Token};
        first.Downloader=(v,file,p)=>{
            requests.Add(v.Name);
            File.Copy(Path.Combine(parts,v.Name),file);
            if (v.Name==three) stop.Cancel();
        };
        try { first.Install(dest,false); throw new Exception("unexpected cancellation result"); }
        catch(OperationCanceledException) {}
        Check(requests.SequenceEqual(new[]{two,three}),"local volume was downloaded");
        var kept=Directory.GetFiles(dest,"*",SearchOption.AllDirectories);
        Check(kept.Length==1 && Path.GetFileName(kept[0])==two,"wrong cache after cancellation");
        Check(Directory.GetDirectories(dest).Length==1,"orphan work directory after cancellation");
        int attempts=0;
        requests.Clear();
        var second=new Installer{Source=local};
        second.Downloader=(v,file,p)=>{
            requests.Add(v.Name);
            if (v.Name==three && attempts++==0) { File.WriteAllText(file,"interrupted"); throw new IOException("connection reset"); }
            File.Copy(Path.Combine(parts,v.Name),file);
        };
        var final=second.Install(dest,false);
        Check(!requests.Contains(one) && !requests.Contains(two) && attempts==2,"retry/cached volume mismatch");
        Check(requests.Count==pack.Parts.Count-1 && requests.Distinct().Count()==pack.Parts.Count-2,"extra request");
        Check(File.Exists(nearby) && Directory.GetDirectories(dest).Length==1,"cache or input cleanup failure");
        Check(File.ReadAllBytes(Path.Combine(final,"MayonakaVoice.exe")).SequenceEqual(File.ReadAllBytes(Path.Combine(root,"test.bin"))),"bad extraction");
        File.WriteAllText(Path.Combine(final,"user.txt"),"preserve");
        Fail(()=>second.Install(dest,false),"already exists");
        Check(File.ReadAllText(Path.Combine(final,"user.txt"))=="preserve","overwrote user data");
        var invalid=new Installer{Source=parts,Offline=true};
        invalid.Data.Expanded++;
        string wrong=Path.Combine(root,"wrong-length");
        Fail(()=>invalid.Install(wrong,false),"incomplete distribution");
        Check(!Directory.EnumerateFileSystemEntries(wrong).Any(),"failed extraction left files");
        Console.WriteLine("Offline, partial download, cancellation, resume, integrity, cleanup and overwrite tests passed.");
        return 0;
    }
}
