# KonDream · A Live2D companion for Windows

[简体中文](README.md) · **English** · [日本語](README.ja.md)

Chat with **Shirakami Fubuki** and **Ookami Mio** in English, Japanese or Chinese and hear them respond in Japanese. Click a reply to replay it. Each character has a room, a voice and a wardrobe of her own. The app remembers which outfit you picked for each one.

[Download for Windows](https://github.com/xeefish/KonDream/releases) · [More screenshots](README.md#实机预览) · [Report an issue](https://github.com/xeefish/KonDream/issues)

| Shirakami Fubuki | Ookami Mio |
| --- | --- |
| ![Fubuki chatting](docs/preview/v1.1.0/fubuki-chat.png) | ![Mio chatting](docs/preview/v1.1.0/mio-chat.png) |

## Change the interface language

On v1.1.2, check for updates in Settings. If the download times out, [download the v1.1.3 patch](https://github.com/xeefish/KonDream/releases/download/v1.1.3/KonDream-Lite-patch-v1.1.2-to-v1.1.3.zip). Close the app and back up its folder. Create an empty subfolder next to `KonDream.exe`, extract the patch there and run `应用补丁.cmd`.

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

To run the Windows unit tests from the repository root:

```powershell
.\.petservice\Scripts\python.exe -m unittest pet_voice.test_voice pet_voice.test_chat pet_voice.test_keystore pet_voice.test_bgm pet_voice.test_updater -v
```

### Linux / WSL2 (experimental browser mode without voice)

The Linux source path serves the local browser UI and chat without initializing voice inference. Voice features and model-dependent assets are unavailable in this mode. CUDA, PyTorch, pywebview and Windows WebView2 are not required. Use Linux x86-64 with Python 3.12.

For user-supplied Linux Irodori/CUDA runtime setup and its verification limits, see [Linux runtime setup](docs/linux-runtime-setup.md). The changes and validation results are summarized in [Linux port change summary](docs/linux-port-change-summary.md).

From the repository root, run `setup-linux.sh` to initialize a missing `.petservice` and install the exact pins in `requirements-linux.txt`. The setup script writes a project-path and random-nonce ownership record only when it creates a new venv; it never overwrites an existing environment. Cleanup keeps environments whose ownership cannot be proven:

```bash
export HOME="$PWD/.cache/home" TMPDIR="$PWD/.cache/tmp"
export XDG_CACHE_HOME="$PWD/.cache/xdg" PIP_CACHE_DIR="$PWD/.cache/pip"
export UV_CACHE_DIR="$PWD/.cache/uv" PYTHONPYCACHEPREFIX="$PWD/.cache/pycache"
PYTHON_BIN=python3.12 ./setup-linux.sh
.petservice/bin/python -m pip install --cache-dir "$PIP_CACHE_DIR" -r requirements-linux.txt
./start.sh --no-open --port 8876
./start.sh --port 8876 --open
./stop.sh --port 8876
./test-linux.sh
tools/test_cleanup_linux_cache.sh
./clean-local.sh --dry-run
./clean-local.sh --confirm
```

`PYTHON_BIN` may select the setup interpreter, and `setup-linux.sh` verifies that it is Python 3.12 before creating the venv. `./test-linux.sh` includes `pet_voice.test_keystore`; Windows-only DPAPI cases are reported as skipped on Linux. `--no-open` explicitly suppresses browser launch (the default); `--open` requests it. `start.sh` always uses no-voice mode. The server writes logs under `.cache/logs/`. The Linux voice TUI needs a voice-enabled service; `./start.sh` always uses no-voice mode. For manual launch, point `HOME`, `TMPDIR`/`TMP`/`TEMP`, `XDG_CACHE_HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `PIP_CACHE_DIR`, `UV_CACHE_DIR`, `PYTHONPYCACHEPREFIX` and `PYTHONPATH` to project-local paths; the runtime guide has the copyable command. `tools/start_voice_tui.py` selects its service using `PET_VOICE_SERVICE_URL` (default `http://127.0.0.1:8876`) and has no `--port` option; the standalone Rich monitor accepts `--port`. Browser-initiated launch checks the live Wayland socket named by `WAYLAND_DISPLAY` or the local X11 socket named by `DISPLAY`, plus an available terminal. If either is missing, the endpoint returns HTTP 409 with a manual command containing the project-local environment. A successful Linux response means `mode=launch-requested`, `confirmed_open=false`; the UI reports that the request was sent and terminal opening is unconfirmed. Windows behavior is unchanged. Stop a running service before cleanup. With no argument or with `--dry-run`, `./clean-local.sh` previews cleanup without deleting anything. With `./clean-local.sh --confirm`, it first clears the contents of `.cache/{pip,uv,tmp,xdg,pycache,logs}` directories that pass the project-path safety checks, then validates `.petservice`. If an existing venv cannot be verified, the script reports a refusal, keeps the venv, and may exit with status 1; cache/log cleanup already completed is not rolled back. `.cache/home` (history, preferences and key storage) and other project data are preserved.

## License and credits

KonDream is an unofficial fan project. The [KonDream Non-Commercial License 1.0](LICENSE) permits non-commercial use, modification and free redistribution with attribution and the license included. Identify changes in modified versions. Commercial use requires prior written permission from xeefish. Earlier MIT grants remain in effect.

Third-party code, models, characters, artwork and music retain their own terms. See [credits and third-party licenses](README.md#credits). The Chinese license text governs.
