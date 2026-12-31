MayonakaVoice {tag} · Windows x64
https://github.com/tofJykun/MayonakaVoice/releases/tag/{tag}

简体中文

1. 把安装器 ZIP 完整解压到可写目录，运行 MayonakaVoice-Setup.exe。
2. 点击“浏览”选择存放程序的上级目录，再点“开始安装”。安装器从本项目 GitHub Release 获取缺少的分卷，逐卷检查 SHA-256，核对整包后解压。首次在线安装约需 4.5 GiB 可用空间。中断后使用同一目录重试即可复用完成的下载。
3. 点击“打开文件夹”，双击 MayonakaVoice.exe，在“安装与登录”中登录自己的账号。请保留 AppRuntime 和 Runtime。安装器不会替换已有的 MayonakaVoice 目录，也不会自动启动程序。

离线安装
从同一版本下载全部 {parts} 个分卷，保持文件名 MayonakaVoice-Windows-x64.zip.001 到 .{last}，全部放在安装器 EXE 旁。勾选“仅使用安装器旁的本地分卷”，然后安装。安装器不会改动这些文件。下载页的 Source code 只含源码。需要使用 Codex 时仍需联网登录。

如果不运行安装器，可以用 7-Zip 打开 .001 并解压。手动还原后请核对下方完整 ZIP 的 SHA-256。图文教程可在同一发布页下载 MayonakaVoice-QuickStart.html。
安装器未使用商业代码签名。若来源不明或校验不通过，请停止安装，从上述仓库重新获取。请勿关闭 Windows 安全防护。

English

1. Extract the small setup ZIP to a writable folder. Open MayonakaVoice-Setup.exe.
2. Choose a parent folder, then click Install. Setup downloads only missing parts from this project's GitHub Release and verifies every part and the full ZIP before extracting. Allow about 4.5 GiB of free space during an online installation. Retry in the same folder to reuse verified downloads.
3. Click Open folder. Double-click MayonakaVoice.exe and sign in with your own account under Setup & sign-in. Keep AppRuntime and Runtime alongside the program. Setup neither overwrites an existing MayonakaVoice folder nor launches the app automatically.

Offline installation
Download all {parts} files named MayonakaVoice-Windows-x64.zip.001 through .{last} from the same release, keep the names intact and put them beside the extracted setup EXE. Select Offline only and click Install. Setup leaves these files intact. GitHub's Source code archives contain source files only. Using Codex still requires an internet connection and sign-in.

You can also open .001 in 7-Zip to extract the files. If you reconstruct the complete ZIP, verify it against the SHA-256 below. Download MayonakaVoice-QuickStart.html from the same release for the illustrated guide.
This setup program is unsigned. If the source is uncertain or a checksum fails, stop and get a fresh copy from the repository above. Keep Windows security protections enabled.

SHA-256   MayonakaVoice-Windows-x64.zip
{zip_sha256}

https://github.com/tofJykun/MayonakaVoice/blob/main/docs/INSTALL.zh-CN.md
https://github.com/tofJykun/MayonakaVoice/blob/main/docs/INSTALL.md
