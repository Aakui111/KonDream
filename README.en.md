# KonDream · A Live2D companion for Windows

[简体中文](README.md) · **English** · [日本語](README.ja.md)

Chat with **Shirakami Fubuki**, **Ookami Mio** and **Tokino Sora** in English, Japanese or Chinese and hear them respond in Japanese. Click a reply to replay it. Each character has a room, a voice and a wardrobe of her own. The app remembers which outfit you picked for each one.

[Download for Windows](https://github.com/xeefish/KonDream/releases) · [More screenshots](README.md#实机预览) · [Report an issue](https://github.com/xeefish/KonDream/issues)

| Shirakami Fubuki | Ookami Mio |
| --- | --- |
| ![Fubuki chatting](docs/preview/v1.1.0/fubuki-chat.png) | ![Mio chatting](docs/preview/v1.1.0/mio-chat.png) |

## Change the interface language

To upgrade from v1.1.3 to v1.2.0, close the app, back up the folder, extract the patch into an empty subfolder beside `KonDream.exe`, and run `应用补丁.cmd` there.

Open **设置** (Settings), select **English** under **界面语言** (Language), then click **Save**. The change applies to Voice Studio too. Press Esc to discard the preview. The app remembers your choice on restart.

The interface supports Simplified Chinese, English and Japanese. New cloud replies follow your saved interface language. Speech remains in Japanese. Switching languages leaves your conversations and memories intact.

Each chat saves its latest 200 messages locally. New messages continue to be saved after that limit. When memory space runs low, automatic summaries are removed before memories you confirmed.

## Get started

1. Extract the full v1.2.0 package to a new folder. For a split archive, keep all parts together and open .zip.001 with 7-Zip.
2. Extract to a writable folder and run **KonDream.exe**. Keep the app and runtime folders beside it. Allow time for the first launch to restore Mio’s and Sora’s models.
3. Open **Settings**, choose DeepSeek or Gemini and save your own API key. Cloud chat sends your messages and relevant context to that provider and may incur charges. Irodori-TTS synthesizes speech locally.
4. Choose **Character** to switch companions. Use **Outfit** in the lower left to change clothes. **History** contains past chats and memories. Control the same playlist from **Music** or the player above the chat.

Windows 10 or 11 x64 and WebView2 are required. All three voices support Rust/CUDA and CPU/INT8. Allow 18 GiB of free space after extraction.

## Running from source

The repository does not bundle model weights, Live2D models, the Python environment or the complete inference runtime. See the [asset paths and launch commands](README.md#从源码运行) and [character definitions](pet_voice/characters.py). With the dependencies in place, run the following from the repository root.

```powershell
# Install the offline language detector once
.\.petservice\Scripts\python.exe -m pip install lingua-language-detector==2.1.1 wordfreq==3.1.1 lemminflect==0.2.3

.\.petservice\Scripts\python.exe -m pet_voice.server --chat --open
```

### Linux (chat and local voice)

The server, browser chat page and local Vulkan voice run on Linux; the Live2D desktop pet window remains Windows-only. See the [Linux setup guide](docs/linux-voice.md) for the runtime and model files. You need Python 3.12 and `secret-tool` (Arch: `libsecret`, Debian/Ubuntu: `libsecret-tools`) to save API keys.

```bash
python3.12 -m venv .petservice
.petservice/bin/python -m pip install fastapi uvicorn websockets httpx numpy psutil rich lingua-language-detector==2.1.1 wordfreq==3.1.1 lemminflect==0.2.3
./start-linux.sh         # start and open the chat page
./start-linux.sh --stop  # stop
```

## License and credits

KonDream is an unofficial fan project. The [KonDream Non-Commercial License 1.0](LICENSE) permits non-commercial use, modification and free redistribution with attribution and the license included. Identify changes in modified versions. Commercial use requires prior written permission from xeefish. Earlier MIT grants remain in effect.

Third-party code, models, characters, artwork and music retain their own terms. See [credits and third-party licenses](README.md#credits). The Chinese license text governs.
