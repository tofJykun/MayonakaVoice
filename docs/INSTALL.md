# MayonakaVoice · Windows setup

[简体中文](INSTALL.zh-CN.md) · [Project home](../README.md) · [Windows releases](https://github.com/tofJykun/MayonakaVoice/releases)

**First time here?** Install the app, sign in, preview a voice and ask a question. Skip step 2 if you only need Mandarin and English speech. Steps 5–8 are optional.

## Download Setup

1. On the [Releases page](https://github.com/tofJykun/MayonakaVoice/releases), download **MayonakaVoice-Setup-x64.zip** under **Assets**. This is the only file to fetch manually for online setup. The *Source code* archives are for developers.
2. Right-click the ZIP and choose **Extract All**. Open **MayonakaVoice-Setup.exe**, choose a writable parent folder such as `D:\Apps` and click **Install**. Setup creates a new `MayonakaVoice` subfolder. If one exists, choose another location to keep your previous data.
3. Setup downloads and checks 36 parts (1.67 GiB in total) and extracts them. Allow about 4.5 GiB during installation and 2.63 GiB afterwards. If interrupted, select the same location to reuse verified parts.
4. Click **Open folder** and run **MayonakaVoice.exe**. You can create a shortcut to this file for future use.

![Choose a parent folder in Windows Setup](images/setup-en.png)

<a id="offline"></a>

### Offline installation and manual downloads

On a connected computer, download Setup and all 36 files from `MayonakaVoice-Windows-x64.zip.001` through `.036` from **the same release**. Extract the setup ZIP and place the intact parts beside **MayonakaVoice-Setup.exe**, keeping the original names. Select **Offline only** and click **Install**. Offline installation needs no connection. Codex requires internet access and an account.

You can also fetch a single missing part, place it beside Setup and retry in online mode. If Setup reports a checksum error, move the named file aside and download that part again. If you already have the original 1.67 GiB full ZIP, you can extract it directly. Keep `AppRuntime` and `Runtime` beside the app.

To read offline, download the [single-file guide](https://github.com/tofJykun/MayonakaVoice/raw/main/docs/MayonakaVoice-QuickStart.html) and open it in a browser. You can switch languages and enlarge screenshots.

<details>
<summary>Optional · Verify Setup, a part or the full ZIP</summary>

This setup program is unsigned. Get it from this repository’s Releases page and keep Windows security protections enabled. In PowerShell, run the following command in your download folder. Compare the result with the matching line in [SHA256SUMS.txt](../distribution/SHA256SUMS.txt) for your version. Substitute a part name to verify an individual download.

```powershell
Get-FileHash -LiteralPath '.\MayonakaVoice-Setup-x64.zip' -Algorithm SHA256
```

Setup checks all parts and the complete archive. The command and value below apply only to a manually reconstructed full ZIP.

```powershell
Get-FileHash -LiteralPath '.\MayonakaVoice-Windows-x64.zip' -Algorithm SHA256
```

`2ae8e5d7d1f816cfcb5d12c338944e72158a21a46bee1b0a350b9311b798b7f0`

</details>

[1. Install](#step-1) · [2. Components](#step-2) · [3. Voices](#step-3) · [4. Talk](#step-4) · [5. Pauses](#step-5) · [6. Wake](#step-6) · [7. App input](#step-7) · [8. Meetings](#step-8)

<a id="step-1"></a>

## 1. Sign in on this PC

Open the installed **MayonakaVoice.exe**.

1. Keep **AppRuntime** and **Runtime** next to the program. You do not need to install Python. Launch the extracted copy. It uses Windows UI fonts and bundles no fonts.
2. Open **Setup & sign-in**. Choose **Sign in with ChatGPT** and use your own account in the browser. If Codex is signed in, you can connect directly.
3. Choose a folder under **New chats in**. Keep detected paths that work. The picture shows example paths relative to the extracted folder.

If you only need the base package, choose **Save and connect** and continue to step 3.

![Install · Sign in on this PC](images/portable-en-setup.png)

> **Two optional items need attention?**
>
> Two optional Laura files are absent. Recognition and Mandarin and English speech are ready. For missing core files, browse to an existing copy or install in a new folder.

<a id="step-2"></a>

## 2. Add more languages

Complete this step for additional voices and cross-language speech.

1. Choose **Install and verify**. Select **Multilingual speech and shared voice engines** for a download of about 819 MB.
2. With a compatible NVIDIA GPU and driver, you can select acceleration for an extra 1.79 GB. CPU users can skip this option.
3. Read the component licenses and choose **Install**. When it finishes, return to the previous window and choose **Save and connect** to restart.

![Components · Add more languages](images/portable-en-components.png)

> **Interrupted download?**
>
> Check the connection and disk space, then run Install and verify again. Verified files are reused. Language engines do not add selectable voices.

<a id="step-3"></a>

## 3. Preview a voice

Click the voice name below the microphone button to open the list.

1. Choose **Chinese F 001** or **Chinese M 069**. Click **Preview**, then **Use voice**.
2. To add a trusted **.voma** file, click **Voice folder**. Copy the file, wait until the copy finishes, then use the refresh icon.
3. To remove a voice, switch to another voice and move the file out. Keep at least one stock voice.

![Voices · Preview a voice](images/portable-en-voices.png)

> **Where are the files?**
>
> The default folder is Runtime\SherpaONNX-TTS\Voices. Do not unzip the plug-in or change its extension. Cross-language reading does not translate text. Pronunciation and timbre can vary.

<a id="step-4"></a>

## 4. Start talking

Choose an existing Codex chat or start a new one. To use a busy chat, close it in the client that holds it and refresh the list.

1. Under **Voice settings → Audio**, start with the system defaults. Once speech is ready, click **Start talking** once. Listening pauses during speech and resumes afterward.
2. Work mode preserves the full task. To hear replies sooner, try **Casual chat** under **Chat**.
3. Plain text works by default. Under **Chat rules**, choose **Brief spoken replies**, **Speech cues** or **Speak symbols**. Each change sends one message to this chat. **Connected speech** in **Effects** groups unmarked Mandarin locally and can delay playback.
4. Press **Esc** to stop. Hold **F8** for one longer request. If you require a wake name, say it during the same press. Stopping will not undo actions already taken.
5. **Adjust speech features to available memory** is off by default. Turn it on to prioritize listening and your warm voice. Low memory may trigger Windows speech. Restart to reselect GPU or CPU.

![Talk · Start talking](images/portable-en-audio.png)

> **Giving instructions that change files?**
>
> In Voice settings → Chat, turn on Review transcription before sending. Fast is off by default and may use more quota. To free GPU resources for games, select Reserve GPU for games and restart.

<a id="step-5"></a>

## 5. Leave time to breathe

If one sentence becomes two requests, try 1.2 seconds.

1. Stop listening. Open **Voice settings → Audio** and find **End of speech**.
2. Drag the slider or enter **0.2–3 seconds**. Editing the value turns Auto off. Select **Save changes** and start listening again.
3. Say “Please translate”, pause for about a second, then finish with “the second paragraph”. Increase the wait if speech still splits. Shorten it if replies start too late.
4. Turn **Auto** back on to adapt to the sentence. With **F8**, hold until you finish speaking.

![Pauses · Leave time to breathe](images/pause-en.png)

> **Which timer do I need?**
>
> This sets the pause within one request, for both a mic and app audio. After a name alone, use Wait for speech in Wake. Before an app starts playing, use Silence timeout under From app.

<a id="step-6"></a>

## 6. Respond only when called

Under Voice settings → Wake, turn off Respond to all speech. Start with Phonetic.

1. **Phonetic** is the default. It accepts matching Mandarin syllables regardless of tone. 晓夜 also matches 宵夜, 咲夜 and 小叶.
2. Still missing calls? Try **Relaxed** for alternate readings and commas inside a name. For fewer false activations, use **Balanced** to check context.
3. **Exact** only accepts the configured name and typed aliases in the main transcript. Add common spellings to Aliases.
4. Save, then say “Mayonaka, read this for me”. While listening continuously, you can call the name alone and start your request within 5 seconds by default. Say “cancel” to dismiss.

![Wake · Respond only when called](images/settings-en-4.png)

> **Sharing a room?**
>
> Keep the name and request together. Other voices could be picked up after the name. Review important requests before sending. With F8, include both the name and request in the same press.

<a id="step-7"></a>

## 7. Listen to one app

Transcribe a browser or another running app. Requires Windows build 20348 or later.

1. Launch the target app. Open **Voice settings → Audio → From app**, refresh the list and choose a process. The ID in the picture is an example.
2. Keep **Review app audio transcripts before sending** on. Choose **Use this app** and save. Click **Listen to app**, then start playback. **Esc** stops listening.
3. **Silence timeout** defaults to **No limit**. Choose 5 seconds to 5 minutes for a timer that resets on sound. With **F8**, release the key to finish.
4. To finish the test without sending, clear the text. To use your microphone again, restore **System default · Auto** for input and save.

![App input · Listen to one app](images/route-en-input.png)

> **Hearing more than one tab?**
>
> Capture includes child processes, so you may hear multiple tabs. Pause other content. Select the app again after restarting it.

<a id="step-8"></a>

## 8. Send speech to a meeting

Install the official VB-CABLE separately if you need a virtual microphone. Leave calls and stop recording before testing.

1. Under **Voice settings → Audio → To app**, choose **Use CABLE Input** and save. Previews now go to the cable.
2. Press **Win + R** and enter **mmsys.cpl**. On Recording, watch the **CABLE Output** meter during a preview. Use that device for your meeting microphone and physical headphones or speakers for playback.
3. Press **Esc** to stop. Restore the previous microphone and speakers in the meeting app and the original input and output in MayonakaVoice. Save the settings.

[Get the optional driver from VB-Audio](https://vb-audio.com/Cable/)

![Meetings · Send speech to a meeting](images/route-en-output.png)

> **No sound or an echo?**
>
> Check the meeting speakers and the Windows communications output. Keep them off the cable. Other apps listening on the cable can hear it too. Normal voice chat and app capture do not need this driver.

## More help

[Setup and troubleshooting](PORTABLE.txt) · [Voice plug-ins](VOICE-FORMAT.md#on-another-windows-pc) · [Components and licenses](../NOTICE.md)

Recognition and the stock voices run locally. Submitted text goes to Codex for processing. Do not share the data folder from a used installation, personal voices or sign-in details.
