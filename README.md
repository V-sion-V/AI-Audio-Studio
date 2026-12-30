# AI-Audio-Studio (SFXForge)

**SFXForge** 是一套面向游戏音效制作的 **“一切皆插件（Everything-is-a-Plugin）”纯 Python 轻量级 DAW 引擎 + AI 音效师闭环工作流**。底层同时原生支持 **CLI、MCP Server 与 REAPER 风格本地 Web Studio GUI**，AI Agent 与人类音效师共享同一份 `.sfxproj.json` 工程格式与动态插件注册表。

> **架构约定（洁净分离）**：
> - **工具与共享资源统一集中安装**：默认全部安装在 **`~/FocolVisionTools/AIAudioStudio`**（也可指定任意安装目录），包含软件本体、`.venv`、CC0 声库、MIT SoundFont、Freesound 密钥、全局自定义插件以及本地 GPU 模型权重（`HF_HOME` 强制指向 `<安装目录>/models/huggingface`，绝不污染系统盘 `.cache`）。
> - **用户音效工程与成品 WAV 跟随当前工作区**：你在任意 Unity/Unreal/Godot 游戏项目里使用该 Skill 时，工程与输出音频直接保存在你当前的工作区，而工具、声库与模型自动从安装目录共享复用。
> - **本 Git 仓库仅包含工具本体与下载脚本**，不含任何成品音效、工程文件、下载的模型权重或声库资源。

---

## 核心特性

- **四大统一音源支柱**：
  1. **直接检索**：一键同步 8 套免费商用 CC0 音效包（~578 条实录）+ 绑定个人 **Freesound API v2** 在线检索/拉取 650,000+ 实录（默认过滤 CC0 可商用）并转 48kHz/24-bit WAV 沉淀到本地；
  2. **物理建模与程序合成**：内置风声、钢刃模态共振、弓弦、黑火药火枪、奥术/圣光、次低频冲击、裂纹噪声，以及动态扩展的 `blade_scrape_synth`、`arrow_speed_zip`、`arrow_twang_wobble` 等合成器；
  3. **MIDI 与开源乐器声库（`.sf2`）**：内置零 DLL 依赖的 `midi_instrument`（`tinysoundfont` + `mido`），一键同步 MIT 协议 `MuseScore_General.sf2`（大钢琴、马林巴、钢片琴、钟琴、八音盒、竖琴、定音鼓、弦乐、合唱等 128 种 GM 乐器）；
  4. **本地 GPU 生成模型（可选）**：支持 NVIDIA RTX 50 系（自动装 PyTorch `cu128`）与 RTX 30/40 系（自动装 PyTorch `cu124`）按需懒加载 `TangoFlux` / `Stable Audio Open`，自动磁盘缓存并释放显存。
- **双模听觉闭环**：每次渲染自动输出 **LUFS / True Peak / 7 段频谱 / 瞬态对齐** 客观遥测 + **波形/频谱图 PNG** + **变体连播试听带**，供多模态大模型直接听音审查并输出结构化 JSON Patch 自动迭代。
- **一切皆插件 & 人类随时接管**：在 `plugins/` 随时新增插件即可被 CLI/MCP/GUI 热加载；REAPER 风格本地 Web Studio GUI 支持波形时间轴拖拽、按插件 Schema 自动生成参数滑块、WebAudio 试听与 Auto-Sync 热同步。

---

## 安装流程（人类自助 & AI Agent 引导安装）

> ### 给 AI Agent 的安装引导说明（当新用户让你按本 README 安装时，请务必先询问以下 3 项再执行安装！）
>
> 1. **确认安装目录**：
>    - 默认统一安装到 **`~/FocolVisionTools/AIAudioStudio`**（Windows：`C:\Users\<用户名>\FocolVisionTools\AIAudioStudio`）；
>    - 若用户希望安装到其他盘符/路径（如 `D:\Tools\AIAudioStudio`），通过 `-InstallDir "<路径>"`（或 Linux/macOS 第一参数）指定，软件本体、声库、SoundFont 及模型权重（`HF_HOME`）都会全部收口到该目录下，并**自动改写全局 Skill 中的工具路径链接**。
> 2. **询问是否部署本地 GPU 生成模型（TangoFlux / Stable Audio Open）**：
>    - **先探测本机显卡**（运行 `nvidia-smi`）；
>    - **硬件要求**：推荐 NVIDIA 独立显卡，显存 **>= 8–10 GB**（如 RTX 3080 10GB / RTX 4070+ / RTX 5080 16GB），预留约 **8–12 GB** 磁盘空间（安装脚本会自动将 `HF_HOME` 绑定到 `<安装目录>/models/huggingface`，不占用 C 盘默认缓存；且自动区分 RTX 50 系 `cu128` 与 30/40 系 `cu124`）。若为核显/CPU 机器可跳过，核心引擎 + CC0 声库 + 物理合成器 + 乐器 SoundFont 仍 100% 离线可用，日后随时可补装。
>    - **部署好处**：拥有完全本地、零 API 费用、无网络依赖的 AI 拟音棚（2–5 秒生成奇幻魔法、生物吼叫、复杂环境纹理），支持磁盘缓存与用完自动清显存。
> 3. **询问是否连接 Freesound 账号作为在线扩充声库**：
>    - **连接好处**：本地 CC0 声库约 578 条，接入 Freesound 后瞬间扩展至 **650,000+ 全球实录**；默认严格过滤 **CC0（公有领域可商用免署名）**，支持在线检索并一键拉取转 48kHz/24-bit WAV 沉淀到本地离线复用。
>    - **如何连接（30 秒）**：登录 `https://freesound.org/` -> 访问 `https://freesound.org/apiv2/apply/` 免费申请 API v2 Key -> 复制 **Client secret / API key** -> 安装时传入 `-FreesoundApiKey "<KEY>"` 或安装后执行 `sfxforge library freesound-auth "<KEY>"`（仅保存在本地 `.gitignore` 忽略的 `.sfxforge_secrets.json` 中）。
> 4. **安装完成后，务必向用户展示下方《如何使用 Skill》上手指南！**

---

### 一键自动化安装命令

#### Windows (PowerShell)
```powershell
# 1. 下载安装脚本（或先 git clone 本仓库）
git clone https://github.com/V-sion-V/AI-Audio-Studio.git "$HOME\FocolVisionTools\AIAudioStudio"

# 2A. 标准安装（默认装到 ~/FocolVisionTools/AIAudioStudio：核心引擎 + 578 条 CC0 声库 + MIT 乐器声库 + 自动写入全局 Skill）
powershell -ExecutionPolicy Bypass -File "$HOME\FocolVisionTools\AIAudioStudio\scripts\install.ps1"

# 2B. 自定义安装目录 + 启用本地 GPU 生成模型 + 可选绑定 Freesound Key：
powershell -ExecutionPolicy Bypass -File "$HOME\FocolVisionTools\AIAudioStudio\scripts\install.ps1" `
  -InstallDir "D:\Tools\AIAudioStudio" `
  -WithLocalAI `
  -FreesoundApiKey "<可选_你的_FREESOUND_API_KEY>"
```

#### Linux / macOS
```bash
git clone https://github.com/V-sion-V/AI-Audio-Studio.git "$HOME/FocolVisionTools/AIAudioStudio"

# 标准安装（默认 ~/FocolVisionTools/AIAudioStudio）
bash "$HOME/FocolVisionTools/AIAudioStudio/scripts/install.sh"

# 自定义目录 + 启用本地 GPU 模型 + 可选 Freesound Key
SFXFORGE_WITH_LOCAL_AI=1 FREESOUND_API_KEY="<可选>" \
  bash "$HOME/FocolVisionTools/AIAudioStudio/scripts/install.sh" "/path/to/AIAudioStudio"
```

### 安装脚本自动完成了什么？
1. 将完整工具与 Python 3.11 隔离环境（`.venv`）安装到目标 `<安装目录>`；
2. 下载并索引 8 套免费商用 CC0 音效包（`library/cc0/`）与 MIT 协议 `MuseScore_General.sf2`（`library/soundfonts/`）；
3. 若开启 `-WithLocalAI`，自动识别 GPU 架构安装 PyTorch CUDA + `TangoFlux`，并将模型权重目录锁定在 `<安装目录>/models/huggingface`；
4. **自动安装并动态改写全局 Skill**（`~/.gemini/config/skills/sfxforge/SKILL.md`）：将模板中的 `{{INSTALL_DIR}}`、`{{SFXFORGE_EXE}}`、`{{PYTHON_EXE}}`、`{{HF_HOME}}` 替换为本次真实安装路径；
5. 运行 `sfxforge doctor` 完成端到端健康自检。

*(可选 MCP 配置)* 如需通过 MCP 协议接入，可在客户端注册：
- Command: `<安装目录>/.venv/Scripts/sfxforge.exe`（POSIX 为 `.venv/bin/sfxforge`）
- Args: `["--workspace", "<当前工作区>", "mcp"]`

---

## 如何使用这个 Skill（安装完成后即可在任意项目里使用！）

安装完成后，**你可以在电脑上的任何游戏工作区打开 Agent**，全局 `sfxforge` Skill 会自动定位先前安装的工具、声库与模型，而你的工程与成品 WAV 会干净地生成在当前工作区：

1. **直接用自然语言让 AI 像人类音效师一样制作音效**：
   - 示例：*“帮我做一套卡通中世纪弓箭发射和命中音效，要突出速度和力量感，导出 4 个变体到 `Assets/Audio/SFX/`”*
   - 示例：*“用钢琴和马林巴做一套 RPG 获得经验 0→6 递进音 + 升级音效”*
   - 示例：*“先从 Freesound 搜干净的金属碰撞 CC0 实录，再叠合成重甲弹反音效”*
   - Agent 会自动完成**声音解剖分层 → 四源选型/检库/合成 → 渲染 → 客观指标门禁 + 原生多模态听音与频谱审查 → JSON Patch 自动精修 → 多变体连播验收**。
2. **随时人工接管精修（REAPER 风格本地 GUI）**：
   ```powershell
   "<安装目录>\.venv\Scripts\sfxforge.exe" --workspace "<你的游戏目录>" gui "<工程.sfxproj.json>"
   ```
   支持多轨波形拖拽、Mute/Solo、按插件 Schema 自动生成参数滑块、WebAudio 试听、变体连播及 Auto-Sync 自动同步 AI 的 CLI 修改。
3. **使用过程中随时动态扩展新插件**：
   直接对 Agent 说 *“新增一个 xxx 合成器/效果器插件”*，Agent 会通过 `sfxforge plugin scaffold` 在 `<安装目录>/plugins/` 创建插件并立刻在 CLI/GUI 中热加载复用。

---

## 开源协议

工具本体采用 [MIT License](./LICENSE)。安装时按需下载的第三方 CC0 音效包（CC0-1.0）与开源 SoundFont（MIT）均保留原始许可，并在每次渲染时自动输出 `CREDITS.md` 溯源记录。
