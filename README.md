# KonDream · 白上吹雪 AI 桌面宠物

**KonDream** 是一款基于 **Live2D** 与本地 **Irodori-TTS**（白上吹雪微调语音模型）的 Windows AI 桌面宠物应用，结合云端对话大模型（中文回复 + 纯日语同步配音）与定制化手账风格 UI（参考 *hololive Dreams*），提供开箱即用的独立桌面窗口体验。

> **当前版本**：`v1.0.0` ｜ **GitHub**：<https://github.com/xeefish/KonDream> ｜ **QQ 交流群**：`1140969441` ｜ **B站**：[x屑鱼 ↗](https://b23.tv/o4zgRpy)

---

## 核心特性

### 1. 独立桌面应用（免浏览器）
- **单宿主整合**：`KonDream.exe` 直接内嵌 Python 3.12 运行 FastAPI / Uvicorn 后端，通过系统内置 **Microsoft Edge WebView2** 渲染界面，不弹出外部浏览器。
- **干净退出回收**：绑定 Windows Job Object，关闭窗口时自动停止后端与推理进程并清理临时展开的权重文件。
- **内嵌工具入口**：在 **设置 → 工具与监控** 中可直接打开 **语音台** 与 **监控 TUI**（独立终端窗口）。

### 2. 双引擎本地日语语音合成（Irodori-TTS）
- **Rust (CUDA) 引擎（默认，`v0.2.0`）**：基于 `Irodori-RSVK-TTS-v5-Small v0.2.0`，支持 SM120 / RTX 5060 加速、参考音频响度修复与 `fp16_acc32` 高速解码；提供 **`24 / 40 / 60` 步**采样（默认 `24` 步）。
- **CPU (INT8) 备选引擎**：不占显存，适合无独显或低显存场景；保留 **`16 / 24 / 40` 步**采样（默认 `24` 步）。
- **音质与口型联动**：支持短句自然拼接、同轮次种子一致性、高频降噪与淡入淡出，约束纯日语输出并实时驱动口型与表情动作。

### 3. 云端对话、历史与长期记忆
- **支持模型**：`DeepSeek V4.1 Flash`（`deepseek-flash`）与 `Gemini 3.5 Flash-Lite`（`gemini-3.5-flash-lite`），自动遵循 Windows 系统代理。
- **本地加密密钥**：通过 Windows **DPAPI**（`crypt32.dll`）加密保存至 `~/.kondream_keys.json`，零第三方加密依赖。
- **历史与长期记忆**：对话记录本地持久化（`~/.kondream_history.json`）；支持自动摘要与「历史 → 导入记忆」双模式（**让吹雪了解我** / **关于白上吹雪**），内置人设注入防护。
- **弹窗草稿与保存提示**：设置、历史与记忆、音乐播放器右下角统一为「保存」，点右上角 `×` / `Esc` 放弃未保存更改；保存成功时底部居中弹出提示。

### 4. Live2D 4K 高清渲染与自适应 UI
- **原生 4K 贴图高清化**：启用抗锯齿、Mipmap、`16×` 各向异性过滤与 `1.5×–3×` 超采样。
- **画面显示设置**：设置界面支持 **帧数限制（`30 / 50 / 60 / 120 / 不限`）** 与 **抗锯齿开关（`开启 / 关闭`）**，改动自动持久化。
- **交互与构图优化**：
  - 鼠标滚轮按 **5%** 档位缩放模型（`70%–180%`，中键或百分比胶囊点击重置 `100%`）；
  - 所有窗口尺寸下大腿截断处始终贴齐底边，避免窄高窗口“断腿”；
  - 发送消息后保持思考动作直至开始输出语音/动作；
  - 宽屏左右分栏采用半透明磨砂对话框，窄屏上下堆叠模式自动切换为全非透明浅冰白对话框；
  - 像素级透明通道命中检测，支持 **9 部位随机语音互动** 与长按视线跟随。

### 5. 背景音乐（BGM）系统
- **独立「音乐」页签**：内置 8 首精选 BGM，支持本地多文件导入（MP3/OGG/WAV/M4A/FLAC，最大 25 MB）、拖拽/按钮排序、单曲循环 / 列表循环 / 随机播放，以及「游戏 BGM」备选栏（移出后可随时加回）。
- **顶栏迷你播放器**：自适应宽度，支持上一首、播放/暂停、下一首、音量弹出条与一键静音；所有音量调节栏均支持鼠标滚轮 **`±5%`** 微调。角色朗读时自动压低 BGM 音量。

---

## 快速开始

### 方式一：使用便携版（推荐）
1. 下载或获取完整便携版压缩包 `KonDream-Lite-v1.0.0.zip` 并解压。
2. 双击运行 `KonDream-Lite\KonDream.exe`。
3. 首次使用点击右上角 **设置**，填入 DeepSeek 或 Gemini API Key 并点击 **保存**。

### 方式二：旧版升级至 `v1.0.0`（通用直通补丁）
- 适用于 `v0.0.1`、`v0.0.2`、`v0.0.3`、`v0.0.4` 任意版本：
  1. 完全关闭正在运行的 `KonDream.exe`。
  2. 将 `KonDream-Lite-patch-v0.0.x-to-v1.0.0.zip` 解压到 `KonDream-Lite` 目录内（或目录内的独立子文件夹）。
  3. 双击运行 **`应用补丁.cmd`**；更新成功后补丁文件会自动清理删除。
  4. 重新双击 `KonDream.exe` 即可使用 `v1.0.0`。
- 若当前为 `v0.0.4`，也可使用轻量增量包 `KonDream-Lite-patch-v0.0.4-to-v1.0.0.zip`。

### 方式三：从源码运行（开发者）
确保已准备好 `.petservice` 虚拟环境、本地模型权重（`models/`、`outputs/`）、Live2D 资源（`live2d/`）及 `pet_voice/rust_runtime/bin/`。可直接双击根目录的 **`启动桌宠聊天.cmd`** / **`停止桌宠服务.cmd`**，或使用命令行：

```powershell
# 启动主服务与聊天界面（默认端口 8876）
.\.petservice\Scripts\python.exe -u -m pet_voice.server --chat --open

# 单独启动语音监控 TUI
.\.petservice\Scripts\python.exe -X utf8 -u tools\start_voice_tui.py

# 运行单元测试
.\.petservice\Scripts\python.exe -m unittest pet_voice.test_voice pet_voice.test_chat pet_voice.test_bgm -v
```

---

## 目录结构

```text
.
├── pet_voice/              # 核心源码（FastAPI 后端、引擎适配、记忆/密钥/BGM 存储、Web UI）
│   ├── web/                # 聊天界面、语音台、音乐页、Live2D 渲染脚本与主题资源
│   └── rust_runtime/       # Rust 引擎文档、配置模板与许可证（bin/ 已忽略）
├── desktop/                # 桌面端宿主启动器、打包与增量补丁工具（patch_tool.py / archive.py）
├── tools/                  # 辅助脚本（start_voice_tui.py、desktop_menu.py 等）
├── patches/                # 补丁工作流说明与版本更新日志（压缩包与清单已忽略）
├── configs/                # 训练配置示例
├── PET_VOICE.md            # 语音服务技术文档
├── IRODORI_V5_SETUP.md     # Irodori v5 训练环境说明
├── DATASET_HANDOFF_CN.md   # 数据集说明
└── 项目交接.md              # 开发交接记录
```

> 模型权重（`models/`、`outputs/`）、Live2D 模型（`live2d/`）、运行环境（`.petservice/`、`.petcpu/`）、便携包（`KonDream-Lite/`、`dist/`）与个人密钥文件均按 `.gitignore` 规则留在本地，不纳入 Git 仓库。

---

## 环境要求与资源占用

- **系统**：Windows 10 / 11 x64（已安装 Microsoft Edge WebView2 Runtime）
- **显卡**：推荐支持 CUDA 的 NVIDIA 显卡（RTX 30/40/50 系，实测 8 GB 显存流畅运行）；也可切换至 CPU（INT8）模式
- **便携版体积参考**：静态约 `3.77 GB`（压缩包约 `2.74 GiB`）；Rust CUDA 模式运行期间临时展开权重，退出后自动清理

---

## 第三方来源与致谢（Third-Party Sources & Attributions）

本项目为非商业粉丝向开源项目（Fan Project）。所有第三方代码、模型与素材的版权均归其各自原作者或权利方所有。

### 1. 语音合成模型与推理引擎
- **Irodori-TTS v5 Small**：基础日语语音合成模型与训练框架（MIT License）。
- **DACVAE**：日语音频编解码器权重（许可见 `pet_voice/rust_runtime/licenses/dacvae.txt`）。
- **Irodori-RSVK-TTS-v5-Small**：原生 Rust（CUDA / Vulkan）推理引擎与监控 TUI（<https://github.com/HELPMEEADICE/Irodori-RSVK-TTS-v5-Small>，许可见 `pet_voice/rust_runtime/licenses/`）。

### 2. 前端与 Live2D 渲染库
- **PixiJS v6.5.10**：2D WebGL 渲染引擎（MIT License，见 `pet_voice/web/live2d/pixi-LICENSE.txt`）。
- **@pixi/unsafe-eval**：PixiJS CSP 兼容插件（MIT License，见 `pet_voice/web/live2d/csp-LICENSE.txt`）。
- **pixi-live2d-display**：PixiJS Live2D 集成库（MIT License，见 `pet_voice/web/live2d/display-LICENSE.txt`）。
- **Live2D Cubism Core for Web**：Live2D 官方核心运行时（Live2D Proprietary Software License，见 `pet_voice/web/live2d/live2d-core-LICENSE.txt`）。

### 3. 后端、桌面端与工具依赖
- **Python 3.12 / FastAPI / Uvicorn / Starlette / Pydantic / httpx / Rich / psutil**
- **pywebview / Microsoft Edge WebView2**

### 4. 游戏素材、背景音乐与角色 IP 声明
- **holodori-archive**：部分界面视觉参考与游戏素材来源（<https://holodori-archive.fyi>）。
- **版权声明**：角色 **白上吹雪（Shirakami Fubuki）** 及 *hololive Dreams* 相关的 Live2D 模型/动作/表情、界面视觉元素、背景音乐（BGM）与音效等素材，著作权及一切权利均归 **COVER Corporation / hololive production** 及相关版权方所有。
- 本项目与 COVER Corporation、hololive production 及相关游戏官方无任何从属、合作或授权关系，仅供个人学习与非商业交流使用。如版权方提出移除请求，将立即删除相关内容。

### 5. 云端对话接口（由用户自行配置）
- **DeepSeek API**（<https://platform.deepseek.com/>）
- **Google Gemini API**（<https://ai.google.dev/>）
- 本项目不包含任何内置密钥，API Key 仅保存在用户本机 DPAPI 加密文件中。
