"""从「魔导书.xlsx」生成 docs/grimoire.json（词库索引：tag + 中文）。

用法：
    python scripts/build_grimoire.py "D:/Download/项目成品/魔导书.xlsx"

依赖 openpyxl（只在这个脚本里需要：pip install openpyxl）

表格结构：每行是「tag, 中文, tag, 中文, ...」交替排列，按工作表分类。
"""
import io
import json
import os
import re
import sys

CJK = re.compile(r"[\u4e00-\u9fff]")
ASCII_TAG = re.compile(r"^[A-Za-z0-9 _:\-\[\]\(\)\.,!'/&+%*=<>{}$#@~|;?]+$")

# 工作表名 -> 展示名（顺序即前端分类顺序）
CANON = [
    "\u955c\u5934",            # 镜头
    "\u4eba\u7269",            # 人物
    "\u670d\u9970",            # 服饰
    "\u8868\u60c5",            # 表情
    "\u52a8\u4f5c",            # 动作
    "\u573a\u666f\u9053\u5177",  # 场景道具
    "\u53ef\u4ee5\u6da9\u6da9",  # 可以涩涩
    "NSFW Tags",
    "\u8272\u677f",            # 色板
]
SKIP = {"\u6a21\u578b", "LoRA", "tag\u7ec4\u5408"}  # 模型 / LoRA / tag组合


def clean(s):
    if s is None:
        return ""
    s = str(s).encode("utf-8", "ignore").decode("utf-8", "ignore")
    return "".join(ch for ch in s if not (0xD800 <= ord(ch) <= 0xDFFF)).strip()


def pairs(row):
    """row: 交替的 tag / 中文 列表 -> [(tag, zh)]"""
    out = []
    cells = [clean(c) for c in row]
    for i in range(0, len(cells) - 1, 2):
        tag, zh = cells[i], cells[i + 1]
        if not tag or not ASCII_TAG.match(tag):
            continue
        if len(tag) > 34 or tag.count("_") > 4 or "~" in tag:
            continue
        if tag.lower() in ("tag", "qteamix", "ghostdom", "midjourney"):
            continue
        note = ""
        if CJK.search(zh):
            note = zh[:24]
        elif zh and len(zh) <= 24 and re.match(r"^[A-Za-z0-9 .,'\-]+$", zh):
            note = zh
        out.append({"tag": tag, "zh": note})
    return out


def main():
    if len(sys.argv) < 2:
        print("用法: python scripts/build_grimoire.py <魔导书.xlsx>")
        return 1
    src = sys.argv[1]
    try:
        from openpyxl import load_workbook
    except ImportError:
        print("需要 openpyxl：pip install openpyxl")
        return 2
    wb = load_workbook(src, read_only=True, data_only=True)
    out = {}
    for name in wb.sheetnames:
        if clean(name) in SKIP:
            continue
        rows = []
        for row in wb[name].iter_rows(values_only=True):
            rows.extend(pairs(row))
        if rows:
            key = name if name in CANON else clean(name)
            out.setdefault(key, [])
            seen = {x["tag"] for x in out[key]}
            for r in rows:
                if r["tag"] not in seen:
                    out[key].append(r)
                    seen.add(r["tag"])
    order = [k for k in CANON if k in out] + [k for k in out if k not in CANON]
    final = {k: out[k] for k in order}
    dst = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "grimoire.json")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    io.open(dst, "w", encoding="utf-8").write(json.dumps(final, ensure_ascii=False, separators=(",", ":")))
    total = sum(len(v) for v in final.values())
    zh = sum(1 for v in final.values() for x in v if x["zh"])
    print("sheets %d  tags %d  with-zh %d -> %s" % (len(final), total, zh, dst))
    return 0


if __name__ == "__main__":
    sys.exit(main())
