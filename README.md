# KonDream · 白上吹雪 AI 桌面宠物

**KonDream** 是一款基于 **Live2D** 与本地 **Irodori-TTS**（白上吹雪微调语音模型）的 Windows 桌面宠物应用，结合云端对话大模型（中文回复 + 纯日语同步配音）与定制化 UI（参考 *hololive Dreams* 风格），提供开箱即用的独立桌面窗口体验。

> 当前已存档版本：`v0.0.3`（`KonDream-Lite` 便携版，后续开发按增量补丁更新）

---

## 核心特性

### 1. 独立桌面应用（免浏览器）
- **单宿主整合**：`KonDream.exe` 直接内嵌 `runtime\python312.dll` 并在进程内运行 FastAPI / Uvicorn 后端，通过系统内置 **Edge WebView2** 渲染界面，无独立 `python.exe` 进程、不弹出外部浏览器。
- **自定义图标与进程信息**：嵌入すこんぶ图标与 PE 版本信息（任务管理器统一归入 **`KonDream`**）。
- **干净退出回收**：绑定 Windows Job Object，关闭窗口时自动停止后端与推理进程并清理临时展开的权重文件。
- **默认启动体验**：启动加载界面等待 **5 秒**（`MIN_BOOT_MS = 5000`），自动播放欢迎回来 / 问候语音。

### 2. 双引擎本地日语语音合成（Irodori-TTS）
- **Rust (CUDA) 引擎（启动默认）**：低延迟高速合成，BF16 权重便携存储（启动时流式展开至 FP32，退出自动删除）。
- **CPU (INT8) 备选引擎**：不占显存，适合无独显或低显存场景。
- **默认参数**：每次启动固定重置为 **Rust 引擎**、**24 步采样**（`24 步 · 均衡清晰，默认推荐`），运行期间可在设置中临时切换。
- **音质优化**：短句自然拼接、同轮次种子一致性、高频降噪与淡入淡出处理，并约束提示词输出纯日语以避免 TTS 跳过英文词。
- **实时状态监控**：支持 Rust 原生监控与同风格 Rich CPU 监控面板（`语音监控.cmd` / `启动语音TUI.cmd`）。

### 3. 对话、历史与长期记忆
- **支持模型**：
  - `DeepSeek V4.1 Flash`（`deepseek-flash`）
  - `Gemini 3.5 Flash-Lite`（`gemini-3.5-flash-lite`）
- **API 密钥加密存储**：调用 Windows 系统自带 **DPAPI**（`crypt32.dll`）加密保存至 `~/.kondream_keys.json`，零第三方加密依赖、页面不可复制明文。
- **聊天历史与长期记忆**：
  - 历史对话本地持久化（`~/.kondream_history.json`），重启后可继续聊天；
  - 每满 **10 轮对话** 自动提炼摘要写入长期记忆库（`~/.kondream_memory.json`）。
  - 「历史 → 让吹雪了解我」支持粘贴介绍或导入聊天文件。云端提炼可能计费，600 字以内可直接用原文，确认后保存，后续云端聊天会参考记忆。
- **气泡即播**：点击任意宠物回复气泡即可重播对应日语语音；支持音量调节（0%–150%）。

### 4. Live2D 交互与定制化 UI
- **口型与动作联动**：语音播放期间实时驱动口型与表情动作，每句只播一遍动作，播完后保持 **2 秒** 再以平滑淡入（`FadeInTime = 1.2s`）恢复至待机 `Idle`。
- **长按视线跟随**：在 Live2D 画面按住鼠标拖动，模型眼球与头部会平滑跟随视线。
- **9 部位点击随机语音**（短按 `< 320ms` 触发，与长按互不冲突，各部位 4 条不同风格纯日语语音 + 中文台词，播完 1 秒自动淡出且不入历史）：
  - 呆毛（`ahoge`）：娇嗔惊讶、敏感炸毛型
  - 耳朵（`ears`）：软萌怕痒、狐耳抖动型
  - 头部（`head`）：温柔治愈、享受摸头型
  - 嘴（`mouth`）：俏皮嘟囔、爱闹咬人型
  - 手臂（`arms`）：元气互动、拉手邀约型
  - 身体（`body`）：活泼撒娇、蹭蹭提醒型
  - 胸部（`chest`）：害羞慌张、傲娇抗议型
  - 肚脐眼（`navel`）：怕痒炸裂、笑闹躲闪型
  - 腰部 / 下半身（`lower`）：慌张护裙、害羞跳脚型
- **特殊事件语音**：换装、新建对话、切换历史对话、启动欢迎回来均配有独立随机语音。

---

## 快速开始

### 使用便携版（推荐）
1. 进入 [KonDream-Lite](file:///d:/work/语音训练/KonDream-Lite) 目录。
2. 双击运行 [KonDream.exe](file:///d:/work/语音训练/KonDream-Lite/KonDream.exe)。
3. 首次使用点击右上角 **设置**，填入 DeepSeek 或 Gemini API Key 并点击 **完成**（会自动 DPAPI 加密保存在本机）。
4. 如需查看实时语音合成状态，可双击 `语音监控.cmd`。

### 应用增量更新补丁
1. 完全关闭正在运行的 `KonDream.exe`。
2. 将补丁压缩包（位于 [patches/](file:///d:/work/语音训练/patches)）解压到 `KonDream-Lite` 目录内或同级目录。
3. 双击运行 **`应用补丁.cmd`**，脚本会自动校验 SHA-256、更新/新增/删除文件并记录 `.patch_version`。

---

## 目录结构

```text
.
├── KonDream-Lite/          # 独立便携版（无损瘦身，约 3.77 GB）
│   ├── KonDream.exe        # 内嵌 Python + Job Object 宿主启动器
│   ├── runtime/            # 嵌入式 Python 3.12 + pywebview + FastAPI/Uvicorn
│   ├── app/                # 业务代码、Live2D、BF16 压缩权重、Rust/CPU 引擎
│   ├── 使用说明.txt
│   └── 语音监控.cmd
├── pet_voice/              # 开发源码（后端 API、引擎适配、记忆/密钥存储、Web UI）
│   └── web/                # 前端界面、steps.js、chat.js、live2d/avatar.js
├── desktop/                # 桌面端宿主与打包工具（launcher.c/rc、desktop_window.py、patch_tool.py）
├── patches/                # 存档清单、源码快照与增量更新补丁包
│   ├── manifests/          # 各版本文件 SHA-256 清单
│   ├── archives/           # 各版本源码快照 zip
│   ├── latest.json         # 当前最新存档版本指针
│   └── README.md           # 补丁工作流说明
├── live2d/                 # Live2D 模型与动作资源
├── models/                 # 基础模型 / DACVAE 解码器
├── outputs/                # 微调输出与参考音频
├── tools/                  # 训练、评测、TUI 启动等辅助脚本
├── PET_VOICE.md            # 语音服务技术文档
├── IRODORI_V5_SETUP.md     # Irodori v5 环境说明
└── DATASET_HANDOFF_CN.md   # 数据集说明
```

---

## 资源占用参考（KonDream-Lite）

- **本地磁盘占用（静态）**：约 **`3.77 GB`（3,862.4 MB）**
  - BF16 压缩语音模型（`app/outputs/`）：`2,271.0 MB`（58.8%）
  - Rust CUDA 推理库（`app/pet_voice/rust_runtime/`）：`496.8 MB`（12.9%）
  - DACVAE 解码器（`app/models/`）：`416.2 MB`（10.8%）
  - CPU 备选引擎依赖（`.petcpu/` + `Irodori-TTS/`）：`561.3 MB`（14.6%）
  - 软件本体（`runtime/` + `live2d/` + `web/` + 启动器与代码）：约 `117 MB`（3.0%）
  - *注：Rust CUDA 模式运行期间会临时展开 `model.safetensors`（约 `4.42 GB`），退出后自动删除。*
- **运行内存（Rust CUDA 模式实测）**：物理内存工作集约 **`1.35 GB`**（其中 `irodori.exe` 897 MB、`msedgewebview2.exe` 393 MB、`KonDream.exe` 88 MB）；显存占用约 **`2.2–2.3 GiB`**。

---

## 存档与补丁打包命令

使用 [patch_tool.py](file:///d:/work/语音训练/desktop/patch_tool.py) 管理版本存档与增量补丁：

```powershell
# 查看自上次存档以来的改动
KonDream-Lite\runtime\python.exe -E -s -B -X utf8 desktop\patch_tool.py status

# 生成增量补丁（内置 README.txt、校验与一键应用脚本）并自动存档新版本
KonDream-Lite\runtime\python.exe -E -s -B -X utf8 desktop\patch_tool.py build --to v0.0.4 --note "更新说明"

# 仅创建存档（不生成补丁）
KonDream-Lite\runtime\python.exe -E -s -B -X utf8 desktop\patch_tool.py snapshot --version v0.0.4 --note "备注"
```

---

## 说明与致谢
- 本项目使用 **Windows DPAPI** 保护本地 API Key，**不会**将密钥写入软件目录或前端 `localStorage`。
- 请确保本地已安装 **Microsoft Edge WebView2 Runtime**（Windows 10/11 通常已内置）及支持 CUDA 的 NVIDIA 显卡驱动（或切换至 CPU INT8 模式运行）。
- 本项目仅限个人学习、研究与非商业交流使用。

## 开发交接与版本历史

- 新会话交接摘要见 项目交接.md。每次重要工作后记录日期、改动、测试结果和待办。
- 项目源码由根目录 Git 管理，使用 git log --oneline -10 查看版本。模型、数据集、密钥和发行包按 .gitignore 规则留在本地。
- Irodori-TTS/ 是独立嵌套仓库，由其自身 Git 管理。
- 维护约定见 [AGENTS.md](AGENTS.md)，长任务按阶段记录，便于从其他对话接续。
