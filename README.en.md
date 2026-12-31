# KonDream · A Live2D companion for Windows

[简体中文](README.md) · **English** · [日本語](README.ja.md)

Chat with **Shirakami Fubuki** and **Ookami Mio** in English, Japanese or Chinese and hear them respond in Japanese. Click a reply to replay it. Each character has a room, a voice and a wardrobe of her own. The app remembers which outfit you picked for each one.

[Download for Windows](https://github.com/xeefish/KonDream/releases) · [More screenshots](README.md#实机预览) · [Report an issue](https://github.com/xeefish/KonDream/issues)

| Shirakami Fubuki | Ookami Mio |
| --- | --- |
| ![Fubuki chatting](docs/preview/v1.1.0/fubuki-chat.png) | ![Mio chatting](docs/preview/v1.1.0/mio-chat.png) |

## Change the interface language

[v1.1.3](https://github.com/xeefish/KonDream/releases/tag/v1.1.3) retries interrupted downloads and resumes them during the same installation when supported. On v1.1.2, check for updates in Settings. If the download times out, close the app, back up the folder and extract the standalone updater fix beside KonDream.exe. Restart and check again. The standalone fix leaves the version number unchanged.

Open **设置** (Settings), select **English** under **界面语言** (Language), then click **Save**. The change applies to Voice Studio too. Press Esc to discard the preview. The app remembers your choice on restart.

The interface supports Simplified Chinese, English and Japanese. New cloud replies follow your saved interface language. Speech remains in Japanese. Switching languages leaves your conversations and memories intact.

## Get started

1. Download both parts of [v1.1.1](https://github.com/xeefish/KonDream/releases/tag/v1.1.1) and open .zip.001 with 7-Zip. Apply the [v1.1.2 patch](https://github.com/xeefish/KonDream/releases/tag/v1.1.2) manually before updating to v1.1.3.
2. Extract to a writable folder and run **KonDream.exe**. Keep the app and runtime folders beside it. Allow time for the first launch to restore Mio’s model.
3. Open **Settings**, choose DeepSeek or Gemini and save your own API key. Cloud chat sends your messages and relevant context to that provider and may incur charges. Irodori-TTS synthesizes speech locally.
4. Choose **Character** to switch companions. Use **Outfit** in the lower left to change clothes. **History** contains past chats and memories. Control the same playlist from **Music** or the player above the chat.

Windows 10 or 11 x64 and WebView2 are required. Choose Rust/CUDA on a supported NVIDIA GPU, or CPU/INT8 for CPU inference. For both character voices, use Rust/CUDA. Allow at least 13 GiB of free space after extraction.

## Running from source

The repository does not bundle model weights, Live2D models, the Python environment or the complete inference runtime. See the [asset paths and launch commands](README.md#从源码运行) and [character definitions](pet_voice/characters.py). With the dependencies in place, run the following from the repository root.

```powershell
# Install the offline language detector once
.\.petservice\Scripts\python.exe -m pip install lingua-language-detector==2.1.1 wordfreq==3.1.1 lemminflect==0.2.3

.\.petservice\Scripts\python.exe -m pet_voice.server --chat --open
```

### Linux (chat page only)

The server and browser chat page run on Linux without local voice or the desktop pet window. You need Python 3.12 and `secret-tool` (Arch: `libsecret`, Debian/Ubuntu: `libsecret-tools`) to save API keys. Place the `live2d/` folder from the release package in the repository root.

```bash
python3.12 -m venv .petservice
.petservice/bin/python -m pip install fastapi uvicorn websockets httpx numpy psutil rich lingua-language-detector==2.1.1 wordfreq==3.1.1 lemminflect==0.2.3
./start-linux.sh         # start and open the chat page
./start-linux.sh --stop  # stop
```

## License and credits

KonDream is an unofficial fan project. The [KonDream Non-Commercial License 1.0](LICENSE) permits non-commercial use, modification and free redistribution with attribution and the license included. Identify changes in modified versions. Commercial use requires prior written permission from xeefish. Earlier MIT grants remain in effect.

Third-party code, models, characters, artwork and music retain their own terms. See [credits and third-party licenses](README.md#credits). The Chinese license text governs.
