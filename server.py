import base64, json, os, re, subprocess, sys, threading, time, urllib.request, uuid
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = HERE
CFG_FILE = os.path.join(HERE, "config.json")


def _load_cfg():
    cfg = {}
    if os.path.isfile(CFG_FILE):
        try:
            cfg = json.loads(io_open(CFG_FILE))
        except Exception:
            cfg = {}
    env_map = (("sd_dir", "SD_WEBUI_DIR"), ("api", "SD_API"), ("port", "R18_PORT"),
               ("out_dir", "R18_OUT"), ("archive_dir", "R18_ARCHIVE"),
               ("venv_python", "SD_PYTHON"))
    for k, env in env_map:
        v = os.environ.get(env)
        if v:
            cfg[k] = v
    return cfg


def io_open(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


CFG = _load_cfg()


def _detect_sd_dir():
    """按配置 -> 环境变量 -> 常见安装位置 依次探测拥有 launch.py 的目录。"""
    cands = [CFG.get("sd_dir"), os.environ.get("SD_WEBUI_DIR")]
    homes = [os.path.expanduser("~")]
    roots = list(homes) + ["C:/", "D:/", "E:/", "/opt", "/root", "/home"]
    names = ["sd-webui-aki-v4.4", "sd-webui-aki-v4.5", "sd-webui-aki",
             "stable-diffusion-webui", "sd-webui"]
    subs = ["", "AI", "ai", "Pictures/AI", "Downloads", "Desktop", "Programs"]
    for r in roots:
        for sb in subs:
            for n in names:
                cands.append(os.path.join(r, sb, n) if sb else os.path.join(r, n))
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "launch.py")):
            return os.path.normpath(c)
    return ""


SDDIR = _detect_sd_dir()
API = (CFG.get("api") or "http://127.0.0.1:7860").rstrip("/")
PORT = int(CFG.get("port") or os.environ.get("R18_PORT") or 7871)

OUT = CFG.get("out_dir") or os.path.join(HERE, "outputs")
REF = os.path.join(HERE, "ref")
ARCH = CFG.get("archive_dir") or (os.path.join(SDDIR, "outputs", "txt2img-images") if SDDIR else "")
VENV_PY = CFG.get("venv_python") or (
    os.path.join(SDDIR, "venv", "Scripts", "python.exe") if SDDIR else "")
if not VENV_PY or not os.path.isfile(VENV_PY):
    VENV_PY = sys.executable
SWAP_PY = os.path.join(HERE, "scripts", "face_swap.py")
GRIMOIRE = os.path.join(HERE, "docs", "grimoire.json")
ZH_FILE = os.path.join(HERE, "tag_zh.json")
PRESET_FILE = os.path.join(HERE, "presets.json")

for d in (OUT, REF):
    os.makedirs(d, exist_ok=True)

JOBS = {}
LOCK = threading.Lock()
JOBSEM = threading.Semaphore(1)      # 同一时间只跑一个任务
MIN_FREE_GB = 1.2                    # 低于这个空闲内存直接拒绝，避免系统卡死


def free_gb():
    """Windows 物理内存空闲（GB）"""
    try:
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        st = MS(); st.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        return round(st.ullAvailPhys / (1024 ** 3), 2)
    except Exception:
        return -1


def http_json(url, payload=None, timeout=7200):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


SD_PROC = {"p": None}


def sd_procs():
    """launch.py 进程 PID 列表（PowerShell/CIM 查命令行，Windows only）"""
    try:
        cmd = ("Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
               "Where-Object { $_.CommandLine -like '*launch.py*' } | "
               "ForEach-Object { $_.ProcessId }")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                             capture_output=True, text=True, timeout=25).stdout
        return [int(x) for x in out.split() if x.strip().isdigit()]
    except Exception:
        return []


def sd_online():
    try:
        http_json(API + "/sdapi/v1/options", timeout=6)
        return True
    except Exception:
        return False


def ad_units(steps, sampler, face=True, hand=True):
    ad_steps = max(8, min(int(steps), 12))   # CPU 上细节修复步数封顶
    face_unit = {
        "ad_model": "face_yolov8s.pt", "ad_prompt": "", "ad_negative_prompt": "",
        "ad_confidence": 0.3, "ad_mask_k_largest": 0, "ad_mask_min_ratio": 0.0,
        "ad_dilate_erode": 4, "ad_x_offset": 0, "ad_y_offset": 0,
        "ad_mask_merge_invert": "None", "ad_inpaint_only_masked": True,
        "ad_inpaint_only_masked_padding": 32, "ad_use_steps": True, "ad_steps": ad_steps,
        "ad_use_cfg_scale": False, "ad_cfg_scale": 7, "ad_use_sampler": True,
        "ad_sampler": sampler, "ad_use_noise_multiplier": False, "ad_noise_multiplier": 1.0,
        "ad_use_clip_skip": False, "ad_clip_skip": 1, "ad_restore_face": False,
        "ad_controlnet_model": "None",
    }
    hand_unit = {
        "ad_model": "hand_yolov8n.pt",
        "ad_prompt": "perfect hands, five fingers, detailed fingers, natural hand anatomy, empty hands, no objects",
        "ad_negative_prompt": "bad hands, extra fingers, fused fingers, missing fingers, mutated hands, holding object, doll, toy",
        "ad_confidence": 0.32, "ad_mask_k_largest": 0, "ad_mask_min_ratio": 0.0,
        "ad_dilate_erode": 5, "ad_x_offset": 0, "ad_y_offset": 0,
        "ad_mask_merge_invert": "None", "ad_inpaint_only_masked": True,
        "ad_inpaint_only_masked_padding": 36, "ad_use_steps": True, "ad_steps": ad_steps,
        "ad_use_cfg_scale": False, "ad_cfg_scale": 7, "ad_use_sampler": True,
        "ad_sampler": sampler, "ad_use_noise_multiplier": False, "ad_noise_multiplier": 1.0,
        "ad_use_clip_skip": False, "ad_clip_skip": 1, "ad_restore_face": False,
        "ad_controlnet_model": "None",
    }
    args = ["True", "False"]
    if face:
        args.append(face_unit)
    if hand:
        args.append(hand_unit)
    return {"ADetailer": {"args": args}} if (face or hand) else {}


FRAME_TAGS = {
    "close":  ("(close-up:1.25), (portrait:1.2)", "(upper body:1.2), (full body:1.2)"),
    "upper":  ("(upper body:1.45), (close-up:1.15), (large subject in frame:1.3)", "(full body:1.2), (full body shot:1.2)"),
    "half":   ("(cowboy shot:1.4), (half body:1.3), (thighs:1.15)", "(close-up:1.25), (portrait shot:1.2)"),
    "full":   ("(full body:1.35), (full body shot:1.4), (head to toe:1.3), from distance", "(close-up:1.3), (portrait:1.3), (cropped legs:1.3), (cropped feet:1.3)"),
}

LORA_TRIGGERS = {
    "lexface_v2": "lex_face",          # 训练集主 tag（200 张，含 slim face/black hair/bangs）
    "lexface_real_v1": "lex_face",
}
LORA_REC_WEIGHT = {"lexface_v2": 0.85, "lexface_real_v1": 0.6}


def lora_prefix(loras):
    parts = []
    for l in loras or []:
        name = (l.get("name") or "").strip()
        if not name:
            continue
        try:
            w = float(l.get("weight", 0.8))
        except Exception:
            w = 0.8
        parts.append("<lora:%s:%.2f>" % (name, w))
    trig = []
    for l in loras or []:
        t = LORA_TRIGGERS.get((l.get("name") or "").strip())
        if t and t not in trig:
            trig.append(t)
    return ", ".join(parts + trig)


def face_box(im):
    """cv2 找脸；找不到就退回“参考图上部居中”的估计框。返回 (x, y, w, h)"""
    try:
        import cv2, numpy as np
        arr = np.asarray(im.convert("RGB"))[:, :, ::-1].copy()
        gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
        cas = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        faces = cas.detectMultiScale(gray, 1.1, 5, minSize=(48, 48))
        if len(faces):
            x, y, fw, fh = max(faces, key=lambda f: f[2] * f[3])
            return int(x), int(y), int(fw), int(fh)
    except Exception:
        pass
    fw = int(im.width * 0.52)
    fh = int(im.height * 0.40)
    return int((im.width - fw) / 2), int(im.height * 0.04), fw, fh


def make_expand(ref_b64, w, h, head_ratio=0.16):
    """只锁脸、其余全部重画：把参考图按“头高 = 画布 16%”缩放贴到顶部，
    蒙版除脸部椭圆外全白，交给 img2img+mask 重画身体（衣服会被重画掉）。
    返回 (init_b64, mask_b64)；失败返回 (None, None)。"""
    try:
        from PIL import Image, ImageFilter, ImageDraw
        import io
        raw = base64.b64decode(ref_b64.split(",", 1)[-1])
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        fx, fy, fw, fh = face_box(im)
        target = max(72, int(h * head_ratio))
        sc = target / float(fh)
        nw, nh = max(1, int(im.width * sc)), max(1, int(im.height * sc))
        big = im.resize((nw, nh), Image.LANCZOS)
        canvas = Image.new("RGB", (w, h), (232, 228, 224))
        ox = int((w - nw) / 2)
        oy = max(0, int(-fy * sc + target * 0.55))
        canvas.paste(big, (ox, oy))
        # 下半部分用参考图底边拉伸铺一层近似色，避免接缝突兀
        if oy + nh < h:
            strip = big.crop((0, max(0, nh - 12), nw, nh)).resize((w, h - (oy + nh)))
            canvas.paste(strip.filter(ImageFilter.GaussianBlur(18)), (0, oy + nh))
        canvas = canvas.filter(ImageFilter.GaussianBlur(0.4))
        # 蒙版：全白（重画），只在脸的位置挖黑（保留）
        mask = Image.new("L", (w, h), 255)
        d = ImageDraw.Draw(mask)
        cx = ox + (fx + fw / 2) * sc
        cy = oy + (fy + fh / 2) * sc
        rx, ry = fw * sc * 0.72, fh * sc * 0.80
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=0)
        mask = mask.filter(ImageFilter.GaussianBlur(16))
        b1 = io.BytesIO(); canvas.save(b1, "PNG")
        b2 = io.BytesIO(); mask.save(b2, "PNG")
        return ("data:image/png;base64," + base64.b64encode(b1.getvalue()).decode(),
                "data:image/png;base64," + base64.b64encode(b2.getvalue()).decode())
    except Exception:
        return (None, None)


def swap_face(base_png, ref_b64, pad=1.25):
    """在已生成的身体图上，只把“脸”那块用参考图的脸覆盖，其余像素不动。
    返回 (init_b64, mask_b64)。"""
    try:
        from PIL import Image, ImageFilter, ImageDraw
        import io
        A = Image.open(io.BytesIO(base_png)).convert("RGB")
        raw = base64.b64decode(ref_b64.split(",", 1)[-1])
        R = Image.open(io.BytesIO(raw)).convert("RGB")
        fb = face_box(A)
        rb = face_box(R)
        sc = (fb[2] * pad) / float(rb[2])
        rc = (max(0, int(rb[0] - rb[2] * 0.45)), max(0, int(rb[1] - rb[3] * 0.55)),
              min(R.width, int(rb[0] + rb[2] * 1.45)), min(R.height, int(rb[1] + rb[3] * 1.55)))
        patch = R.crop(rc)
        patch = patch.resize((max(1, int(patch.width * sc)), max(1, int(patch.height * sc))), Image.LANCZOS)
        cx = fb[0] + fb[2] / 2
        cy = fb[1] + fb[3] / 2
        px = int(cx - (rb[0] + rb[2] / 2 - rc[0]) * sc)
        py = int(cy - (rb[1] + rb[3] / 2 - rc[1]) * sc)
        patch_layer = A.copy()
        patch_layer.paste(patch, (px, py))
        mask = Image.new("L", A.size, 0)
        d = ImageDraw.Draw(mask)
        rx, ry = fb[2] * 0.86, fb[3] * 1.12
        d.ellipse([cx - rx, cy - ry * 0.92, cx + rx, cy + ry * 0.92], fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(18))
        # 关键：用同一张羽化蒙版做 alpha 合成，蒙版外一个像素都不动，避免出现方块贴图
        canvas = Image.composite(patch_layer, A, mask)
        canvas = canvas.filter(ImageFilter.GaussianBlur(0.3))
        b1 = io.BytesIO(); canvas.save(b1, "PNG")
        b2 = io.BytesIO(); mask.save(b2, "PNG")
        return ("data:image/png;base64," + base64.b64encode(b1.getvalue()).decode(),
                "data:image/png;base64," + base64.b64encode(b2.getvalue()).decode())
    except Exception:
        return (None, None)


def _post(path, payload=None, timeout=600):
    import urllib.request
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(SD + path, data=data,
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def faceswap_file(target_png, ref_b64):
    """insightface + inswapper 换脸（原地覆盖）。内存不够就先卸模型、重试一次、再挂回来。"""
    import subprocess
    import tempfile
    import urllib.request as _u

    raw = base64.b64decode(ref_b64.split(",", 1)[-1])
    fd, refp = tempfile.mkstemp(suffix=".png")
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    out = target_png.replace(".png", "_fs.png")

    def run_once():
        r = subprocess.run([VENV_PY, SWAP_PY, "--target", target_png,
                            "--source", refp, "--out", out],
                           capture_output=True, timeout=1200)
        so = (r.stdout or b"").decode("utf-8", "ignore")
        err = (r.stderr or b"").decode("utf-8", "ignore")
        m = re.search(r"COS=(\d\.\d+)", so)
        return (os.path.isfile(out) and os.path.getsize(out) > 1000), err, (m.group(1) if m else "")

    def unload():
        try:
            ck = json.loads(_u.urlopen(SD + "/sdapi/v1/options", timeout=30).read()).get("sd_model_checkpoint", "")
        except Exception:
            ck = ""
        try:
            _post("/sdapi/v1/unload-checkpoint", timeout=120)
        except Exception:
            pass
        return ck

    def reload(ck):
        try:
            _post("/sdapi/v1/options", {"sd_model_checkpoint": ck or "majicmixRealistic_v7.safetensors [7c819b6d13]"}, timeout=900)
        except Exception:
            pass

    try:
        ok, err, cos = run_once()
        if not ok and ("Arena alloc" in err or "bad_alloc" in err or "MemoryError" in err):
            ck = unload()
            ok, err, cos = run_once()
            reload(ck)
        if ok:
            os.replace(out, target_png)
            return True, cos
        return False, err[-300:] or "换脸脚本没产出"
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, str(e)[:200])
    finally:
        try:
            os.remove(refp)
        except Exception:
            pass



def to_recycle(path):
    """把文件丢进 Windows 回收站（可还原）；失败返回 False。"""
    try:
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND),
                        ("wFunc", wintypes.UINT),
                        ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR),
                        ("fFlags", ctypes.c_ushort),
                        ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p),
                        ("lpszProgressTitle", wintypes.LPCWSTR)]

        FO_DELETE = 3
        FOF_SILENT = 0x0004
        FOF_NOCONFIRMATION = 0x0010
        FOF_ALLOWUNDO = 0x0040
        FOF_NOERRORUI = 0x0400
        flags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
        op = SHFILEOPSTRUCTW(None, FO_DELETE, str(path) + "\0", None, flags, False, None, None)
        res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return res == 0 and not os.path.exists(path)
    except Exception:
        return False


GRIM_CACHE = {}
ASCII_TAG = re.compile(r"^[A-Za-z0-9 _:\-\[\]\(\)\.,!'/&+%*=<>{}$#@~|;?]+$")
CJK = re.compile(r"[\u4e00-\u9fff]")


def _pairs(row):
    """魔导书是「tag, 中文, tag, 中文…」摊平的行，这里按位置两两配对。
    中文列因为原表编码问题可能是乱码，只作为备注，不参与筛选。"""
    out = []
    cells = [str(c).strip() for c in row if c not in (None, "")]
    for i in range(0, len(cells) - 1, 2):
        tag, note = cells[i], cells[i + 1]
        if len(tag) > 46 or not ASCII_TAG.match(tag):
            continue
        if not re.search(r"[A-Za-z]", tag):
            continue
        if CJK.search(tag):
            continue
        # 过滤噪声：样本量标注 799k~47k、超长作品名、乱码碎片
        if len(tag) > 34 or tag.count("_") > 4 or "~" in tag:
            continue
        if tag.lower() in ("tag", "qteamix", "ghostdom", "midjourney"):
            continue
        note = note.strip()[:24]
        # 原表中文列就是正解（用户自带翻译）；只要含中文就留着，纯乱码才丢
        if not CJK.search(note):
            note = note if re.search(r"[A-Za-z]", note) and len(note) <= 24 else ""
        tag = tag.encode("utf-8", "ignore").decode("utf-8", "ignore")
        note = note.encode("utf-8", "ignore").decode("utf-8", "ignore")
        note = note.replace("\ud800", "").encode("utf-8", "ignore").decode("utf-8", "ignore")
        note = "".join(ch for ch in note if not (0xD800 <= ord(ch) <= 0xDFFF))
        out.append({"tag": tag, "zh": note})
    return out


def grimoire():
    """魔导书词库：按 sheet 返回可以去重后的 tag 列表"""
    global GRIM_CACHE
    if GRIM_CACHE:
        return GRIM_CACHE
    try:
        with open(GRIMOIRE, encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as e:
        return {"sheets": {}, "error": "grimoire.json 读不到: %s" % e}
    # 表名直接用 grimoire.json 里的键（旧版按顺序套 CANON，表名和内容整体错一位，就是“索引对不上”的根因）
    sheets = {}
    for sheet, rows in raw.items():
        key = re.sub(r"^\d+\.", "", str(sheet)).strip() or "其他"
        if key in ("模型", "LoRA", "tag组合"):
            continue
        seen, items = set(), []
        for row in rows or []:
            # 兼容两种格式：新的是 [{"tag","zh"}]，老的是 ["tag","中文","tag","中文",...]
            src = [row] if isinstance(row, dict) else (_pairs(row) if isinstance(row, list) else [])
            for it in src:
                if not isinstance(it, dict) or not it.get("tag"):
                    continue
                k = it["tag"].lower()
                if k in seen:
                    continue
                seen.add(k)
                items.append({"tag": it["tag"], "zh": it.get("zh", "")})
        if items:
            sheets[key] = items
    GRIM_CACHE = {"sheets": sheets, "total": sum(len(v) for v in sheets.values())}
    return GRIM_CACHE


def tag_zh():
    try:
        with open(ZH_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def load_presets():
    try:
        with open(PRESET_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_presets(d):
    tmp = PRESET_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PRESET_FILE)


def write_sidecar(name, meta):
    try:
        with open(os.path.join(OUT, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
    except Exception:
        pass


def est_seconds(p):
    """CPU 粗估：512x768 每步约 17s，AD 追加 45%，加载模型 40s"""
    steps = int(p.get("steps", 12))
    w = int(p.get("width", 512)); h = int(p.get("height", 768))
    px = (w * h) / (512 * 768)
    per = 17 * px * (1.45 if p.get("ad_face") else 1.0)
    if p.get("expand"):
        per *= 2.6
    return int(steps * per + 45)


def run_job(jid, p):
    st = JOBS[jid]
    st["est"] = est_seconds(p)
    if not JOBSEM.acquire(blocking=False):
        st["state"] = "error"; st["error"] = "已有任务在跑，等它结束再点生成"
        return
    try:
        fg = free_gb()
        if 0 <= fg < MIN_FREE_GB and not p.get("force"):
            st["state"] = "error"
            st["error"] = "空闲内存只剩 %.1f GB，跑图会把系统拖死；先关掉别的程序" % fg
            return
        mode = p.get("mode", "img2img")
        if p.get("faceswap"):
            mode = "txt2img"          # 换脸模式下参考图只用于身份，不参与构图
        steps = int(p.get("steps", 16))
        cfg = float(p.get("cfg", 7))
        den = float(p.get("denoise", 0.8))
        w = int(p.get("width", 512)); h = int(p.get("height", 768))
        count = max(1, min(8, int(p.get("count", 1))))
        seed0 = int(p.get("seed", -1))
        if seed0 < 0:
            seed0 = int(time.time() * 1000) % 900000 + 10000
        sampler = p.get("sampler", "DPM++ 2M Karras")
        lp = lora_prefix(p.get("loras"))
        prompt = (lp + "\n" + p.get("prompt", "")) if lp else p.get("prompt", "")
        neg = p.get("negative", "")
        fr = p.get("frame")
        if fr in FRAME_TAGS:                     # 构图由参数强制，别指望在提示词里靠权重掰
            fpos, fneg = FRAME_TAGS[fr]
            prompt = prompt + "\n" + fpos
            neg = (neg + ", " + fneg) if neg else fneg
        always = ad_units(steps, sampler, p.get("ad_face", True), p.get("ad_hand", True))
        stamp = time.strftime("%Y%m%d_%H%M%S")
        img = p.get("image") or ""
        if "," in img:
            img = img.split(",", 1)[1]
        ref_path = ""
        if img:
            try:                       # 落一份参考图，便于复现（浏览器里的 base64 关页面就没了）
                ref_path = os.path.join(ART, "ref", "web_ref_%s.png" % stamp)
                with open(ref_path, "wb") as f:
                    f.write(base64.b64decode(img))
            except Exception:
                ref_path = ""

        for i in range(count):
            if st.get("cancel"):
                break
            body = {
                "prompt": prompt, "negative_prompt": neg,
                "width": w, "height": h, "steps": steps, "cfg_scale": cfg,
                "sampler_name": sampler, "seed": seed0 + i,
                "batch_size": 1, "n_iter": 1, "alwayson_scripts": always,
                "override_settings": {"CLIP_stop_at_last_layers": 2},
                "override_settings_restore_afterwards": False,
            }
            expand = str(p.get("expand") or "")
            if expand == "swap" and img:
                # 第一步：纯文生图出完整身体
                body_t = dict(body)
                body_t.pop("init_images", None)
                body_t.pop("mask", None)
                r0 = http_json(API + "/sdapi/v1/txt2img", body_t)
                base_png = base64.b64decode(r0["images"][0])
                init, mask = swap_face(base_png, img)
                if init:
                    body = dict(body)
                    body.pop("alwayson_scripts", None)   # 换脸阶段别再让人脸重绘器动这张脸
                    body["init_images"] = [init]
                    body["mask"] = mask
                    body["mask_blur"] = 4
                    body["inpainting_fill"] = 1
                    body["inpaint_full_res"] = False
                    body["inpainting_mask_invert"] = 0
                    body["denoising_strength"] = max(0.42, min(0.58, float(den)))
                    body["steps"] = max(10, min(int(steps), 16))
                ep = "/sdapi/v1/img2img"
            elif mode == "img2img" and img:
                init, mask = (img, None)
                if expand in ("chest", "full", "face"):
                    init, mask = make_expand(img, w, h, 0.16 if expand == "full" else 0.20)
                    if not init:
                        init, mask = img, None
                body["init_images"] = [init]
                body["denoising_strength"] = max(den, 0.78) if mask else den
                body["resize_mode"] = 1
                if mask:
                    body["mask"] = mask
                    body["mask_blur"] = 24
                    body["inpainting_fill"] = 2
                    body["inpaint_full_res"] = False
                    body["inpainting_mask_invert"] = 0
                ep = "/sdapi/v1/img2img"
            else:
                ep = "/sdapi/v1/txt2img"
            try:
                r = http_json(API + ep, body)
            except Exception:
                if st.get("cancel"):
                    break
                raise
            name = "web_%s_%02d.png" % (stamp, i + 1)
            raw = base64.b64decode(r["images"][0])
            with open(os.path.join(OUT, name), "wb") as f:
                f.write(raw)
            meta = {"seed": seed0 + i, "mode": mode, "prompt": prompt,
                    "negative": p.get("negative", ""), "loras": p.get("loras", []),
                    "width": w, "height": h, "steps": steps, "cfg": cfg,
                    "denoise": den, "sampler": sampler,
                    "expand": p.get("expand") or "",
                    "model": p.get("model", ""), "created": time.strftime("%Y-%m-%d %H:%M:%S")}
            if p.get("faceswap") and img:
                ok, extra = faceswap_file(os.path.join(OUT, name), img)
                meta["faceswap"] = ok
                if ok:
                    if extra:
                        meta["faceswap_cos"] = float(extra)
                else:
                    meta["faceswap_error"] = extra
            meta["ref"] = ref_path
            write_sidecar(name, meta)
            try:
                if ARCH and os.path.isdir(ARCH):
                    with open(os.path.join(ARCH, name), "wb") as f:
                        f.write(raw)
            except Exception:
                pass
            with LOCK:
                st["files"].append(name)
                st["seeds"].append(seed0 + i)
                st["done"] = i + 1
        st["state"] = "cancelled" if st.get("cancel") else "finished"
    except Exception as e:
        st["state"] = "error"
        st["error"] = "%s: %s" % (type(e).__name__, str(e)[:500])
    finally:
        st["t_end"] = time.time()
        JOBSEM.release()


def sd_interrupt():
    """让 SD 立刻停掉正在采样的这张图（不是只在两张之间停）"""
    for ep in ("/sdapi/v1/interrupt", "/sdapi/v1/skip"):
        try:
            http_json(API + ep, {}, timeout=8)
            return True
        except Exception:
            continue
    return False


def start_sd():
    # 已经在跑就别再拉一个：多个 launch.py 会互相抢内存，谁也起不来
    if sd_online():
        return {"started": False, "reason": "already-online"}
    procs = sd_procs()
    if procs:
        return {"started": False, "reason": "already-starting", "procs": procs}
    a1 = ("--api --nowebui --port 7860 --skip-torch-cuda-test --use-cpu all --no-half "
          "--precision full --no-half-vae --disable-nan-check --skip-install "
          "--disable-safe-unpickle --skip-prepare-environment --skip-version-check")
    py = os.path.join(SDDIR, "venv", "Scripts", "python.exe")
    logdir = os.path.join(ART, "_logs")
    os.makedirs(logdir, exist_ok=True)
    with open(os.path.join(logdir, "sd-web.out"), "ab") as o, open(os.path.join(logdir, "sd-web.err"), "ab") as e:
        subprocess.Popen([py, "launch.py"] + a1.split(), cwd=SDDIR, stdout=o, stderr=e,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    time.sleep(1.5)
    return {"started": True}


class H(BaseHTTPRequestHandler):
    server_version = "sdstudio/2.1"

    def log_message(self, fmt, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", cache=False):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache" if cache else "no-store")
        self.end_headers()
        self.wfile.write(body)

    # ---------------- GET ----------------
    def do_GET(self):
        p = urlparse(self.path)
        q = parse_qs(p.query)
        if p.path in ("/", "/index.html"):
            with open(os.path.join(ROOT, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if p.path in ("/out.html", "/out"):
            with open(os.path.join(ROOT, "out.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if p.path == "/api/status":
            online = sd_online()
            model = ""
            if online:
                try:
                    model = http_json(API + "/sdapi/v1/options", timeout=6).get("sd_model_checkpoint", "")
                except Exception:
                    pass
            procs = [] if online else sd_procs()
            return self._send(200, {"online": online, "model": model, "out": OUT,
                                    "state": "online" if online else ("starting" if procs else "offline"),
                                    "sdProcs": procs,
                                    "jobs": len([j for j in JOBS.values() if j["state"] == "running"])})
        if p.path == "/api/models":
            try:
                items = http_json(API + "/sdapi/v1/sd-models", timeout=30)
                out = [{"title": m.get("title"), "name": m.get("model_name")} for m in items]
                return self._send(200, {"items": out, "source": "sd"})
            except Exception as e:
                out = []
                ck = os.path.join(SDDIR, "models", "Stable-diffusion")
                if os.path.isdir(ck):
                    for f in sorted(os.listdir(ck)):
                        if f.lower().endswith((".safetensors", ".ckpt")):
                            out.append({"title": f, "name": f})
                return self._send(200, {"items": out, "source": "disk", "error": str(e)[:120]})
        if p.path == "/api/loras":
            try:
                items = http_json(API + "/sdapi/v1/loras", timeout=30)
                out = [{"name": x.get("name"), "alias": x.get("alias") or x.get("name")} for x in items]
                out.sort(key=lambda z: z["name"] or "")
                return self._send(200, {"items": out, "source": "sd"})
            except Exception as e:
                out = []
                ldc = os.path.join(SDDIR, "models", "Lora")
                if os.path.isdir(ldc):
                    for f in sorted(os.listdir(ldc)):
                        if f.lower().endswith((".safetensors", ".pt", ".ckpt")):
                            out.append({"name": os.path.splitext(f)[0], "alias": os.path.splitext(f)[0]})
                return self._send(200, {"items": out, "source": "disk", "error": str(e)[:120]})
        if p.path == "/api/progress":
            # img=1 → 带上正在画的那张（current_image），出图页用来做实时预览
            want_img = q.get("img", ["0"])[0] in ("1", "true", "yes")
            ep = API + "/sdapi/v1/progress" + ("" if want_img else "?skip_current_image=true")
            try:
                return self._send(200, http_json(ep, timeout=12))
            except Exception as e:
                return self._send(200, {"error": str(e)})
        if p.path == "/api/job":
            jid = q.get("id", [""])[0]
            st = JOBS.get(jid)
            if not st:
                return self._send(404, {"error": "no such job"})
            return self._send(200, {k: st[k] for k in ("state", "done", "total", "files", "seeds", "error")})
        if p.path == "/api/latest":
            # 最近一个任务（含运行中）：出图页用来接管在选词台发起的任务
            if not JOBS:
                return self._send(200, {"job": "", "state": ""})
            jid = max(JOBS.keys(), key=lambda k: JOBS[k].get("t0", 0))
            st = JOBS[jid]
            return self._send(200, {"job": jid, "state": st["state"], "done": st["done"],
                                    "total": st["total"], "files": st["files"],
                                    "seeds": st["seeds"], "error": st["error"]})
        if p.path == "/api/tagzh":
            return self._send(200, tag_zh())

        if p.path == "/api/grimoire":
            return self._send(200, grimoire())

        if p.path == "/api/presets":
            return self._send(200, {"items": load_presets()})

        if p.path == "/api/gallery":
            limit = int(q.get("limit", ["120"])[0])
            items = []
            for n in os.listdir(OUT):
                if not n.lower().endswith(".png"):
                    continue
                fp = os.path.join(OUT, n)
                meta = {}
                jp = fp + ".json"
                if os.path.isfile(jp):
                    try:
                        with open(jp, encoding="utf-8") as f:
                            meta = json.load(f)
                    except Exception:
                        meta = {}
                items.append({"name": n, "mtime": os.path.getmtime(fp),
                              "size": os.path.getsize(fp), "meta": meta})
            items.sort(key=lambda x: -x["mtime"])
            return self._send(200, {"items": items[:limit]})
        if p.path.startswith("/files/"):
            name = os.path.basename(unquote(p.path[len("/files/"):].split("?")[0]))
            fp = os.path.join(OUT, name)
            if os.path.isfile(fp):
                with open(fp, "rb") as f:
                    body = f.read()
                # 图片一律 no-store：后端重启过、换过参考图之后，浏览器不能还记着旧的失败结果
                ctype = "image/png"
                if name.lower().endswith((".jpg", ".jpeg")):
                    ctype = "image/jpeg"
                elif name.lower().endswith(".webp"):
                    ctype = "image/webp"
                return self._send(200, body, ctype, cache=False)
            return self._send(404, {"error": "not found", "name": name})
        return self._send(404, {"error": "not found"})

    # ---------------- POST ----------------
    def do_POST(self):
        p = urlparse(self.path)
        n = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(n) if n else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return self._send(400, {"error": "bad json"})

        if p.path == "/api/presets":
            name = (data.get("name") or "").strip()
            items = data.get("items")
            if items is not None:          # 整体覆盖（删除后用）
                save_presets(items)
                return self._send(200, {"ok": True, "items": items})
            if not name:
                return self._send(400, {"error": "缺少名字"})
            d = load_presets()
            d[name] = {"pos": data.get("pos", ""), "neg": data.get("neg", ""),
                       "loras": data.get("loras", []), "params": data.get("params", {}),
                       "saved": time.strftime("%Y-%m-%d %H:%M")}
            save_presets(d)
            return self._send(200, {"ok": True, "name": name, "keys": list(d)})

        if p.path == "/api/presets-delete":
            name = (data.get("name") or "").strip()
            d = load_presets()
            d.pop(name, None)
            save_presets(d)
            return self._send(200, {"ok": True, "keys": list(d)})

        if p.path == "/api/start":
            r = start_sd()
            return self._send(200, {"ok": True, "starting": bool(r.get("started")), **r})

        if p.path == "/api/sd-kill":
            pids = sd_procs()
            if pids:
                subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Stop-Process -Id %s -Force" % ",".join(str(i) for i in pids)],
                               capture_output=True, timeout=40)
            return self._send(200, {"ok": True, "killed": pids})

        if p.path == "/api/checkpoint":
            title = data.get("title", "")
            if not title:
                return self._send(400, {"error": "missing title"})
            http_json(API + "/sdapi/v1/options", {"sd_model_checkpoint": title}, timeout=900)
            return self._send(200, {"ok": True, "model": title})

        if p.path == "/api/open":
            subprocess.Popen(["explorer", OUT])
            return self._send(200, {"ok": True})

        if p.path == "/api/favorite":
            name = os.path.basename(str(data.get("name", "")))
            fav = bool(data.get("fav"))
            fp = os.path.join(OUT, name)
            if not os.path.isfile(fp):
                return self._send(404, {"error": "not found"})
            jp = fp + ".json"
            meta = {}
            if os.path.isfile(jp):
                try:
                    with open(jp, encoding="utf-8") as f:
                        meta = json.load(f)
                except Exception:
                    meta = {}
            meta["fav"] = fav
            write_sidecar(name, meta)
            return self._send(200, {"ok": True, "fav": fav})

        if p.path == "/api/delete":
            name = os.path.basename(data.get("name", ""))
            fp = os.path.join(OUT, name)
            if os.path.isfile(fp):
                ok_img = to_recycle(fp)
                if not ok_img:
                    try:
                        os.remove(fp)
                    except Exception as e:
                        return self._send(500, {"error": str(e)})
                if os.path.isfile(fp + ".json"):
                    if not to_recycle(fp + ".json"):
                        try:
                            os.remove(fp + ".json")
                        except Exception:
                            pass
                return self._send(200, {"ok": True, "recycled": bool(ok_img)})
            return self._send(200, {"ok": True})

        if p.path == "/api/generate":
            mode = data.get("mode", "img2img")
            if mode == "img2img" and not data.get("image"):
                return self._send(400, {"error": "img2img 需要参考图"})
            if not data.get("prompt"):
                return self._send(400, {"error": "缺少正向提示词"})
            if not sd_online():
                return self._send(503, {"error": "SD 未启动，点右上「拉起 SD」"})
            fg = free_gb()
            if 0 <= fg < MIN_FREE_GB and not data.get("force"):
                return self._send(503, {"error": "空闲内存只剩 %.1f GB，先关点程序再跑" % fg})
            if data.get("preview"):
                data["steps"] = min(int(data.get("steps", 12)), 10)
                data["width"], data["height"] = 384, 512
                data["ad_face"] = False
                data["ad_hand"] = False
                data["count"] = 1
            if data.get("strict"):
                # 参考图与 LoRA 同一张脸时两个信号同向，0.65 就够；没有参考图才需要 0.82
                floor = 0.65 if data.get("image") else 0.82
                data["denoise"] = max(float(data.get("denoise", 0.55)), floor)
                for l in (data.get("loras") or []):
                    if l.get("name") == "lexface_v2":
                        l["weight"] = max(float(l.get("weight", 0.8)), 0.75 if data.get("image") else 0.85)
                    elif l.get("name") == "lexface_real_v1":
                        l["weight"] = max(float(l.get("weight", 0.6)), 0.7)
            jid = uuid.uuid4().hex[:12]
            JOBS[jid] = {"state": "running", "done": 0, "total": int(data.get("count", 1)),
                         "files": [], "seeds": [], "error": "", "t0": time.time(),
                         "est": est_seconds(data), "free": free_gb()}
            threading.Thread(target=run_job, args=(jid, data), daemon=True).start()
            return self._send(200, {"job": jid, "est": JOBS[jid].get("est", 0),
                                     "free": JOBS[jid].get("free", -1)})

        if p.path == "/api/plan":
            # 只算不发：把最终提示词/参数算出来给用户看，不占内存
            pr = dict(data)
            if pr.get("strict"):
                floor = 0.65 if pr.get("image") else 0.82
                pr["denoise"] = max(float(pr.get("denoise", 0.55)), floor)
                pr["loras"] = [dict(l) for l in (pr.get("loras") or [])]
                for l in pr["loras"]:
                    if l.get("name") == "lexface_v2":
                        l["weight"] = max(float(l.get("weight", 0.8)), 0.75 if pr.get("image") else 0.85)
                    elif l.get("name") == "lexface_real_v1":
                        l["weight"] = max(float(l.get("weight", 0.6)), 0.7)
            lp = lora_prefix(pr.get("loras"))
            prompt = (lp + "\n" + pr.get("prompt", "")) if lp else pr.get("prompt", "")
            negp = pr.get("negative", "")
            fr = pr.get("frame")
            if fr in FRAME_TAGS:
                fpos, fneg = FRAME_TAGS[fr]
                prompt = prompt + "\n" + fpos
                negp = (negp + ", " + fneg) if negp else fneg
            return self._send(200, {
                "prompt": prompt, "negative": negp,
                "denoise": pr.get("denoise", 0.55), "steps": pr.get("steps", 12),
                "size": [pr.get("width", 512), pr.get("height", 768)],
                "mode": pr.get("mode", "img2img"), "expand": pr.get("expand") or "",
                "clip_skip": 2, "est": est_seconds(pr), "free_gb": free_gb(),
                "loras": pr.get("loras") or [],
            })

        if p.path == "/api/cancel":
            jid = data.get("id", "")
            hit = False
            if jid:
                st = JOBS.get(jid)
                if st:
                    st["cancel"] = True
                hit = sd_interrupt()
            else:  # 没给 id：停掉所有还在跑的任务
                n = 0
                for st in JOBS.values():
                    if st.get("state") == "running":
                        st["cancel"] = True
                        n += 1
                hit = sd_interrupt()
                return self._send(200, {"ok": True, "interrupted": hit, "running": n})
            return self._send(200, {"ok": True, "interrupted": hit})

        return self._send(404, {"error": "not found"})


if __name__ == "__main__":
    print("R18 Studio -> http://127.0.0.1:%d" % PORT)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
