# Local voice on Linux (Vulkan)

Voice Studio and voice replies run on Linux through the Vulkan build of the Irodori engine. The desktop pet window is still Windows-only.

1. Create a Python 3.12 environment in the repository root:

   ```bash
   python3.12 -m venv .petservice
   .petservice/bin/python -m pip install fastapi uvicorn websockets httpx numpy psutil rich lingua-language-detector==2.1.1 wordfreq==3.1.1 lemminflect==0.2.3
   ```

2. Copy `app/models/`, `app/outputs/` and `app/live2d/` from the full v1.2.0 package into the repository root as `models/`, `outputs/` and `live2d/`. Use a separate copy: the following command restores Mio and Sora from Fubuki’s compact weights, verifies each result and removes the corresponding `compact.delta` on success. No Windows executable is needed:
   ```bash
   .petservice/bin/python -c "from pet_voice.compact_model import restore_portable_weights; restore_portable_weights()"
   ```
3. Download `irodori-vulkan-linux-x86_64.7z` from [Irodori-Rust v0.2.0](https://github.com/HELPMEEADICE/Irodori-Rust/releases/tag/v0.2.0), put `irodori` in `pet_voice/rust_runtime/bin/` and run `chmod +x pet_voice/rust_runtime/bin/irodori`.
4. Start the server:

   ```bash
   .petservice/bin/python -m pet_voice.server --chat --open
   ```

The first GPU with at least 6000 MiB is used, or the largest one if none has that much. These environment variables override the defaults:

| Variable | Linux default | Purpose |
| --- | --- | --- |
| `IRODORI_BACKEND` | `vulkan` | `vulkan`, `cuda` or `auto`; CUDA needs a CUDA build of the engine with its shared libraries |
| `IRODORI_DEVICE` | chosen by memory | GPU number, as listed by `irodori --backend vulkan devices` |
| `IRODORI_DECODER_MATH` | `auto` | Decoder precision |
| `IRODORI_BUDGET_MIB` | not set | GPU memory limit in MiB |

A 4 GB NVIDIA card (RTX 3050 Laptop) worked with about 3 GB free, but ran out of memory with other apps using the GPU. To use a card like that, set `IRODORI_DEVICE` to its number.
