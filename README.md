# SD Studio — Stable Diffusion 提示词工作台 + 出图台

一个跑在本机的 Stable Diffusion WebUI 前端：左边按「魔导书」词表拼提示词（全中文、模块化、可拖拽），
右边一键出图、看历史、看参数。不依赖任何云服务，全部走本机 `127.0.0.1:7860` 的 SD WebUI API。

> 纯本地工具，不联网、不上传任何东西。

---

## 它有什么

**选词台 `/`**
- 词库 6000+ 个 tag（当前 6024 条 / 9 张表），来自 `docs/grimoire.json`（镜头 / 人物 / 服饰 / 表情 / 动作 / 场景道具 / 色板 / 涩涩 / NSFW），**中文优先显示**
- 右侧 6 行模块：行1 画质 / 行2 人物 / 行3 动作 / 行4 场景光线 / 行5 镜头 / 行6 收尾 + 负向
- 每个词是胶囊：可改权重（0–1.5）、可 × 删除、**可拖拽**跨行/拖进负向；点右侧某一行即把新词加进那一行
- 词库支持中英文搜索、分类筛选、回车快加
- 提示词方案：整套存/取（提示词 + 负向 + LoRA + 参数）

**出图台 `/out.html`**
- 参考图（点击 / 拖入 / Ctrl+V）、LoRA 勾选与独立权重
- 尺寸 / 重绘幅度 / 步数 / CFG / Seed / 构图 / 采样器、ADetailer 脸手、换脸、严格 LoRA
- 本次结果 + 历史（卡片右上角收藏、**多选批量删除**、灯箱看参数与中文胶囊提示词）
- 删除进**系统回收站**（SHFileOperation + FOF_ALLOWUNDO），删错还能找回；删掉的图同步从「本次结果」消失，不留读不到的卡片
- **随机工作流**（顶栏 🎲）：「必定出现」和「随机池」都是中文胶囊，随机池首次打开自动用当前提示词填充；每张按区间重掷权重、随机抽词、随机种子 / 步数 / CFG，连出 N 张各不相同
- 低清预览（约 1/4 时间先看构图）

**换脸（可选）**
- `insightface + inswapper_128`，纯 CPU，不依赖 ReActor 插件
- 生成完自动把参考图的脸换到成图上，返回相似度分数

---

## 长这样

| 选词台 | 出图台 · 历史 |
|---|---|
| ![选词台](docs/img/ui-main.png) | ![出图历史](docs/img/ui-history.png) |

---

## 需要什么

| 依赖 | 说明 |
|---|---|
| Python 3.8+ | 只用标准库跑服务端；换脸需要 `insightface / onnxruntime / opencv-python-headless` |
| Stable Diffusion WebUI | 任意 A1111 系（aki / 原版 / Forge），需要能用 `--api` 起服务 |
| 显卡 | CPU 也能跑，但 512×768 / 12 步约 4–8 分钟一张 |
| 磁盘 | 底模 ~2 GB，换脸模型 ~750 MB（都可选） |

**推荐底模**：`majicMIX realistic v7`（写实）；**推荐 LoRA**：你自己的人脸 LoRA（放到 `models/Lora`）

---

## 装起来（3 步）

### 1) 拿到代码
```bash
git clone https://github.com/<你的账号>/sd-studio.git
cd sd-studio
```
或者直接下 Release 里的 `sd-studio.zip` 解压。

### 2) 跑安装脚本（自动找 SD 目录、装依赖、生成 config.json）
```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```
Linux / macOS：
```bash
export SD_WEBUI_DIR=/path/to/stable-diffusion-webui
python3 server.py
```

### 3) 下载模型（没有底模/换脸模型才需要）
```powershell
powershell -ExecutionPolicy Bypass -File download-models.ps1
# 只下换脸： -Only inswapper
# 只下底模： -Only checkpoint
```
走 `hf-mirror.com`，断点续传，可重复执行；已下完的会跳过。

### 启动
```powershell
run.bat            # Windows：自动开浏览器
# 或
python server.py
```
打开 <http://127.0.0.1:7871>

> SD WebUI 没开也行：出图台点「拉起 SD」，脚本会用 CPU 参数把它拉起来（首次加载模型 1–3 分钟）。

---

## 配置 `config.json`

```json
{
  "sd_dir": "D:/sd-webui-aki-v4.4",
  "api": "http://127.0.0.1:7860",
  "port": 7871,
  "out_dir": "",
  "archive_dir": "",
  "venv_python": ""
}
```

| 字段 | 说明 |
|---|---|
| `sd_dir` | SD WebUI 根目录（含 `launch.py`）。留空则自动探测常见路径 |
| `api` | SD API 地址，远程 SD 也能连（如 `http://192.168.1.9:7860`） |
| `port` | 本工具的端口 |
| `out_dir` | 出图保存目录，留空 = `studio/outputs` |
| `archive_dir` | 额外的归档目录（例如 SD 自己的 `outputs/txt2img-images`），留空不归档 |
| `venv_python` | 跑换脸用的 Python；留空 = SD 的 `venv` → 当前解释器 |

也可以用环境变量覆盖：`SD_WEBUI_DIR` / `SD_API` / `R18_PORT` / `R18_OUT` / `R18_ARCHIVE` / `SD_PYTHON`。

---

## 支持的平台

- **Windows**：主支持平台（`install.ps1` / `run.bat` 直接用）
- **Linux / macOS**：`python3 server.py` 即可，所有路径都用 `os.path` 拼接；换脸脚本用 `opencv` + `onnxruntime`，无 Windows 专有调用
- **SD 在另一台机器**：改 `api` 指向对方 `http://IP:7860`（对方需 `--api --listen`）
- 端口冲突：改 `port` 或设 `R18_PORT`

---

## 常见问题

**打不开 / 一直「检测中」**
1. 确认 `python server.py` 那个窗口没报错
2. 浏览器强刷 `Ctrl+F5`（前端改过会缓存）
3. 确认 `http://127.0.0.1:7860/sdapi/v1/options` 能打开

**提示「空闲内存只剩 x GB」**
本工具在内存不足时会拒绝出图，防止把机器拖死。关几个程序，或用「低清预览」。

**脸不像**
- 底模决定上限：用写实底模（majicMIX / realistic 系），别用二次元底模
- LoRA 权重 0.85–0.95，触发词要带上
- 全身图里脸只有几十像素，换脸也救不回来 —— 用「上半身 / 特写」构图
- 勾「换脸」，用原始参考图当源（不要用二次处理过的图）

**换脸报 `MODELS_MISSING`**
跑 `download-models.ps1 -Only inswapper`，或把模型放到 `models/insightface/`：
```
models/insightface/inswapper_128.onnx
models/insightface/models/buffalo_l/det_10g.onnx
models/insightface/models/buffalo_l/w600k_r50.onnx
```

---

## 目录结构

```
studio/
├─ server.py              # 后端（标准库，无框架）
├─ index.html             # 选词台
├─ out.html               # 出图台
├─ tag_zh.json            # 本地中文词典（646 条，补 grimoire 没覆盖的常用词）
├─ presets.json           # 你保存的提示词方案
├─ docs/grimoire.json     # 词库（6024 条 / 9 张表，含中文）
├─ docs/img/              # 界面截图
├─ scripts/face_swap.py   # 换脸（insightface）
├─ install.ps1            # 一键安装检查
├─ download-models.ps1    # 模型下载
├─ run.bat                # Windows 启动
├─ config.example.json    # 配置模板
├─ outputs/               # 出图（默认）
└─ ref/                   # 参考图缓存
```

---

## 说明

- 本项目不含任何模型文件，也不含生成图片
- `docs/grimoire.json` 是词表索引（tag + 中文），用于本地提示词拼装
- 代码 MIT；模型与第三方词表各自遵循其原始许可