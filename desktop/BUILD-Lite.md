# KonDream Lite 构建记录

Windows x64 便携包采用 Rust 启动器与 Rust/CUDA 语音引擎，附带 Python 3.12、CPU 推理组件、本地 Web 服务和 Live2D。普通使用请从 dist/KonDream-Lite 运行 KonDream.exe。不要独立运行包内的 server.py，启动器会设置模型目录和展开程序。

从项目根目录构建新目录，需准备当前工程的 .petservice、同级语音训练_GPU备用、项目合并模型、Python 3.12、Rust 的 x86_64-pc-windows-gnu 工具链及 MinGW。请先将已有 Lite 目录和同名压缩包另存，避免混入旧文件。使用以下顺序。

1. 运行 .petservice\Scripts\python.exe desktop\compact_weights.py。该脚本只适用于本项目 3000 步模型，保留原始头与末尾 INT8 表。模型布局变化时需一并更新 Rust 展开器及测试。
2. 运行 python desktop\package.py。检查 app、runtime 和说明文件。CPU 直接读 compact.safetensors，Rust 服务加载前通过启动器的 --expand 转成兼容格式。
3. 在英文临时路径内用 rustc --edition=2021 -C opt-level=3 -C strip=symbols -C panic=abort main.rs -o KonDream.exe 编译 desktop/main.rs，把生成文件复制到 dist/KonDream-Lite。
4. 运行 KonDream.exe --check，等待退出码 0，确认 check.txt 同时含有 rust WAV 和 cpu WAV。检查程序退出后模型目录不再有 model.safetensors 和 KonDream.partial。异常中止如有遗留，先关闭所有 Lite 实例，再将这两个临时文件移出 Lite 模型目录。请勿移除 compact.safetensors、header.bin 或项目原始权重。
5. 运行 python desktop\archive.py 生成 ZIP 并检验 CRC。另用 Get-FileHash 生成 SHA-256 校验值。
