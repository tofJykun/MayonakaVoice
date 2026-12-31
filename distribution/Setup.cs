using System;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("MayonakaVoice Setup")]
[assembly: AssemblyProduct("MayonakaVoice")]
[assembly: AssemblyDescription("Windows x64 portable installer")]
[assembly: AssemblyVersion("1.0.0.0")]

namespace MayonakaSetup
{
    internal class Program
    {
        [STAThread]
        internal static int Main(string[] args)
        {
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            if (args.Length>0)
            {
                // No network or prompts in the two unattended modes.
                try
                {
                    var installer = new Installer { Offline=true };
                    if (args.Length==1 && args[0]=="--verify")
                        installer.Install(installer.Source,true);
                    else if (args.Length==2 && args[0]=="--offline-install")
                        installer.Install(args[1],false);
                    else return 2;
                    return 0;
                }
                catch (Exception ex) { Console.Error.WriteLine(ex.Message); return 1; }
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupForm());
            return 0;
        }
    }

    internal sealed class SetupForm : Form
    {
        private readonly Package data = Package.Embedded();
        private readonly string source = AppDomain.CurrentDomain.BaseDirectory;
        private bool cn=CultureInfo.CurrentUICulture.TwoLetterISOLanguageName=="zh", busy;
        private Button lang, choose, action, cancel;
        private Label intro, pathLabel, note, state, status;
        private ProgressBar bar;
        private TextBox folder;
        private CheckBox offline;
        private CancellationTokenSource token;
        private string installed;
        private int nearby;
        private static Color ink=Color.FromArgb(27,54,77);
        private static Color muted=Color.FromArgb(66,91,112);
        private static Color blue=Color.FromArgb(13,93,151);
        private string T(string zh,string en) { return cn?zh:en; }
        private Label TextAt(int x,int y,int w,int h,float points,bool bold=false)
        {
            var label=new Label { Left=x,Top=y,Width=w,Height=h,
                ForeColor=bold?ink:muted, BackColor=Color.White,
                Font=new Font(SystemFonts.MessageBoxFont.FontFamily,points,bold?FontStyle.Bold:FontStyle.Regular),
                TextAlign=ContentAlignment.MiddleLeft, UseMnemonic=false,AutoEllipsis=true };
            Controls.Add(label);
            return label;
        }
        private Button NewButton(int x,int y,int w,int h,EventHandler click,bool primary=false)
        {
            var b=new Button { Left=x,Top=y,Width=w,Height=h,Cursor=Cursors.Hand,FlatStyle=FlatStyle.Flat,
                ForeColor=primary?Color.White:ink,BackColor=primary?blue:Color.White,
                Font=new Font(SystemFonts.MessageBoxFont.FontFamily,10f,FontStyle.Regular) };
            b.FlatAppearance.BorderColor=primary?blue:Color.FromArgb(185,205,223);
            b.Click+=click; Controls.Add(b); return b;
        }

        internal SetupForm()
        {
            SuspendLayout();
            Text="MayonakaVoice · "+data.Tag;
            Font=SystemFonts.MessageBoxFont;
            AutoScaleDimensions=new SizeF(96,96);
            AutoScaleMode=AutoScaleMode.Dpi;
            ClientSize=new Size(672,492); BackColor=Color.White;
            FormBorderStyle=FormBorderStyle.FixedSingle;
            StartPosition=FormStartPosition.CenterScreen; MaximizeBox=false;
            Icon=Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location);
            TextAt(28,18,482,43,20,true).Text="MayonakaVoice";
            TextAt(30,63,500,23,10).Text="Windows x64    /    "+data.Tag+"    /    tofJykun/MayonakaVoice";
            lang=NewButton(540,26,100,34,(s,e)=>{cn=!cn; RefreshText();});
            intro=TextAt(30,92,612,67,10.5f);
            pathLabel=TextAt(30,166,610,24,10.5f,true);
            folder=new TextBox { Left=32,Top=198,Width=490,Font=new Font(SystemFonts.MessageBoxFont.FontFamily,11),
                Text=Environment.GetFolderPath(Environment.SpecialFolder.UserProfile) };
            Controls.Add(folder);
            choose=NewButton(534,193,106,34,Browse);
            note=TextAt(30,231,612,27,9.6f);
            offline=new CheckBox { Left=32,Top=270,Width=605,Height=29,ForeColor=ink,
                Font=new Font(SystemFonts.MessageBoxFont.FontFamily,10) };
            Controls.Add(offline);
            state=TextAt(30,301,610,25,9.5f);
            bar=new ProgressBar { Left=32,Top=339,Width=608,Height=12,Maximum=100,Style=ProgressBarStyle.Continuous };
            Controls.Add(bar);
            status=TextAt(30,356,612,36,9.8f);
            cancel=NewButton(326,414,122,45,CancelClick);
            action=NewButton(462,414,178,45,StartClick,true);
            FormClosing+=OnClose;
            nearby=data.Parts.Count(p=>File.Exists(Path.Combine(source,p.Name)));
            offline.Checked=nearby==data.Parts.Count;
            RefreshText();
            ResumeLayout(false);
            PerformLayout();
        }
        private void RefreshText()
        {
            lang.Text=T("English","简体中文");
            intro.Text=T(
                "点击安装后，从 GitHub 下载并校验缺少的分卷。安装过程中约需 4.5 GiB 可用空间，完成后程序约占 2.63 GiB。无需管理员权限。",
                "Setup downloads missing parts from GitHub and verifies the package. Allow about 4.5 GiB of free space during installation. The app uses 2.63 GiB. No administrator rights needed.");
            pathLabel.Text=T("选择存放 MayonakaVoice 文件夹的位置","Choose a parent folder for MayonakaVoice");
            folder.AccessibleName=pathLabel.Text;
            choose.Text=T("浏览…","Browse…");
            note.Text=T("将新建 MayonakaVoice 子文件夹。已有同名文件夹时不会覆盖。","Setup creates a MayonakaVoice subfolder and never overwrites an existing one.");
            offline.Text=T("仅使用安装器旁的本地分卷，禁止联网","Offline only · use files beside Setup without connecting to the internet");
            state.Text=T("已找到的本地分卷  ","Local parts found   ")+nearby+" / "+data.Parts.Count+
                T("    ·    总下载量约 1.67 GiB","    ·    Full download 1.67 GiB");
            action.Text=installed!=null?T("打开文件夹","Open folder"):T("开始安装","Install");
            cancel.Text=busy?T("取消安装","Cancel"):T("关闭","Close");
            if (installed!=null) status.Text=T("安装完成。打开文件夹并双击 MayonakaVoice.exe。","Installed. Open the folder and double-click MayonakaVoice.exe.");
            else if (!busy) status.Text=T("准备就绪。点击安装后才会开始处理。","Ready. Click Install to begin.");
        }

        private void Browse(object sender,EventArgs args)
        {
            using (var dialog=new FolderBrowserDialog { Description=pathLabel.Text, SelectedPath=folder.Text,
                ShowNewFolderButton=true })
                if (dialog.ShowDialog(this)==DialogResult.OK) folder.Text=dialog.SelectedPath;
        }
        private void SetBusy(bool running)
        {
            busy=running;
            choose.Enabled=offline.Enabled=folder.Enabled=!running && installed==null;
            action.Enabled=lang.Enabled=!running;
            cancel.Enabled=true;
            RefreshText();
        }
        private void CancelClick(object sender,EventArgs e)
        {
            if (!busy) { Close(); return; }
            cancel.Enabled=false;
            status.Text=T("正在停止，已校验的下载会保留。","Stopping. Verified downloads will be kept.");
            token.Cancel();
        }
        private void OnClose(object sender,FormClosingEventArgs e)
        {
            if (busy) { e.Cancel=true; CancelClick(sender,e); }
        }
        private async void StartClick(object sender,EventArgs args)
        {
            if (installed!=null)
            {
                try { Process.Start(new ProcessStartInfo(installed) { UseShellExecute=true }); }
                catch (Exception ex) { MessageBox.Show(this,ex.Message,Text); }
                return;
            }
            string dest=folder.Text.Trim();
            if (dest.Length<3 || !(dest.StartsWith(@"\\",StringComparison.Ordinal) ||
                (char.IsLetter(dest[0]) && dest[1]==':' && (dest[2]=='\\' || dest[2]=='/'))))
            {
                MessageBox.Show(this,T("请先选择一个完整路径。","Select an absolute destination path."),Text);
                return;
            }
            token=new CancellationTokenSource();
            var clock=Stopwatch.StartNew();
            var job=new Installer { Chinese=cn, Offline=offline.Checked, Stop=token.Token, Data=data };
            var progress=new Progress<Tuple<int,string>>(p=>{
                if (!busy || job.Stop.IsCancellationRequested) return;
                bar.Value=Math.Max(bar.Value,p.Item1);
                status.Text=bar.Value+"%    "+p.Item2;
            });
            job.Report=(n,s)=>{
                if (clock.ElapsedMilliseconds<100 && n!=100) return;
                clock.Restart();
                ((IProgress<Tuple<int,string>>)progress).Report(Tuple.Create(n,s));
            };
            bar.Value=0;
            SetBusy(true);
            status.Text=T("正在准备…","Preparing…");
            string error=null;
            try
            {
                installed=await Task.Run(()=>job.Install(dest,false));
                bar.Value=100;
            }
            catch (Exception ex)
            {
                error=token.IsCancellationRequested?T("已取消。","Canceled."):ex.Message;
            }
            finally { token.Dispose(); SetBusy(false); }
            if (error!=null)
            {
                status.Text=T("可选择同一位置重试，将复用已校验的下载。","Retry in the same folder to reuse verified downloads.");
                MessageBox.Show(this,error,Text,MessageBoxButtons.OK,MessageBoxIcon.Information);
            }
        }
    }
}
