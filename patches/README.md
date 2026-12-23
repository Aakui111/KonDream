# KonDream-Lite 存档与增量补丁说明

本目录用于记录 [KonDream-Lite](file:///d:/work/语音训练/KonDream-Lite) 的版本基准存档，并基于 SHA-256 差异生成轻量级更新补丁包。

## 目录结构
- `manifests/<version>.json`：对应版本的便携版文件清单与 SHA-256 校验值（不复制 3.77 GB 大文件）。
- `archives/<version>-source.zip`：对应版本的源代码快照（`desktop/`、`pet_voice/`、`tools/` 及顶层说明文档，排除 `rust_runtime` 与缓存）。
- `latest.json`：指向当前最新存档版本。
- `KonDream-Lite-patch-<from>-to-<to>.zip`：生成的增量补丁包，内含：
  - `payload/`：新增或修改的文件
  - `patch.json`：变更清单与 SHA-256 校验
  - `apply_patch.py` / `应用补丁.cmd`：一键应用补丁脚本

## 常用命令
```powershell
# 查看自上次存档以来的改动
KonDream-Lite\runtime\python.exe -E -s -B -X utf8 desktop\patch_tool.py status

# 生成增量补丁并自动存档新版本
KonDream-Lite\runtime\python.exe -E -s -B -X utf8 desktop\patch_tool.py build --to v0.0.2 --note "更新说明"

# 手动创建存档（不生成补丁）
KonDream-Lite\runtime\python.exe -E -s -B -X utf8 desktop\patch_tool.py snapshot --version v0.0.2 --note "备注"
```

## 应用补丁方法
1. 先完全关闭正在运行的 `KonDream.exe`。
2. 将补丁压缩包解压到 `KonDream-Lite` 目录内（或旁边的同级目录）。
3. 双击运行 `应用补丁.cmd`，脚本会自动校验 SHA-256、覆盖/新增文件、删除已移除文件并记录 `.patch_version`。

## 约定
- 日常开发只同步更新 `KonDream-Lite` 中的变更文件；
- 当用户说「**生成补丁**」时，运行 `patch_tool.py build --to <新版本>` 生成增量补丁包并自动将当前进度存档。
