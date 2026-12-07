"""换脸：insightface inswapper_128（CPU）。
模型目录解析顺序：--models 参数 → 环境变量 INSIGHTFACE_DIR → ../models/insightface → SD 的 models/insightface
用法：python face_swap.py --target 图.png --source 脸.jpg --out 结果.png
"""
import argparse
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

CAND_DIRS = [
    os.environ.get("INSIGHTFACE_DIR", ""),
    os.path.join(HERE, "..", "models", "insightface"),
    r"D:\sd-webui-aki-v4.4\models\insightface",
    os.path.join(os.environ.get("SD_WEBUI_DIR", ""), "models", "insightface"),
]


def find_models(explicit=""):
    dirs = [explicit] if explicit else []
    dirs += [d for d in CAND_DIRS if d]
    for d in dirs:
        d = os.path.abspath(d)
        swap = os.path.join(d, "inswapper_128.onnx")
        det = os.path.join(d, "models", "buffalo_l", "det_10g.onnx")
        rec = os.path.join(d, "models", "buffalo_l", "w600k_r50.onnx")
        if all(os.path.isfile(x) for x in (swap, det, rec)):
            return d, det, rec, swap
    return "", "", "", ""


def load(path):
    from insightface.model_zoo import get_model
    m = get_model(path, providers=["CPUExecutionProvider"])
    try:
        m.prepare(ctx_id=-1)
    except Exception:
        pass
    return m


def faces(det, img):
    from insightface.app.common import Face
    boxes, kpss = det.detect(img, input_size=(640, 640))
    if boxes is None or len(boxes) == 0:
        return []
    out = []
    for b, k in zip(boxes, kpss):
        out.append(Face(bbox=list(b)[:4], kps=k, det_score=1.0))
    return out


def biggest(fs):
    if not fs:
        return None
    return max(fs, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--size", type=int, default=384)
    ap.add_argument("--crop", type=float, default=2.4)
    ap.add_argument("--models", default="")
    a = ap.parse_args()

    root, det_p, rec_p, swap_p = find_models(a.models)
    if not root:
        print("MODELS_MISSING inswapper_128.onnx / buffalo_l")
        return 4
    det, rec, swp = load(det_p), load(rec_p), load(swap_p)

    src = cv2.imread(a.source)
    tgt = cv2.imread(a.target)
    if src is None or tgt is None:
        print("READ_FAIL")
        return 1

    sf = biggest(faces(det, src))
    if sf is None:
        print("NO_SOURCE_FACE")
        return 2
    rec.get(src, sf)

    tf = biggest(faces(det, tgt))
    if tf is None:
        print("NO_TARGET_FACE")
        return 3
    rec.get(tgt, tf)

    h, w = tgt.shape[:2]
    x1, y1, x2, y2 = tf.bbox
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    fw, fh = (x2 - x1) * a.crop, (y2 - y1) * a.crop
    bx1, by1 = int(max(0, cx - fw / 2)), int(max(0, cy - fh / 2))
    bx2, by2 = int(min(w, cx + fw / 2)), int(min(h, cy + fh / 2))
    if bx2 - bx1 < 24 or by2 - by1 < 24:
        print("FACE_TOO_SMALL")
        return 5

    patch = tgt[by1:by2, bx1:bx2].copy()
    scale = a.size / max(patch.shape[:2])
    up = cv2.resize(patch, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    fs = faces(det, up)
    fu = biggest(fs) if fs else None
    if fu is None:
        print("NO_FACE_IN_CROP")
        return 6
    try:
        fu.embedding = None
    except Exception:
        pass
    swapped = swp.get(up, fu, sf, paste_back=True)

    back = cv2.resize(swapped, (bx2 - bx1, by2 - by1), interpolation=cv2.INTER_AREA)
    mask = np.zeros((by2 - by1, bx2 - bx1), np.uint8)
    cv2.ellipse(mask, ((bx2 - bx1) // 2, (by2 - by1) // 2),
                (int((bx2 - bx1) * 0.46), int((by2 - by1) * 0.46)), 0, 0, 360, 255, -1)
    k = max(3, int((bx2 - bx1) * 0.06) | 1)
    mask = cv2.GaussianBlur(mask, (k, k), 0)
    m3 = (mask.astype(np.float32) / 255.0)[:, :, None]
    tgt[by1:by2, bx1:bx2] = (back * m3 + tgt[by1:by2, bx1:bx2] * (1 - m3)).astype(np.uint8)

    cv2.imwrite(a.out, tgt)
    print("OK", a.out, "size", a.size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
