# Windows release packaging · Windows 分卷发布

## For people installing MayonakaVoice

On [Releases](https://github.com/tofJykun/MayonakaVoice/releases), download **MayonakaVoice-Setup-x64.zip**. Extract the small ZIP and open **MayonakaVoice-Setup.exe**. The installer uses the Windows .NET Framework. It runs without administrator rights and does not start the app automatically. For offline use put the 36 original parts beside the extracted EXE. [Illustrated instructions](https://github.com/tofJykun/MayonakaVoice/blob/main/docs/INSTALL.md)

## 普通用户安装

在 [Releases](https://github.com/tofJykun/MayonakaVoice/releases) 下载 **MayonakaVoice-Setup-x64.zip**，解压后双击 **MayonakaVoice-Setup.exe**。安装器使用 Windows 的 .NET Framework，无需管理员权限，不会自动运行主程序。离线时把 36 个原始分卷放在解压出的安装器 EXE 旁。[中文安装图解](https://github.com/tofJykun/MayonakaVoice/blob/main/docs/INSTALL.zh-CN.md)

## For maintainers · 维护者说明

The Windows app and the portable ZIP are unchanged. The v1.0.0 tag identifies the original application source. The installer, updated guides and checksum list were added on `main` after the tag. The [release notes](RELEASE-v1.0.0.md) describe the split download.

Windows 主程序及完整 ZIP 保持原样。原有标签 `v1.0.0` 对应发布时的应用源码。安装器、分卷校验值和新版指南在后续提交中加入 `main`。[中英发布说明](RELEASE-v1.0.0.md) 可复制到同一版本的 Release。

### Inputs · 输入文件

Use Windows x64 and Python 3.11. Building Setup also needs the .NET Framework 4.x C# compiler at `%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe`. Put these inputs under `release\` at the root of the working tree. No GitHub sign-in is required to build or verify the files.

使用 Windows x64、Python 3.11 和 Windows 自带或通过 .NET Framework 安装的 C# 编译器。将以下文件放在工程根目录的 `release\` 下。本机生成附件和测试不需要 GitHub 登录。

- `MayonakaVoice-Windows-x64.zip` — original complete portable application with `MayonakaVoice/portable.json` / 含清单的完整便携包
- `MayonakaVoice-Windows-x64.zip.sha256` — one SHA-256 and filename / 一行 SHA-256 与对应文件名
- `MayonakaVoice-QuickStart.html` — standalone bilingual guide / 中英文离线图解

```powershell
py -3.11 distribution\release_parts.py --tag v1.0.0
py -3.11 -m pytest -q distribution\test_release_parts.py
```

The packaging command checks the original ZIP, verifies the release tag and creates a flat folder, `release\GitHub-Upload-v1.0.0\`. Run the tests with the development dependencies installed. The tests use small synthetic inputs and make no network requests. Rebuilding can change compiler timestamps and the installer hash. Publish one matched set of files. Keep prior released assets and checksums together.

打包命令核验完整 ZIP 和标签，输出到 `release\GitHub-Upload-v1.0.0\`。运行测试需要开发依赖，测试使用本地小样本，无网络请求。重新编译可能因时间戳改变安装器校验值。请使用同一次构建的附件和校验清单。

### Publishing · 上传

Upload the folder's **39 files** to the **Attach binaries** area of the release for `v1.0.0`. Keep their names unchanged. Upload in small batches. If a transfer fails, retry only missing files. Wait for all uploads to complete before publishing.

在 `v1.0.0` 的 Release 页面，将文件夹内的 **39 个文件**分批拖到 **Attach binaries** 区域，保持文件名不变。中断后可只补传缺失项。确认全部上传后再发布。

| Files / 文件 | Count / 数量 |
| --- | ---: |
| `MayonakaVoice-Setup-x64.zip` | 1 |
| `MayonakaVoice-Windows-x64.zip.001` … `.036` | 36 |
| `MayonakaVoice-QuickStart.html` | 1 |
| `SHA256SUMS.txt` | 1 |

The SHA-256 manifest covers the other 38 files. Each part is a consecutive range of the original ZIP. The first 35 files are 48 MiB each and the last is 36,451,883 bytes. Join in numeric order to reconstruct the original 1,798,059,563-byte ZIP. Its SHA-256 is `2ae8e5d7d1f816cfcb5d12c338944e72158a21a46bee1b0a350b9311b798b7f0`.

清单覆盖其余 38 个附件。前 35 卷各 48 MiB，最后一卷为 36,451,883 字节。按编号顺序连接全部分卷，可还原为 1,798,059,563 字节的完整 ZIP，校验值见上方。整包无需再作为附件上传。

### Installer behavior · 安装器工作方式

[Package.cs](Package.cs) checks a built-in list of part lengths and SHA-256 digests, then verifies the entire ZIP before extraction. It reads the parts through a seekable stream. No second copy of the ZIP is required. Interrupted downloads can resume at part boundaries in the same parent folder. Setup preserves user-supplied files, removes its downloaded cache after success and refuses to replace an existing application directory. The installer is unsigned. Verify it against the published checksum and leave Windows security protections enabled.

安装器先按内置清单校验每卷，再核对完整 ZIP，通过后才解压。程序从分卷直接读取，不额外生成完整 ZIP。下载中断时，在同一路径重试即可复用已经核验的完整分卷。安装成功会清理安装器自身的下载缓存，保留手动下载的文件，不覆盖已有程序目录。安装器未使用商业代码签名，请核对发布的校验值，保持系统安全防护开启。

For unattended offline verification, place all parts beside the extracted installer and wait for the process exit code. A zero exit code indicates success. Both commands run without network access. The second requires a parent folder with no existing MayonakaVoice child.

自动化离线测试前，先把分卷放到解压出的安装器旁。这两条命令都不联网，退出码为零表示成功。第二条需要一个没有同名程序子目录的上级文件夹。

```powershell
(Start-Process -FilePath .\MayonakaVoice-Setup.exe -ArgumentList '--verify' -Wait -PassThru -WindowStyle Hidden).ExitCode
(Start-Process -FilePath .\MayonakaVoice-Setup.exe -ArgumentList '--offline-install "D:\Apps"' -Wait -PassThru -WindowStyle Hidden).ExitCode
```
