# AI-Audio-Studio (SFXForge)

**SFXForge** 是一套面向游戏音效制作的 **“一切皆插件（Everything-is-a-Plugin）”纯 Python 轻量级 DAW 引擎 + AI 音效师闭环工作流**。底层同时原生支持 **CLI、MCP Server 与 REAPER 风格本地 Web Studio GUI**，AI Agent 与人类音效师共享同一份纯文本 `.sfxproj.json` 工程格式与动态插件注册表。

> 本仓库仅包含**工具本体、内置/可扩展插件架构、资源自动下载器与可分发 Agent Skill**；不包含具体成品音效、工程文件、下载的音效库、乐器声库或模型权重——所有外部资源均在安装时按需自动拉取。

---

## 核心特性

- **四大统一音源支柱（可自由分轨混编）**：
  1. **直接检索（免费可商用 CC0 声库 + Freesound API v2）**：一条命令自动下载并索引 8 个 CC0 开源资产包（~578 条实录），支持绑定个人 Freesound 账号在线检索/拉取 650,000+ 实录（默认过滤 CC0 可商用）并转码为 48kHz/24-bit WAV 沉淀到本地；
  2. **物理建模与程序合成**：内置风声、钢刃模态共振、弓弦 Karplus-Strong、黑火药火枪、奥术/圣光、次低频冲击、裂纹噪声，以及钢刃摩擦、高速破空箭啸、箭杆颤动等可扩展合成器；
  3. **MIDI 与开源乐器声库（`.sf2`）**：内置零 DLL 依赖的 `midi_instrument` 插件（`tinysoundfont` + `mido`），一键同步 MIT 协议 `MuseScore_General.sf2`（大钢琴、马林巴、钢片琴、钟琴、八音盒、竖琴、定音鼓、弦乐、合唱等 128 种 GM 乐器）；
  4. **本地 GPU 生成模型（可选）**：支持 NVIDIA RTX 50 系（自动匹配 PyTorch `cu128`）与 RTX 30/40 系（自动匹配 `cu124`）按需懒加载 `TangoFlux` / `Stable Audio Open`，内置磁盘缓存与自动显存释放。
- **一切皆插件，边用边扩展**：Source / Effect / Analyzer / Exporter 全部由 `PluginRegistry` 动态扫描加载；运行 `sfxforge plugin scaffold` 在 `plugins/` 新增插件，CLI/MCP/GUI 自动识别并生成参数滑块，GUI 支持一键热重载。
- **双模听觉闭环**：每次渲染自动输出 **ITU-R BS.1770 LUFS / True Peak dBTP / 7段频谱 / 瞬态对齐** 客观遥测 + **波形/频谱图 PNG** + **多变体 Audition Reel 连播带**，供多模态大模型听觉评审并输出结构化 JSON Patch 自动迭代。
- **人类随时接管（REAPER 风格本地 Web Studio GUI）**：纯 Python 标准库服务 + HTML5 Canvas 多轨波形时间轴 + WebAudio 试听 + Auto-Sync 自动热同步 AI 的 CLI 修改。

---

## 快速安装

### 方式一：一键自动安装脚本（推荐）

**Windows (PowerShell)**：
```powershell
git clone https://github.com/V-sion-V/AI-Audio-Studio.git
cd AI-Audio-Studio

# 仅安装核心引擎 + 免费 CC0 音效库 + MIT 开源 SoundFont（约 1 分钟，CPU/GPU 通用）
powershell -ExecutionPolicy Bypass -File .agents\skills\sfxforge\scripts\bootstrap.ps1

# 如本机有 NVIDIA 独立显卡（推荐 >= 8-10GB 显存，如 RTX 3080/4070+/5080）并希望启用本地 GPU 生成模型：
powershell -ExecutionPolicy Bypass -File .agents\skills\sfxforge\scripts\bootstrap.ps1 -WithLocalAI
```

**Linux / macOS**：
```bash
git clone https://github.com/V-sion-V/AI-Audio-Studio.git
cd AI-Audio-Studio
bash .agents/skills/sfxforge/scripts/bootstrap.sh
# 启用本地 GPU 生成模型：SFXFORGE_WITH_LOCAL_AI=1 bash .agents/skills/sfxforge/scripts/bootstrap.sh
```

### 方式二：作为 Agent Skill 安装与跨机分发

本仓库内置标准 Agent Skill：`.agents/skills/sfxforge/SKILL.md`。  
在任意新电脑上，将 `.agents/skills/sfxforge/` 目录放入工作区或全局 Skill 目录后，直接对 Agent 说 **“安装并部署 sfxforge skill”**，Agent 会自动：
1. 探测硬件并询问是否部署本地 GPU 模型（说明显存/磁盘要求与优势）；
2. 询问是否绑定 Freesound 账号（说明 30 秒申请与接入步骤）；
3. 自动拉取本仓库工具、下载 CC0 音效库与 MIT SoundFont、运行 `sfxforge doctor` 自检并输出使用指南。

---

## 常用 CLI 命令

```powershell
# 环境与资源自检
.venv\Scripts\sfxforge.exe doctor

# 1. 资源按需下载（均不随 git 仓库分发）
.venv\Scripts\sfxforge.exe library sync-free                  # 下载并索引 8 套免费商用 CC0 音效包
.venv\Scripts\sfxforge.exe soundfont sync                     # 下载 MIT 协议 MuseScore_General.sf2 乐器声库
.venv\Scripts\sfxforge.exe library freesound-auth <API_KEY>   # 可选：绑定 Freesound API v2 Key（本地忽略存储）
.venv\Scripts\sfxforge.exe library freesound-search "sword"   # 在线检索 Freesound CC0 音效
.venv\Scripts\sfxforge.exe library freesound-pull <SOUND_ID>  # 拉取并转 48kHz/24bit WAV 入本地库

# 2. 插件管理与动态扩展
.venv\Scripts\sfxforge.exe plugin list
.venv\Scripts\sfxforge.exe plugin schema source midi_instrument
.venv\Scripts\sfxforge.exe plugin scaffold source my_custom_synth -d "Custom generator"

# 3. 工程创建、渲染、质检、Patch 迭代与 GUI
.venv\Scripts\sfxforge.exe project init projects\my_sfx.sfxproj.json --asset-id UI_Demo --spatial 2d_stereo
.venv\Scripts\sfxforge.exe render projects\my_sfx.sfxproj.json -o outputs\my_sfx --variations 4 --report --reel
.venv\Scripts\sfxforge.exe patch projects\my_sfx.sfxproj.json patch.json
.venv\Scripts\sfxforge.exe gui projects\my_sfx.sfxproj.json

# 4. 启动 MCP Server（stdio JSON-RPC 2.0）
.venv\Scripts\sfxforge.exe mcp
```

## 开源协议

工具本体采用 [MIT License](./LICENSE)。通过下载脚本按需获取的第三方 CC0 音效包（CC0-1.0）与开源 SoundFont（MIT）均保留其原始许可与自动生成的 `CREDITS.md` 溯源记录。
