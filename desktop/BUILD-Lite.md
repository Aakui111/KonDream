# 三角色便携版的本地构建

在项目根目录用 PowerShell 运行。需要 Windows x64、Python 3.12、项目的 .petservice 环境，以及 PATH 中的 MinGW-w64 gcc 和 windres。

## 资源准备

- 角色注册表位于 `pet_voice/characters.py`。每位角色都需要 voice_model 指向的合并权重、同目录 tokenizer、voice_config、Rust 参考 WAV 和 CPU 参考 latent。两种参考应当来自同一段录音。
- Live2D 文件放在 `live2d/<角色 ID>/models`。专属音乐放在 `pet_voice/web/theme/bgm/<角色 ID>_theme.*`。缺少专属音乐时使用前端主题设置的回退曲目。
- Python 备用引擎依赖本地 Irodori-TTS、对应 .venv 和 .petcpu。可以用 PET_VOICE_GPU_BACKUP_ROOT 指定运行环境根目录。角色权重和参考文件始终取自当前项目。
- 在 .petservice 中没有 pywebview 时，可单独准备桌面依赖。

```powershell
.\.petservice\Scripts\python.exe -m pip install --target .petdev/desktop-deps pywebview==6.2.1
```

## 构建与检查

```powershell
.\.petservice\Scripts\python.exe desktop/package.py --target dist/three-characters/KonDream-Lite
.\dist\three-characters\KonDream-Lite\KonDream.exe --smoke-ui
```

选择空的目标目录。构建器会编译启动器，并将各角色的合并权重压缩为 compact.safetensors，同时写入还原用的 header.bin。无需预先运行 compact_weights.py。检查目标目录的 check.txt 和启动日志。切换角色后，分别用 CPU 和 Rust 合成相同的短句，核对角色名、参考路径和音频输出。

未指定 --target 时，输出到 dist/KonDream-Lite。desktop/archive.py 使用此默认目录。构建只生成本地文件，不会发布到 GitHub。

版本号取自 `pet_voice/web/chat.html` 的 `appVersion`，与更新器共用读取逻辑。构建时生成 Windows 版本资源和根目录的 `.patch_version`。例如 `v1.1.3` 对应 Windows 文件版本 `1.1.3.0`。变更版本后请重新构建，再用一致的目标版本生成补丁。
