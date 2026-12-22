# Lumine 2 × `llama-server`（GGUF）× 安卓投屏实战指南

本目录提供一套**零硬编码路径、跨机器可复用**的脚本与适配代理，用于在 Windows 上通过 **量化版 GGUF（`llama-server`）+ `scrcpy` / `QtScrcpy`（ADB 投屏）** 运行 Lumine 2 游玩安卓游戏（内置以《崩坏：星穹铁道》为例）。

> 换新电脑使用时，只需克隆本仓库、下载 GGUF 模型权重、安装 Conda 环境，即可直接复用本目录下的所有脚本。

---

## 一、架构与组件说明

```text
安卓真机/平板（ADB）
    │  scrcpy / QtScrcpy 低延迟投屏 + 键鼠控制
    ▼
Lumine2/client（画面抓取 5 Hz + 系统级键鼠注入 30 Hz）
    │  HTTP (SASH 协议，默认 127.0.0.1:18882)
    ▼
android/llama_sash_proxy.py（SASH 适配代理：/health、/reset、锯齿上下文、强制思考）
    │  HTTP (OpenAI 多模态接口，默认 127.0.0.1:18881)
    ▼
llama-server.exe（加载 Lumine2 GGUF + mmproj 视觉编码器）
```

### 目录文件一览

| 文件 | 作用 |
|---|---|
| `llama_sash_proxy.py` | 轻量级 SASH 适配代理（纯 Python 标准库，零外部依赖），解决官方 `client` 与 `llama-server` 之间的 `/health` 校验、无状态历史、`image_url` 格式与 `<think>` 标签兼容问题 |
| `_resolve_python.ps1` | 公共 Python 查找器：自动定位名为 `lumine2` 的 Conda 环境（或 `$env:LUMINE2_PYTHON` / `client\.venv`），不含任何绝对路径 |
| `start_llama_server.ps1` | 通用 PowerShell 版 `llama-server` 启动脚本（自动扫描目录内的主模型与 `mmproj` GGUF） |
| `start_llama_server.bat` | 通用 Windows CMD 批处理版 `llama-server` 启动模板 |
| `start_proxy.ps1` | 一键启动本地 SASH 适配代理（默认监听 `127.0.0.1:18882`） |
| `start_scrcpy.ps1` | 一键启动 `scrcpy` 投屏窗口 |
| `start_client_hsr.ps1` | 一键启动 `Lumine2/client` 接管投屏窗口 |

---

## 二、新电脑首次安装（一次性准备）

### 1. 准备基础工具
确保以下工具已安装并加入系统 `PATH`：
- **Conda / Miniforge**（推荐）
- **`llama.cpp`（含 `llama-server.exe`，CUDA 版）**
- **`adb` 与 `scrcpy`**（若使用键鼠映射方案，可安装 **QtScrcpy**）

### 2. 下载 GGUF 模型权重与视觉编码器
从 Hugging Face 下载量化权重及对应的 `mmproj`（例如 `AtomicChat/Lumine2-GGUF` 中的 `Lumine2-AD-Q4_K_M.gguf` 与 `mmproj-Lumine2.gguf`）：

```powershell
# 推荐直接放到仓库内的 models\Lumine2-GGUF\ 目录（脚本会自动发现）
hf download AtomicChat/Lumine2-GGUF Lumine2-AD-Q4_K_M.gguf mmproj-Lumine2.gguf --local-dir .\models\Lumine2-GGUF
```

如果权重放在其他盘符或目录，启动时设置环境变量 `LUMINE2_GGUF_DIR` 或传入 `-ModelDir` 即可，无需修改脚本。

### 3. 创建独立 Conda 虚拟环境并安装 Client
在仓库根目录 `Lumine2\` 下执行：

```powershell
conda create -n lumine2 python=3.13 -y
conda activate lumine2
pip install -e .\client
```

*(若电脑装了 `uv`，也可用 `uv pip install --python (where.exe python) -e .\client` 加速安装。)*

### 4. 检查 Windows 鼠标与显示设置（极其重要！）
为了防止鼠标在游戏 GUI 中甩过头或乱飘，请务必确认：
1. **关闭 Windows「增强指针精度」**：*设置 → 蓝牙和其他设备 → 鼠标 → 增强指针精度 → 关*（**必须关闭**）。
2. **鼠标指针灵敏度保持默认**（Windows 默认值 `10`）。
3. **投屏窗口物理宽度尽量对齐 1920 px**：Lumine 2 输出的相对鼠标位移 `(dx, dy)` 是按 1920 物理像素宽训练的。在 4K（200% 缩放）显示器上，可用 `start_scrcpy.ps1` 默认的 `-WindowWidth 1920 -WindowHeight 1280`（如超出屏幕可尝试 `960x640`）。

---

## 三、四步顺序启动流程

以下命令均在 `Lumine2\android\` 目录下执行（脚本内部自动定位 Conda `lumine2` 环境，**无需手动 `conda activate`**）：

### 第 1 步：启动 `llama-server`（端口 `18881`）
```powershell
cd .\android

# 方式 A：权重放在 Lumine2\models\Lumine2-GGUF\ 时直接运行
.\start_llama_server.ps1

# 方式 B：权重在其他目录时传入 -ModelDir（或先设置 $env:LUMINE2_GGUF_DIR）
.\start_llama_server.ps1 -ModelDir "D:\Models\Lumine2-GGUF" -ContextSize 65536 -Port 18881
```
> **关键参数说明**（脚本已默认内置）：
> - `--special`：保留 `<|thought_start|>`、`<|action_start|>`、`<|action_sep|>`、`<|action_end|>` 特殊 token；
> - `--reasoning-format none`：关闭 `llama-server` 对 Qwen3.5 的内置 `<think>` 解析器，避免将动作塞进 `reasoning_content`；
> - `-ngl all -ctk q8_0 -ctv q8_0 --flash-attn on`：全层 GPU 卸载 + Q8 KV 缓存 + FlashAttention。

### 第 2 步：启动本地 SASH 适配代理（端口 `18882`）
新开一个 PowerShell 终端：
```powershell
cd .\android
.\start_proxy.ps1
```
- 如需更换端口或上游地址：`.\start_proxy.ps1 -Port 19882 -Upstream http://127.0.0.1:18881`
- 如需关闭思考、只跑纯动作测试：`.\start_proxy.ps1 --no-reasoning`

### 第 3 步：连接安卓设备并启动投屏
确保手机/平板已开启 USB 调试并在前台打开游戏，新开一个终端：
```powershell
cd .\android
.\start_scrcpy.ps1
```
- 多台设备时指定序列号：`.\start_scrcpy.ps1 -Serial <设备ID>`
- 若使用 **QtScrcpy**，直接打开 QtScrcpy 并启动投屏与键位映射即可，跳过本步。

### 第 4 步：启动 Lumine 2 Client 接管游戏
新开一个终端：
```powershell
cd .\android
.\start_client_hsr.ps1 -Instruction "点击屏幕上的目标按钮，推进当前主线任务与战斗"
```
- 5 秒倒计时内切到投屏窗口即可开始接管；
- **随时急停**：按全局热键 **`Ctrl+F12`** 或在终端按 **`Ctrl+C`**；
- **人工临时接管**：已默认开启 `--user-mouse-pause-ms 750`，你只要晃动物理鼠标，AI 会自动暂停 750 ms。

#### 切换到 QtScrcpy 或其他游戏
只需改 `-ProcessName` 和 `-Game` 参数，无需改脚本：
```powershell
.\start_client_hsr.ps1 -ProcessName "QtScrcpy.exe" -Game "honkai_star_rail_cn" -Instruction "推进主线剧情"
```

---

## 四、常见问题与本分支已修复项

1. **已修复 Windows 抓屏边框报错**：上游 `client/lumine2_client/env/windows_desktop.py` 在部分 Windows 版本上因 `draw_border=False` 抛出 `Toggling the capture border is not supported`，本分支已修复为在 `start_free_threaded()` 阶段自动回退。
2. **模型一直输出 `0 0 0` 或延迟飙升到数秒**：
   - 确认 `llama-server` 启动参数包含 `--special --reasoning-format none`；
   - 代理层已默认启用 `chat_template_kwargs: {"enable_thinking": false}`、首步/周期强制思考与真锯齿重置（防止滑窗打穿 `llama-server` 的 prefix KV 缓存）。
3. **如何进一步提速**：
   - `start_client_hsr.ps1` 已默认传入 `-FrameSize "960x540"`（比 720p 减少约 40% 视觉 token）；
   - 若显存 ≥ 16 GB（RTX 40/50 系）且追求 200 ms 级实时延迟，可直接下载原版 safetensors 权重并运行仓库自带的 [server/install.ps1](../server/install.ps1) + [server/start.ps1](../server/start.ps1) 原生 SASH 引擎。
