# 音栖 · 桌宠日语语音服务

## 当前推理引擎与项目交接（2026-12-17）

主入口使用 .petservice 和 pet_voice/rust_runtime/bin/irodori.exe。已接入用户提供的 irodori-both-windows-x86_64.7z，项目方确认其为 [Irodori RSVK](https://github.com/HELPMEEADICE/Irodori-RSVK-TTS-v5-Small) 优化版。包支持 CUDA 和 Vulkan，桌宠沿用 CUDA、BF16、FP32 解码，日常默认 16 步。引擎标识采用当前 EXE 哈希前缀 e859260f8957，具体提交未独立核实。保留项目 config.yaml，docs/config.yaml 仅为发行包示例。

历史对话中的日语长句评估曾推荐 1000 步。本次沿用实际部署的 outputs/fubuki_rust_lora_3000_merged 和 reference_003_reconstructed.wav，未切换音色。CPU 和 Python GPU 备用入口独立。本文后面的 PyTorch、CUDA Graph、核显与旧测速描述属于历史实现，不代表当前主引擎。

验收使用「あさくらつき、また会えたね！」与种子 3000。暂存和安装后的新引擎输出 WAV 哈希相同。安装后单次热合成 245.61 ms，音频 2.80 秒，48 kHz 单声道。未比较新旧引擎的加速倍数。原运行目录备份在 outputs/irodori_update_1217/previous，同级 engine.py、PET_VOICE.md 是更新前副本。回退前先停止服务，保留现版本副本，再恢复旧运行目录及适配器。

## 当前语音设置（2026-12-18）

聊天框的设置和语音台均可选择 Rust（CUDA）或 CPU（INT8），采样仅允许 16、24、40 步，默认 16 步。偏好按网页端口保存在本机。聊天在下次朗读时切换，语音台选择后直接切换。切换会先释放当前服务的旧模型，需等待新引擎预热。CPU 依赖项目旁的语音训练_GPU备用目录。旧测试中的档位仅供历史对照。

## 项目快捷入口

- [启动桌宠聊天.cmd](启动桌宠聊天.cmd) 直接打开主聊天。
- [启动语音TUI.cmd](启动语音TUI.cmd) 打开 Rust 原生监控。
- [桌宠管理.cmd](桌宠管理.cmd) 集中管理启动、监控和停止。输入编号后按回车，0 只退出菜单。
  - 1 主聊天，2 语音台，3 CPU 聊天，4 GPU 备用聊天，5 GPU 备用语音台。
  - 6 Rust 原生监控，7 详细合成进度。
  - A 停止主服务，B 停止 CPU 服务，C 停止 GPU 备用服务。

命令行示例：`& .\桌宠管理.cmd cpu --threads 12`。使用 `& .\桌宠管理.cmd --help` 查看其他子命令。自定义端口需要在停止时传入相同的 --port。

## 文字聊天

双击 [启动桌宠聊天.cmd](启动桌宠聊天.cmd) 打开 [聊天框](http://127.0.0.1:8876/)。默认由 Rust/CUDA 引擎提供语音；仅聊天时无需加载本地语音模型。Rust 桌面服务使用轻量 `.petservice` Python 环境，不加载 PyTorch。设置里填写 DeepSeek API Key，或在启动服务前设置环境变量 DEEPSEEK_API_KEY。输入的密钥仅在本页使用。默认 deepseek-flash，可选 deepseek-v4-pro。点击发送才会将当前文字和最近最多六轮对话发送到 DeepSeek，可能产生费用。刷新会清空对话。默认启用“中文回复 · 同步播放日语语音”。发送后等待完整日语回复合成并解码，再同时展示中文回复和播放日语语音。等待时点“仅看文字”可跳过本轮语音。合成失败会显示文字并允许重试。取消勾选则直接显示中文。刷新页面前请确认已保管好临时密钥。无需麦克风。

## Live2D 桌宠

普通聊天和 CPU 加速聊天都在首页显示模型。若旧服务仍在运行，请用对应的停止脚本退出后再启动。首次打开可直接点欢迎语下方的“日语朗读”测试口型，不需要聊天密钥，首次合成会加载本机语音引擎。模型左下角可切换四套服装及全身、半身视图。窄屏下模型在对话框上方。

- 项目从 `live2d/models/*/*.model3.json` 动态生成服装列表，读取模型目录中的贴图和物理配置，共用 `live2d/expressions` 与 `live2d/motions`。浏览器需支持 WebGL。若无法显示模型，仍可继续聊天和朗读。
- `pet_voice/web/live2d/avatar.js` 根据中文回复的关键词、标点和表情符号选择动作与表情。只看文字也会有动作，朗读时按每段音频的播放时间插值读取后端 50 Hz 音量包络，通过 `ParamMouthOpenY` 控制开合。没有逐音素的元音口型区分。
- 渲染依赖已放在 `pet_voice/web/live2d/`，不需要联网下载。使用 `pixi.js` 与 `@pixi/unsafe-eval` 6.5.10（后者用于兼容禁止动态 JS 求值的页面）、`pixi-live2d-display` 0.4.0 的 Cubism 4 构建，以及来自 `@hazart-pkg/live2d-core` 1.0.1 的 Cubism Core 5.0.0。许可说明见同目录的 `*-LICENSE.txt`。
- 服务运行时可用 `node pet_voice/verify_live2d.cjs 8876` 回归测试。需要 Node、Playwright 和 Edge。测试会模拟聊天回复，使用真实本机语音合成并替换当前语音任务。

## 只读语音 TUI

双击 [桌宠管理.cmd](桌宠管理.cmd) 选择 6（启动语音TUI） 可启动中文终端监控界面。脚本会自动启动或复用桌宠语音服务，等待 Rust/CUDA 引擎就绪，并将 TUI 连接到该引擎，不会额外加载第二份模型。TUI 可查看设备、队列、任务历史和速度统计；退出 TUI 不会关闭桌宠语音服务。监控程序位于 `pet_voice/rust_runtime/bin/irodori-monitor.exe`，启动逻辑见 `tools/start_voice_tui.py`。新启动服务的日志在 `outputs/voice_tui_service.log`。

## 当前采样档位（2026-12-17）

Rust 主入口、预热、快听缓存与未指定步数的请求统一使用 16 步，LoRA 保持 3000 步合并版本。聊天设置和语音台可手动选择 24 步保守档、8 步快速预览；展开“高级采样设置”并勾选后，可选择 12 / 20 / 30 / 40 步。聊天默认跟随服务，CPU 加速仍为 12 步，GPU 备用仍为 24 步。采样选择保存在当前浏览器，聊天和语音台共享；选择“跟随服务默认”可恢复自动选择。不会自动重跑或切换步数。

16 步的依据是已有小样本速度与转写对比，听感仍需自行试听，不能据此断言与 24 步音质相同。历史测试章节中的 24 步记录保留为当时配置。

## 开始试听

1. 双击 [桌宠管理.cmd](桌宠管理.cmd) 选择 2（启动桌宠语音）。在 [本机语音台](http://127.0.0.1:8876/studio) 等到“引擎就绪”。如果已经启动，脚本会复用原服务。
2. 点“生成并播放”或按 Ctrl + Enter。首轮建议用页面默认台词、自然语气、16 步，种子填 3001。勾选“模拟 AI 分段输入”可以测试边输入边播放。按 Esc 或“打断”立即停止并清空待播音频。
3. 右侧每句可单独播放或下载。生成完成后点“导出完整 WAV”获取连播。点击“快听”会直接播一条预热问候，使用自然语气和默认步数。**新一轮会替换网页上的上一轮录音**，重要音频请先下载。
4. 关闭网页后模型仍然运行。双击 [桌宠管理.cmd](桌宠管理.cmd) 选择 A（停止桌宠语音） 退出服务并释放显存，或在启动窗口按 Ctrl + C。服务没有添加到开机启动。

[推荐连播，8.52 秒](outputs/voice_bench/demo.wav) · [网页导出测试](outputs/voice_bench/conversation.wav) · [离线对照试听](outputs/voice_bench/试听对照.html) · [完整批次表](outputs/voice_bench/results.csv) · [接口复测记录](outputs/voice_bench/live.json)

推荐连播采用 3001、3002、3003 三个种子。整段 Whisper 转写经归一化与目标一致。网页导出测试从种子 3000 开始，三句的波形数据与逐句输出按顺序拼接完全一致，但整段识别把名字写成了「朝暮ら月」。单句与整段识别可能不同。

离线对照页可以直接用浏览器打开，需要与同目录下的四个测试子目录放在一起。选择一句话和种子，先比较 40 步原配置、40 步加速、24 步加速。勾选“加入常规推理”可听未使用 CUDA Graph 的合并模型。个别组合只测试了三种种子。R1 至 R4 对应 3000 至 3003。

## 本次实测

测试环境为 RTX 5060 Laptop GPU 8 GB、PyTorch 2.10.0+cu128、Irodori-TTS v5 Small、DACVAE FP32、固定参考 `datasets/fubuki_round1/latents/003.pt` 和 `outputs/fubuki_round6/checkpoint_0003000`。基础模型与 LoRA 训练文件保持原样。启动时只在内存中合并权重，缓存参考张量并预热。基础模型在服务内使用 BF16。语音服务仅本机 127.0.0.1 可连接，合成过程不上传台词或音频。云端聊天另见上文。当前机器缺少可选的 SilentCipher 模型，实际输出无水印。

测试句「あさくらつき、また会えたね！」生成 2.88 秒语音。下表为预热后从合成到内存 WAV 的耗时中位数，排除服务启动、网络、磁盘写入、播放和上游对话。原配置同样复用模型和固定参考缓存，便于隔离推理加速效果。

| 模型与采样 | 候选数 | 重复次数 | 中位耗时 |
|---|---:|---:|---:|
| 原 FP32、动态 LoRA、40 步 | 3 | 4 | 2315 ms |
| 原 FP32、动态 LoRA、40 步 | 1 | 4 | 1307 ms |
| BF16、合并 LoRA、常规 40 步 | 1 | 4 | 1011 ms |
| BF16、合并 LoRA、图加速 40 步 | 1 | 4 | 584 ms |
| **图加速 24 步（默认）** | **1** | **4** | **427 ms** |
| 图加速 20 步 | 1 | 4 | 405 ms |
| 图加速 16 步 | 1 | 4 | 348 ms |
| 图加速 12 步 | 1 | 4 | 316 ms |

同为单候选时，保持 40 步约快 2.24 倍，默认 24 步约快 3.06 倍。24 步的实时率约为 0.148，即合成一秒该句音频需约 0.15 秒。不能由此推算任意文本的响应时间。

- 一共 334 个定时请求、468 条候选 WAV。包含 original 8、matrix 126、express 80、graphs 120 个请求。不同配置分开运行，每组内随机交错步数、句子与候选数。CSV 每行是一次请求，列出第一条候选文件，完整列表和各阶段耗时见各目录的 timings.jsonl。
- 加速组覆盖 6 句、5 档、4 个种子。短句图只用于不超过 96 个潜帧和 32 个文本 token 且匹配预热形状的情况。更长的文本走常规推理，不截断。5.8 秒长句在 24 步下约需 798 ms。图缓存数量上限为 3。图加速、BF16 和动态 LoRA 的波形可能不同。
- 24 步下，Whisper medium 离线日语转写经归一化后有 20/24 与目标一致。另 4 条为「おはよー」「ねー」「のー」等长音差异。20 步也有 20/24 一致。12 步有「パン屋」转为「ファン屋」，16 和 40 步有「だから」转为「だったら」。这些差异也可能来自识别器。选择 24 步给语调保留余量，尚无证据表明 24 步音质优于 20 步。请试听人名、长尾音和情绪，转写检查无法评定音色相似度。
- 本机服务启动实测约 26～43 秒。预热后 PyTorch 已分配约 3139 MiB，系统监控还会计入显存池和驱动。长时间闲置后观察过一次首句 4.84 秒，下一句 0.43 秒。服务不会在空闲时持续跑 GPU 来维持热度。
- 最后一轮本机 HTTP 单句 6 次热请求中位数约 393 ms，三条预热问候中的「おはよう！」缓存命中约 1.3 ms。服务端在一次采样中途收到删除请求到客户端收到 interrupted 耗时约 16 ms，替换和断连也经过测试。这些是本机测试值，不包含音响延迟、ASR 或语言模型时间。
- 试听页显示的“首段就绪”包含请求传输、等待文字、浏览器解码等环节。“合成用时”累加各句生成耗时，不包括缓存音频的预热成本。

## 桌宠接入

这个版本实现语音合成、分句、播放队列、打断和口型数据。没有开启麦克风，未接入语音识别或 Live2D 渲染器。Whisper 只用于离线复核。“模拟 AI 分段输入”将已有文字分批发送。语音是按句送达，每个音频事件包含一段完整 WAV。

### 单句 HTTP

PowerShell 7 中从项目根目录运行下例。输出文件路径可自行替换。

```powershell
$body = @{text='あさくらつき、また会えたね！'; emotion='neutral'; steps=24; seed=3000} | ConvertTo-Json
Invoke-WebRequest -Uri 'http://127.0.0.1:8876/v1/speech' -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body)) -OutFile '.\outputs\pet-sample.wav'
```

输入日语纯文本，单次最多 80 字。可用语气为 neutral、happy、gentle、playful、surprised。采样步数支持 8、12、16、20、24、30、40。种子留空通常为随机，固定种子时第 i 句用 seed + i，i 从 0 开始。默认自然语气、24 步、未指定种子时，精确匹配的「おはよう！」「おかえり！」「ありがとう！」使用内存缓存。GET /health 返回模型状态、预热耗时、设备、当前采样进度等。

### WebSocket

连接 `ws://127.0.0.1:8876/v1/voice`，每轮新建连接。首帧可以是整句，或先发含 `final:false` 的配置，再追加增量文字。每行代表一个独立的 JSON 文本帧。

```jsonl
{"emotion":"gentle","steps":24,"seed":3000,"text":"おかえり！","final":false}
{"text":"今日も一日、","final":false}
{"text":"お疲れさま。","final":true}
```

- 客户端同时读取服务端的 started、audio、done / interrupted / error。启动后 15 秒内发送首帧，等待增量输入最长 45 秒。连接在本轮结束时关闭。输入结束默认 final=true。每轮最多 1200 字和 40 个分句。遇到句末、换行、长句逗号或 48 字上限时切分。请给 AI 输出加自然标点。
- 收到 audio 后按 index 顺序播放 `wav_base64`。它是含 WAV 头的 48 kHz 单声道 16 位 PCM。按完整 WebSocket 消息接收，注意客户端默认消息大小限制。其他字段包括 text、emotion、seconds、sample_rate、steps、seed、cached、synthesis_ms、mouth_hz、mouth。
- 用**实际音频播放时钟**驱动 Live2D。按 `floor(当前句已播放秒数 × mouth_hz)` 读取 mouth 对应位置的 0～1 值，在模型支持时写入 `ParamMouthOpenY`。每秒 50 个振幅采样点，属于音量口型，不区分元音。以实际开始播放为准切换表情，音频结束或打断时将嘴闭合。done 表示合成已完成，客户端仍需播完队列。
- 用户开始说话时，客户端立即停止音频源，清空播放队列并使旧轮次回调失效，同时向仍在生成的连接发送 `{"interrupt":true}`。服务会清空待合成文字，在采样回调检查取消标志。已提交的 GPU 运算或解码可能需要短暂收尾。
- 仅支持一个桌宠会话。新请求会替换旧任务。旧连接的中断不会误杀新请求。已送到客户端的音频须由客户端自行停止。

### HTTP 增量接口

1. POST /v1/turns 发送与 WebSocket 首帧相同的参数，取得 id 和 stream。创建后 45 秒内连接返回的 stream 地址。
2. GET /v1/turns/{id}/stream，逐行读取 application/x-ndjson。每轮只能有一个读取方。
3. POST /v1/turns/{id}/text 追加 text、final。不要重复发送累计全文。
4. DELETE /v1/turns/{id} 取消本轮。网页实现见 [app.js](pet_voice/web/app.js)。

## 维护与复测

日常使用 [桌宠管理.cmd](桌宠管理.cmd) 选择 2（启动桌宠语音） 启动 Rust/CUDA 版，轻量服务环境位于 `.petservice`，不导入 PyTorch。若该环境缺失，使用仓库 Python 3.12 运行 `python -m venv .petservice`，然后按项目维护记录安装服务依赖。默认语音入口不会自动回退到 Python GPU 引擎。

```powershell
$env:UV_CACHE_DIR = "$PWD\.uv-cache"
uv pip install --python .\.petservice\Scripts\python.exe "fastapi==0.168.1" "httpx==0.29.0" "numpy==2.5.5" "uvicorn==0.58.0" "websockets==17.4"
```

默认 Rust 版使用 CUDA 后端。Python GPU 推理代码、CUDA Python 环境和推理所需模型副本已隔离到项目目录外的 `D:\work\语音训练_GPU备用`；项目内不再保留 GPU 推理模块。需要回退时，先停止 Rust 服务，再运行 [桌宠管理.cmd](桌宠管理.cmd) 选择 5（启动GPU备用语音） 或 [桌宠管理.cmd](桌宠管理.cmd) 选择 4（启动GPU备用聊天），备用服务使用端口 8879；用 [桌宠管理.cmd](桌宠管理.cmd) 选择 C（停止GPU备用语音） 退出。CPU 备用入口也使用该隔离环境。两条路径不会自动互相切换。训练用原始模型、数据和训练环境仍留在项目内。Rust 版可添加 `--no-open`；不要将 `--eager` 误用于 Rust 后端。

```powershell
# 离线单元测试（Rust 轻量服务环境）
.\.petservice\Scripts\python.exe -m unittest pet_voice.test_voice
# Rust 服务启动且无人使用时，测试会生成音频并主动打断测试轮次
.\.petservice\Scripts\python.exe -m pet_voice.verify_live
# 独立测速前停止服务以释放显存，使用新的运行目录名
& .\桌宠管理.cmd stop
.\Irodori-TTS\.venv\Scripts\python.exe -m pet_voice.benchmark new_test --graphs --lines name short long --counts 1 --steps 16 20 24 40 --repeats 4
.\.prepare\Scripts\python.exe -X utf8 -m pet_voice.transcribe new_test
```

复测使用本地权重，不自动联网。测试录音默认保存到 outputs/voice_bench/新目录名。报告生成器 `python -m pet_voice.report` 读取本次四个命名实验。播放器自动化回归脚本为 [verify_player.cjs](pet_voice/verify_player.cjs)，测试环境使用 Node、Playwright 与本机 Edge，正常使用不需要安装这些开发工具。


## CPU 加速模式

双击 [桌宠管理.cmd](桌宠管理.cmd) 选择 3（启动CPU加速聊天） 后打开 http://127.0.0.1:8877/ 。首次合成时加载，聊天默认 16 步。语音台 http://127.0.0.1:8877/studio 保留手动步数选择。停止时双击 [桌宠管理.cmd](桌宠管理.cmd) 选择 B（停止CPU加速聊天）。原版 8876 端口独立。内存有限时建议只开一个服务。CPU 进度窗口用 PowerShell 运行 `& .\桌宠管理.cmd progress --port 8877`。

仅本机语音生成不用 GPU，聊天文字仍需 DeepSeek。使用现有环境，合并 LoRA 后对采样网络中部分线性层做 oneDNN INT8 动态量化，复用与文本无关的时间条件投影，调整 DACVAE 卷积布局并折叠权重归一化。不会修改模型文件。GPU 备用入口保留原 Python/CUDA 推理配置。

[加速前后试听](outputs/voice_bench/cpu_fast/对照试听.html) 和 [测速表](outputs/voice_bench/cpu_fast/results.csv) 使用相同 CPU、参考、候选数和种子。每组 3 次取中位数，前后分批测试，系统负载可能不同。2.88 秒问候句在 12 步的三次记录为 4.88、1.71、1.68 秒。24 步长句有一次 9.74 秒，期间系统可用内存偏低。转写为 Whisper medium 的辅助检查，不代表音色一致。独立复测可在停止服务后使用 Irodori-TTS 的 Python 运行 `-m pet_voice.cpu_trial 新目录名 bench`。


## 轻量版运行说明（2026-12-16）

默认入口使用固定说话人、单候选推理。GPU 默认 16 步，CPU 聊天默认 16 步。GPU 在最后一轮结束约 8 秒后回收闲置显存池。聊天设置中的“释放语音模型”会关闭独立推理进程，保留当前页面对话。下一次朗读需重新加载模型。CPU 版可在项目目录运行 `& .\桌宠管理.cmd cpu --threads 12` 限制线程，切换前请先停止该版本。附加 `--legacy` 可使用原模型路径。CPU 专用包位于 .petcpu，缺失时可运行 `uv pip install --python Irodori-TTS/.venv/Scripts/python.exe --target .petcpu --no-deps --require-hashes -r pet_voice/cpu-windows.txt` 恢复。

[同种子实测对比](outputs/voice_tuning/实测对比.csv) 对比 gpu_ref 与 gpu_direct、cpu_ref 与 cpu_late。每句取三个固定种子。GPU 张量占用约 1598 MiB，回收后保留池约 1992 MiB，后者包含前者。整卡还要计入驱动和其他应用。CPU 推理进程峰值工作集约 4113 MiB。对照使用独立进程分批计时，不代表聊天请求总延迟。






## 2026-12-18 体积清理

已移除三处中断安装的临时缓存、已核对的 Whisper 下载分片和两处解压目录里的重复二进制文件。当前 Rust 运行文件在 pet_voice/rust_runtime/bin，上一版在 .prepare/tui-runtime-rollback。保留训练数据、训练检查点、3000/3500/4000 步合并模型、对照试听和 reference_003_reconstructed.wav。

旧版 round6 的三份试验合并模型改用各自原目录下的 model.irodelta 保存。请保留 models/Irodori-TTS-v5-Small/model.safetensors 原始底模及 .prepare 环境。在项目根目录运行以下命令可按原路径恢复全部三份，需约 13.3 GiB 可用空间，已有文件会跳过。

```powershell
.\.prepare\Scripts\python.exe -X utf8 tools\restore_round6.py restore
```

使用 verify 参数可不落盘校验还原结果。清理前已将三份还原数据流的 SHA-256 与原始文件逐一核对。当前桌宠无需执行恢复。

