#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""船舶型线图 / 型值表生成工具（独立版）

不依赖 ezdxf / matplotlib，DXF 由内置 R12 写入器生成，预览图用 Pillow。
图形界面全中文，模型文件与输出目录均由用户选择，无任何硬编码路径。

    python hull2lines_app.py           启动图形界面
    python hull2lines_app.py --cli ... 命令行模式（便于脚本调用）
"""

from __future__ import annotations

import argparse
import csv
import math
import os
import re
import struct
import sys
import threading
import traceback
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from pathlib import Path

EPS = 1e-3
CHAIN_TOL = 0.05
N_STATIONS = 21
N_WATERLINES = 6
N_BUTTOCKS = 4
A0_W, A0_H = 1189.0, 841.0

BASE_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) \
    else Path(__file__).resolve().parent
# 本组（g23 散货船）默认参数，供「载入 g23 预设」一键填写
PRESET = {
    "model": BASE_DIR / "models" / "g23_bulk_01.stl",
    "outdir": BASE_DIR / "out_gui",
    "lpp": 80.0, "b": 13.2, "depth": 6.0, "draft": 4.86, "cb": 0.7619,
    "group": "g23", "ship_type": "散货船",
}


# =========================================================================== #
# 模型读取
# =========================================================================== #
def read_ply(path):
    data = Path(path).read_bytes()
    pos = 0

    def line():
        nonlocal pos
        e = data.find(b"\n", pos)
        if e < 0:
            e = len(data)
        s = data[pos:e].strip()
        pos = e + 1
        return s

    if line() != b"ply":
        raise ValueError("不是 PLY 文件")
    fmt, nv, nf, props = "ascii", 0, 0, []
    while True:
        parts = line().split()
        if not parts:
            continue
        k = parts[0].decode("ascii", "ignore")
        if k == "format":
            fmt = parts[1].decode("ascii", "ignore")
        elif k == "element":
            if parts[1] == b"vertex":
                nv = int(parts[2]); props = []
            elif parts[1] == b"face":
                nf = int(parts[2])
        elif k == "property":
            props.append((parts[-1].decode("ascii", "ignore"), parts[1].decode("ascii", "ignore")))
        elif k == "end_header":
            break

    verts = []
    if fmt == "ascii":
        tok = data[pos:].decode("ascii", "ignore").split()
        i = 0
        for _ in range(nv):
            verts.append((float(tok[i]), float(tok[i + 1]), float(tok[i + 2]))); i += 3
        faces = []
        for _ in range(nf):
            n = int(tok[i]); i += 1
            ids = [int(tok[i + j]) for j in range(n)]; i += n
            for j in range(1, len(ids) - 1):
                faces.append((ids[0], ids[j], ids[j + 1]))
        return verts, faces

    if fmt == "binary_little_endian":
        off = pos
        for _ in range(nv):
            vals = []
            for name, typ in props:
                if name in ("x", "y", "z"):
                    f = "<d" if typ == "double" else "<f"
                    vals.append(struct.unpack_from(f, data, off)[0]); off += struct.calcsize(f)
            verts.append(tuple(vals))
        faces = []
        for _ in range(nf):
            n = data[off]; off += 1
            ids = list(struct.unpack_from("<%di" % n, data, off)); off += 4 * n
            for j in range(1, len(ids) - 1):
                faces.append((ids[0], ids[j], ids[j + 1]))
        return verts, faces
    raise ValueError("不支持的 PLY 格式: " + fmt)


def read_stl(path):
    data = Path(path).read_bytes()
    if data[:5].lower() == b"solid" and b"facet" in data[:4000].lower():
        text = data.decode("ascii", "ignore")
        coords = [(float(a), float(b), float(c)) for a, b, c in
                  re.findall(r"vertex\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)", text)]
        verts, faces, lookup = [], [], {}
        for i in range(0, len(coords), 3):
            ids = []
            for v in coords[i:i + 3]:
                if v not in lookup:
                    lookup[v] = len(verts); verts.append(v)
                ids.append(lookup[v])
            if len(ids) == 3:
                faces.append(tuple(ids))
        return verts, faces
    n = struct.unpack_from("<I", data, 80)[0]
    verts, faces, off = [], [], 84
    for _ in range(n):
        v = struct.unpack_from("<12f", data, off); off += 50
        b = len(verts)
        for j in range(3):
            verts.append((v[3 + 3 * j], v[4 + 3 * j], v[5 + 3 * j]))
        faces.append((b, b + 1, b + 2))
    return verts, faces


def read_obj(path):
    verts, faces = [], []
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.strip().split()
        if not parts or parts[0].startswith("#"):
            continue
        if parts[0] == "v" and len(parts) >= 4:
            verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif parts[0] == "f" and len(parts) >= 4:
            idx = [int(p.split("/")[0]) for p in parts[1:4]]
            faces.append(tuple(idx))
    return verts, [(verts[i - 1], verts[j - 1], verts[k - 1]) for i, j, k in faces]


def read_off(path):
    lines = [ln.strip() for ln in Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines or not lines[0].startswith("OFF"):
        raise ValueError("不是 OFF 文件")
    head = lines[0][3:].strip().split()
    if head:
        nv, nf, idx = int(head[0]), int(head[1]), 1
    else:
        nv, nf = map(int, lines[1].split()[:2])
        idx = 2
    verts = [tuple(float(x) for x in ln.split()[:3]) for ln in lines[idx:idx + nv]]
    faces = [tuple(verts[int(x)] for x in ln.split()[1:4]) for ln in lines[idx + nv:idx + nv + nf]]
    return verts, faces


def read_3mf(path):
    with zipfile.ZipFile(path) as z:
        name = [n for n in z.namelist() if n.lower().endswith("3dmodel.model")][0]
        root = ET.fromstring(z.read(name))
    ns = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
    verts, faces = [], []
    for obj in root.findall(".//m:object", ns):
        ids = {}
        for v in obj.findall(".//m:vertex", ns):
            ids[v.get("id")] = len(verts)
            verts.append((float(v.get("x")), float(v.get("y")), float(v.get("z"))))
        for t in obj.findall(".//m:triangle", ns):
            faces.append((verts[ids[t.get("v1")]], verts[ids[t.get("v2")]], verts[ids[t.get("v3")]]))
    return verts, faces


def read_model(path):
    ext = Path(path).suffix.lower()
    if ext == ".ply":
        return read_ply(path)
    if ext == ".stl":
        return read_stl(path)
    if ext == ".obj":
        return read_obj(path)
    if ext == ".off":
        return read_off(path)
    if ext == ".3mf":
        return read_3mf(path)
    raise ValueError("暂不支持 %s，请选择 .stl / .ply / .obj / .off / .3mf 文件" % ext)


# =========================================================================== #
# 几何处理
# =========================================================================== #
def slice_plane(verts, faces, axis, value):
    segs, ai = [], {"x": 0, "y": 1, "z": 2}[axis]
    for i0, i1, i2 in faces:
        a, b, c = (verts[i0][ai], verts[i1][ai], verts[i2][ai])
        pts = []
        for p, q, pv, qv in ((verts[i0], verts[i1], a, b),
                             (verts[i1], verts[i2], b, c),
                             (verts[i2], verts[i0], c, a)):
            if (pv < value and qv >= value) or (qv < value and pv >= value):
                t = (value - pv) / (qv - pv)
                pts.append(tuple(p[k] + t * (q[k] - p[k]) for k in range(3)))
        if len(pts) >= 2:
            best = max(((math.dist(pts[i], pts[j]), i, j)
                        for i in range(len(pts)) for j in range(i + 1, len(pts))), default=None)
            if best and best[0] > EPS:
                segs.append((pts[best[1]], pts[best[2]]))
    return segs


def chain_segments(segs, tol=CHAIN_TOL):
    if not segs:
        return []
    def key(p):
        return (math.floor(p[0] / tol), math.floor(p[1] / tol), math.floor(p[2] / tol))
    buckets = defaultdict(list)
    for idx, (p, q) in enumerate(segs):
        buckets[key(p)].append(idx); buckets[key(q)].append(idx)

    def find(p, used):
        k = key(p)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for idx in buckets.get((k[0] + dx, k[1] + dy, k[2] + dz), ()):
                        if used[idx]:
                            continue
                        if math.dist(p, segs[idx][0]) <= tol:
                            return idx, 0
                        if math.dist(p, segs[idx][1]) <= tol:
                            return idx, 1
        return None

    used, runs = [False] * len(segs), []
    for start in range(len(segs)):
        if used[start]:
            continue
        used[start] = True
        p0, p1 = segs[start]
        run = [p0, p1]
        while True:
            hit = find(run[-1], used)
            if hit is None:
                break
            idx, end = hit; used[idx] = True
            a, b = segs[idx]; run.append(a if end == 1 else b)
        while True:
            hit = find(run[0], used)
            if hit is None:
                break
            idx, end = hit; used[idx] = True
            a, b = segs[idx]; run.insert(0, b if end == 0 else a)
        if sum(math.dist(run[i], run[i + 1]) for i in range(len(run) - 1)) > EPS:
            runs.append(run)
    return runs


def profile_branch(run, depth):
    if len(run) < 3:
        return run
    bow = max(range(len(run)), key=lambda i: run[i][0])
    s = bow
    while s > 0 and run[s][2] > EPS:
        s -= 1
    while s > 0 and run[s - 1][2] <= EPS:
        s -= 1
    e = bow
    while e < len(run) - 1 and run[e][2] < depth - EPS:
        e += 1
    return run[s:e + 1]


def poly_intersect_z(run, z):
    best = 0.0
    for i in range(len(run) - 1):
        p, q = run[i], run[i + 1]
        zp, zq = p[2], q[2]
        if abs(zp - zq) < EPS:
            if abs(zp - z) <= EPS:
                best = max(best, abs(p[1]), abs(q[1]))
            continue
        if (zp < z and zq >= z) or (zq < z and zp >= z):
            t = (z - zp) / (zq - zp)
            y = p[1] + t * (q[1] - p[1])
            if y > 0:
                best = max(best, y)
    return best


def waterplane_area(verts, faces, z):
    area = 0.0
    for run in chain_segments(slice_plane(verts, faces, "z", z)):
        if len(run) < 4:
            continue
        a = 0.0
        for i in range(len(run) - 1):
            a += run[i][0] * run[i + 1][1] - run[i + 1][0] * run[i][1]
        area += abs(a) / 2
    return area


def auto_params(verts, faces, draft_ratio=0.80):
    xs = [v[0] for v in verts]; ys = [v[1] for v in verts]; zs = [v[2] for v in verts]
    lpp = max(xs) - min(xs); breadth = max(ys) - min(ys); depth = max(zs) - min(zs)
    draft = depth * draft_ratio
    steps, dz, vol = 60, draft / 60, 0.0
    prev = waterplane_area(verts, faces, EPS)
    for k in range(1, steps + 1):
        cur = waterplane_area(verts, faces, dz * k)
        vol += (prev + cur) / 2 * dz
        prev = cur
    cb = vol / (lpp * breadth * draft) if lpp * breadth * draft else 0.0
    return {"lpp": lpp, "b": breadth, "depth": depth, "draft": draft,
            "cb": round(cb, 4), "xmin": min(xs)}


def build_offsets(verts, faces, p, n_stations=N_STATIONS, waterlines=None):
    lpp, draft = p["lpp"], p["draft"]
    stations = [p["xmin"] + lpp * i / (n_stations - 1) for i in range(n_stations)]
    waters = list(waterlines) if waterlines else [draft * i / (N_WATERLINES - 1) for i in range(N_WATERLINES)]
    offsets = []
    for si, x in enumerate(stations):
        runs = chain_segments(slice_plane(verts, faces, "x", x + EPS if si == 0 else x))
        offsets.append([max((poly_intersect_z(r, z + EPS if wi == 0 else z) for r in runs), default=0.0) / 1000.0
                        for wi, z in enumerate(waters)])
    return stations, waters, offsets


# =========================================================================== #
# DXF R12 写入器（不依赖第三方库）
# =========================================================================== #
class Dxf:
    LAYERS = {"FRAME": 7, "STATION": 1, "WATERLINE": 3, "BUTTOCK": 5,
              "CENTER": 2, "TEXT": 7, "TABLE": 7}

    def __init__(self):
        self.items = []

    def line(self, layer, a, b):
        self.items.append(("LINE", layer, (a, b)))

    def poly(self, layer, pts):
        if len(pts) > 1:
            self.items.append(("POLY", layer, list(pts)))

    def text(self, layer, x, y, h, s):
        self.items.append(("TEXT", layer, (x, y, h, str(s))))

    def save(self, path):
        out = ["0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n9\n$INSUNITS\n70\n4\n"
               "9\n$DWGCODEPAGE\n3\nANSI_936\n0\nENDSEC\n"]
        out.append("0\nSECTION\n2\nTABLES\n0\nTABLE\n2\nLAYER\n70\n%d\n" % len(self.LAYERS))
        for name, color in self.LAYERS.items():
            out.append("0\nLAYER\n2\n%s\n70\n0\n62\n%d\n6\nCONTINUOUS\n" % (name, color))
        out.append("0\nENDTAB\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n")
        for kind, layer, data in self.items:
            if kind == "LINE":
                (x1, y1), (x2, y2) = data
                out.append("0\nLINE\n8\n%s\n10\n%.4f\n20\n%.4f\n30\n0.0\n11\n%.4f\n21\n%.4f\n31\n0.0\n"
                           % (layer, x1, y1, x2, y2))
            elif kind == "POLY":
                out.append("0\nPOLYLINE\n8\n%s\n66\n1\n70\n0\n" % layer)
                for x, y in data:
                    out.append("0\nVERTEX\n8\n%s\n10\n%.4f\n20\n%.4f\n30\n0.0\n" % (layer, x, y))
                out.append("0\nSEQEND\n8\n%s\n" % layer)
            else:
                x, y, h, s = data
                s = str(s).encode("gbk", "replace").decode("latin-1")
                out.append("0\nTEXT\n8\n%s\n10\n%.4f\n20\n%.4f\n30\n0.0\n40\n%.2f\n1\n%s\n"
                           % (layer, x, y, h, s))
        out.append("0\nENDSEC\n0\nEOF\n")
        # 以 latin-1 写出，逐字节保留 GBK 中文；配 $DWGCODEPAGE=ANSI_936 可被 AutoCAD / ezdxf 正确识别
        Path(path).write_text("".join(out), encoding="latin-1")


def render_png(dxf, path, width=2000):
    from PIL import Image, ImageDraw, ImageFont
    height = int(width * A0_H / A0_W)
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    scale = width / A0_W
    def px(p):
        return (int(p[0] * scale), int((A0_H - p[1]) * scale))
    fonts = {}
    def font(h):
        size = max(9, int(h * scale))
        if size not in fonts:
            for name in ("msyh.ttc", "simhei.ttf", "arial.ttf"):
                try:
                    fonts[size] = ImageFont.truetype(name, size)
                    break
                except Exception:
                    continue
            if size not in fonts:
                fonts[size] = ImageFont.load_default()
        return fonts[size]

    for kind, layer, data in dxf.items:
        if kind == "LINE":
            (x1, y1), (x2, y2) = data
            draw.line([px((x1, y1)), px((x2, y2))], fill="black", width=1)
        elif kind == "POLY":
            pts = [px(p) for p in data]
            draw.line(pts, fill="black", width=1)
        else:
            x, y, h, s = data
            draw.text(px((x, y)), s, fill="#333333", font=font(h), anchor="ls")
    img.save(path)


def write_csv(path, stations, offsets):
    n_waters = len(offsets[0]) if offsets else N_WATERLINES
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Station", "X(m)"] + ["WL%d" % i for i in range(n_waters)])
        for i, row in enumerate(offsets):
            w.writerow([i, "%.2f" % (stations[i] / 1000)] + ["%.4f" % v for v in row])


# =========================================================================== #
# 图面构建
# =========================================================================== #
def build_drawing(verts, faces, p, stations, waters, offsets, group="g23", ship_type="散货船"):
    d = Dxf()
    scale = 100.0; k = 1.0 / scale
    lpp, b, depth, draft = p["lpp"], p["b"], p["depth"], p["draft"]
    X = lambda x: 55 + (x - p["xmin"]) * k
    Z = lambda z: 630 + z * k
    Y = lambda y: 970 + y * k
    py_half = 470

    d.poly("FRAME", [(10, 10), (1179, 10), (1179, 831), (10, 831), (10, 10)])
    d.line("FRAME", (25, 10), (25, 831))
    d.text("TEXT", 30, 820, 6, "LINES PLAN  A0  1:100")
    d.poly("FRAME", [(900, 10), (1179, 10), (1179, 70), (900, 70), (900, 10)])
    d.line("FRAME", (900, 40), (1179, 40))
    d.text("TEXT", 906, 52, 5, "船舶型线图  A0  1:100")
    d.text("TEXT", 906, 22, 4, "组号: %s" % group)
    d.text("TEXT", 1020, 22, 4, ship_type)

    for run in chain_segments(slice_plane(verts, faces, "y", EPS)):
        d.poly("CENTER", [(X(q[0]), Z(q[2])) for q in profile_branch(run, depth)])
    d.line("CENTER", (X(p["xmin"]), Z(0)), (X(p["xmin"] + lpp), Z(0)))

    for i, z in enumerate(waters):
        d.line("WATERLINE", (X(p["xmin"]), Z(z)), (X(p["xmin"] + lpp), Z(z)))
        d.text("TEXT", X(p["xmin"]) - 12, Z(z) - 1, 3, "WL%d" % i)
    for j in range(N_BUTTOCKS):
        y = b / 2 * (j + 1) / (N_BUTTOCKS + 1)
        for run in chain_segments(slice_plane(verts, faces, "y", y)):
            d.poly("BUTTOCK", [(X(q[0]), Z(q[2])) for q in profile_branch(run, depth)])
    d.line("TEXT", (X(p["xmin"]), Z(depth)), (X(p["xmin"] + lpp), Z(depth)))

    for i, z in enumerate(waters):
        for run in chain_segments(slice_plane(verts, faces, "z", z + EPS if i == 0 else z)):
            pts = [(X(q[0]), py_half + q[1] * k) for q in run if q[1] >= -EPS]
            d.poly("WATERLINE", pts)
    d.line("CENTER", (X(p["xmin"]), py_half), (X(p["xmin"] + lpp), py_half))

    d.line("CENTER", (Y(0), Z(0)), (Y(0), Z(depth)))
    for si, x in enumerate(stations):
        for run in chain_segments(slice_plane(verts, faces, "x", x + EPS if si == 0 else x)):
            pts = [(Y(q[1]), Z(q[2])) for q in run]
            d.poly("STATION", pts)
            d.poly("STATION", [(2 * Y(0) - a, bb) for a, bb in pts])
        step = max(1, math.ceil(len(stations) / 21))
        if si % step == 0 or si == len(stations) - 1:
            d.text("TEXT", Y(0) - 1, Z(depth) + 4, 3 if step == 1 else 1.8, str(si))

    n_waters = len(waters)
    tx, ty = 45, 440
    rh = min(5.0, 410.0 / max(1, len(offsets)))
    th = min(2.4, rh * 0.55)
    heads = ["St", "X(m)"] + ["WL%d" % i for i in range(n_waters)]
    widths = [12, 16] + [18] * n_waters
    xs = [tx]
    for w in widths[:-1]:
        xs.append(xs[-1] + w)
    for c, h in enumerate(heads):
        d.text("TABLE", xs[c], ty, min(2.6, th * 1.1), h)
    for r, row in enumerate(offsets):
        vals = [str(r), "%.2f" % (stations[r] / 1000)] + ["%.4f" % v for v in row]
        for c, v in enumerate(vals):
            d.text("TABLE", xs[c], ty - (r + 1) * rh, th, v)
    for i, (a, c) in enumerate([("Lpp(m)", "%.2f" % (lpp / 1000)), ("B(m)", "%.2f" % (b / 1000)),
                                ("D(m)", "%.2f" % (depth / 1000)), ("d(m)", "%.2f" % (draft / 1000)),
                                ("Cb", "%.4f" % p["cb"])]):
        d.text("TEXT", 45, 810 - i * 5, 3, a)
        d.text("TEXT", 90, 810 - i * 5, 3, c)
    return d


# =========================================================================== #
# 由型线/型值表反建 3D 船体网格（OBJ / STL / 预览图，单位 mm）
# =========================================================================== #
def _hb_at(row, waters, z):
    """在单个站的型值行上按水线线性插值/外推半宽（m）。"""
    if not waters:
        return 0.0
    if z <= waters[0]:
        v = row[0]
    elif z >= waters[-1]:
        v = row[-1]
    else:
        v = row[-1]
        for j in range(len(waters) - 1):
            if waters[j] <= z <= waters[j + 1]:
                t = (z - waters[j]) / (waters[j + 1] - waters[j])
                v = row[j] * (1 - t) + row[j + 1] * t
                break
    return max(0.0, v) * 1000.0


def build_hull_mesh(stations, waters, offsets, depth):
    """按站线 × 水线网格放样出左右舷船体、船底、甲板与艏艉封板，返回 (verts, tris)。"""
    z_rows = sorted({0.0} | {float(z) for z in waters} | {float(depth)})
    ns, nz = len(stations), len(z_rows)
    verts, lookup = [], {}

    def vid(i, side, k):
        key = (i, side, k)
        if key not in lookup:
            lookup[key] = len(verts)
            verts.append((float(stations[i]), side * _hb_at(offsets[i], waters, z_rows[k]), z_rows[k]))
        return lookup[key]

    tris = []
    def quad(a, b, c, d):
        tris.append((a, b, c)); tris.append((a, c, d))

    for i in range(ns - 1):
        for k in range(nz - 1):
            quad(vid(i, 1, k), vid(i + 1, 1, k), vid(i + 1, 1, k + 1), vid(i, 1, k + 1))
            quad(vid(i, -1, k + 1), vid(i + 1, -1, k + 1), vid(i + 1, -1, k), vid(i, -1, k))
    for i in range(ns - 1):
        quad(vid(i, -1, 0), vid(i + 1, -1, 0), vid(i + 1, 1, 0), vid(i, 1, 0))
        quad(vid(i, 1, nz - 1), vid(i + 1, 1, nz - 1), vid(i + 1, -1, nz - 1), vid(i, -1, nz - 1))
    for k in range(nz - 1):
        quad(vid(0, 1, k), vid(0, 1, k + 1), vid(0, -1, k + 1), vid(0, -1, k))
        quad(vid(ns - 1, -1, k), vid(ns - 1, -1, k + 1), vid(ns - 1, 1, k + 1), vid(ns - 1, 1, k))

    # 统一调整为外法向，便于 STL/CAD 正确着色
    cx = sum(v[0] for v in verts) / len(verts)
    cy = sum(v[1] for v in verts) / len(verts)
    cz = sum(v[2] for v in verts) / len(verts)
    out = []
    for a, b, c in tris:
        p, q, r = verts[a], verts[b], verts[c]
        u = (q[0] - p[0], q[1] - p[1], q[2] - p[2])
        w = (r[0] - p[0], r[1] - p[1], r[2] - p[2])
        n = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
        fc = ((p[0] + q[0] + r[0]) / 3 - cx, (p[1] + q[1] + r[1]) / 3 - cy, (p[2] + q[2] + r[2]) / 3 - cz)
        out.append((a, b, c) if n[0] * fc[0] + n[1] * fc[1] + n[2] * fc[2] >= 0 else (a, c, b))
    return verts, out


def _normal(p, q, r):
    u = (q[0] - p[0], q[1] - p[1], q[2] - p[2])
    w = (r[0] - p[0], r[1] - p[1], r[2] - p[2])
    n = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
    L = math.sqrt(sum(t * t for t in n)) or 1.0
    return tuple(t / L for t in n)


def export_obj(path, verts, tris):
    with open(path, "w", encoding="utf-8") as f:
        f.write("# 型线图生成工具 - 由型线放样重建的 3D 船体模型 (单位 mm)\n")
        for x, y, z in verts:
            f.write("v %.4f %.4f %.4f\n" % (x, y, z))
        for a, b, c in tris:
            f.write("f %d %d %d\n" % (a + 1, b + 1, c + 1))


def export_stl(path, verts, tris):
    with open(path, "w", encoding="ascii") as f:
        f.write("solid hull_3d\n")
        for a, b, c in tris:
            p, q, r = verts[a], verts[b], verts[c]
            n = _normal(p, q, r)
            f.write("  facet normal %.6e %.6e %.6e\n    outer loop\n" % n)
            for v in (p, q, r):
                f.write("      vertex %.4f %.4f %.4f\n" % v)
            f.write("    endloop\n  endfacet\n")
        f.write("endsolid hull_3d\n")


def render_3d_png(path, verts, tris, width=1600, height=1000):
    from PIL import Image, ImageDraw, ImageFont
    yaw, pitch = math.radians(38), math.radians(24)
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    def proj(v):
        x, y, z = v
        h = x * cy - y * sy
        d = x * sy + y * cy
        return (h, -(z * cp + d * sp), -d * cp + z * sp)
    pv = [proj(v) for v in verts]
    xs = [p[0] for p in pv]; ys = [p[1] for p in pv]
    scale = min((width - 160) / max(1e-6, max(xs) - min(xs)),
                (height - 180) / max(1e-6, max(ys) - min(ys)))
    ox = width / 2 - (max(xs) + min(xs)) / 2 * scale
    oy = height / 2 + 30 - (max(ys) + min(ys)) / 2 * scale
    def px(p):
        return (int(ox + p[0] * scale), int(oy + p[1] * scale))
    light = (0.35, -0.55, 0.76)
    faces = []
    for a, b, c in tris:
        n = _normal(verts[a], verts[b], verts[c])
        shade = 0.58 + 0.42 * abs(n[0] * light[0] + n[1] * light[1] + n[2] * light[2])
        depth = (pv[a][2] + pv[b][2] + pv[c][2]) / 3
        faces.append((depth, [px(pv[a]), px(pv[b]), px(pv[c])],
                      (int(170 * shade), int(205 * shade), int(232 * shade))))
    faces.sort(key=lambda t: t[0])
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    for _, pts, color in faces:
        draw.polygon(pts, fill=color, outline=(70, 100, 130))
    font = None
    for name in ("msyh.ttc", "simhei.ttf", "arial.ttf"):
        try:
            font = ImageFont.truetype(name, 28)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()
    draw.text((40, 28), "3D 船体模型（由型线放样重建，单位 mm）", fill="#1f4e79", font=font)
    img.save(path)


def generate(model, outdir, params=None, log=print):
    verts, faces = read_model(model)
    params = params or {}
    # 模型坐标单位：auto 时按最大跨度自动判断（<1000 视为 m，否则视为 mm）
    unit = str(params.get("unit") or "auto").lower()
    if unit == "m":
        verts = [(x * 1000.0, y * 1000.0, z * 1000.0) for x, y, z in verts]
        log("模型单位：m（已换算为 mm）")
    elif unit == "auto":
        xs0 = [v[0] for v in verts]; ys0 = [v[1] for v in verts]; zs0 = [v[2] for v in verts]
        span = max(max(xs0) - min(xs0), max(ys0) - min(ys0), max(zs0) - min(zs0))
        if span and span < 1000:
            verts = [(x * 1000.0, y * 1000.0, z * 1000.0) for x, y, z in verts]
            log("自动识别模型单位为 m，已换算为 mm")
    if params.get("reverse_bow"):
        xs = [v[0] for v in verts]
        xmin, xmax = min(xs), max(xs)
        verts = [(xmin + xmax - x, y, z) for x, y, z in verts]
        log("已反转船首方向（X 轴镜像）")

    p = auto_params(verts, faces)
    # 界面与命令行主尺度单位为 m，内部几何计算统一用模型单位 mm
    for key in ("lpp", "b", "depth", "draft"):
        if params.get(key) is not None:
            p[key] = params[key] * 1000.0
    if params.get("cb") is not None:
        p["cb"] = params["cb"]
    group = params.get("group") or PRESET["group"]
    ship_type = params.get("ship_type") or PRESET["ship_type"]

    n_stations = int(params.get("stations") or N_STATIONS)
    if n_stations < 2 or n_stations > 200:
        raise ValueError("站数需在 2 ~ 200 之间")
    waterlines = None
    raw_wl = params.get("waterlines")
    if isinstance(raw_wl, str):
        raw_wl = [s for s in re.split(r"[,，;；\s]+", raw_wl) if s.strip()]
    if raw_wl:
        waterlines = [float(s) * 1000.0 for s in raw_wl]
        if any(z <= 0 for z in waterlines):
            raise ValueError("水线高度必须大于 0")

    log("模型: %s" % model)
    log("顶点 %d / 三角面 %d" % (len(verts), len(faces)))
    log("主尺度: Lpp=%.2f m, B=%.2f m, D=%.2f m, d=%.2f m, Cb=%.4f" %
        (p["lpp"] / 1000, p["b"] / 1000, p["depth"] / 1000, p["draft"] / 1000, p["cb"]))
    log("站数 %d，水线 %d 条%s" % (n_stations, len(waterlines or [0] * N_WATERLINES),
                                   "（自定义：%s m）" % ", ".join("%.2f" % (z / 1000) for z in waterlines) if waterlines else "（自动生成）"))
    log("正在剖切并生成图形...")
    stations, waters, offsets = build_offsets(verts, faces, p, n_stations, waterlines)
    d = build_drawing(verts, faces, p, stations, waters, offsets, group, ship_type)
    out = Path(outdir); out.mkdir(parents=True, exist_ok=True)
    dxf, png, csvp = out / "lines_a0.dxf", out / "lines_a0.png", out / "offsets.csv"
    d.save(dxf); render_png(d, png); write_csv(csvp, stations, offsets)
    files = [dxf, png, csvp]
    if params.get("make_3d", True):
        verts3, tris3 = build_hull_mesh(stations, waters, offsets, p["depth"])
        obj3, stl3, png3 = out / "hull_3d.obj", out / "hull_3d.stl", out / "hull_3d.png"
        export_obj(obj3, verts3, tris3)
        export_stl(stl3, verts3, tris3)
        render_3d_png(png3, verts3, tris3)
        files += [obj3, stl3, png3]
        log("已由型线重建 3D 船体网格：%d 顶点 / %d 三角面" % (len(verts3), len(tris3)))
    log("完成: %s" % out)
    for f in files:
        log("  %s (%d bytes)" % (f.name, f.stat().st_size))
    if params.get("open_after"):
        os.startfile(str(out))
    return out


# =========================================================================== #
# 图形界面
# =========================================================================== #
SUPPORTED_EXTS = (".stl", ".ply", ".obj", ".off", ".3mf")


def gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    root = tk.Tk()
    root.title("型线图生成工具")
    root.geometry("900x760")
    root.minsize(760, 620)
    main = tk.Frame(root, padx=16, pady=10)
    main.pack(fill="both", expand=True)
    main.columnconfigure(1, weight=1)
    main.rowconfigure(12, weight=1)

    tk.Label(main, text="型线图生成工具",
             font=("微软雅黑", 14, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
    tk.Button(main, text="恢复 g23 预设").grid(row=0, column=2, sticky="e")

    tk.Label(main, text="模型文件", font=("微软雅黑", 10, "bold")).grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 2))
    model = tk.StringVar()
    drop_hint = "把模型文件拖到这里\n或点击此处选择文件\n支持 STL / OBJ / PLY / OFF / 3MF"
    drop_frame = tk.Frame(main, relief="groove", bd=1, bg="#f3f8ff")
    drop_frame.grid(row=2, column=0, columnspan=3, sticky="ew", ipady=6)
    drop_label = tk.Label(drop_frame, text=drop_hint, bg="#f3f8ff", fg="#1f4e79",
                          font=("微软雅黑", 11), height=3, cursor="hand2")
    drop_label.pack(fill="x")

    tk.Label(main, text="主尺度参数（单位：m；留空自动从模型量取）",
             font=("微软雅黑", 10, "bold")).grid(row=3, column=0, columnspan=3, sticky="w", pady=(10, 4))
    vars_ = {}
    def add_param(r, c, label, key, width=11):
        cell = tk.Frame(main)
        cell.grid(row=r, column=c, sticky="w", padx=(0, 8), pady=3)
        tk.Label(cell, text=label).pack(side="left")
        vars_[key] = tk.StringVar()
        tk.Entry(cell, textvariable=vars_[key], width=width).pack(side="left", padx=4)

    add_param(4, 0, "Lpp 垂线间长", "lpp")
    add_param(4, 1, "B 型宽", "b")
    add_param(4, 2, "D 型深", "depth")
    add_param(5, 0, "d 设计吃水", "draft")
    add_param(5, 1, "Cb 方形系数", "cb")
    add_param(5, 2, "站数", "stations", 8)
    add_param(6, 0, "水线(m) 逗号分隔", "waterlines", 22)
    unit = tk.StringVar(value="auto")
    unit_cell = tk.Frame(main)
    unit_cell.grid(row=6, column=1, sticky="w", pady=3)
    tk.Label(unit_cell, text="单位").pack(side="left")
    ttk.Combobox(unit_cell, textvariable=unit, values=("auto", "m", "mm"),
                 width=7, state="readonly").pack(side="left", padx=4)
    id_cell = tk.Frame(main)
    id_cell.grid(row=6, column=2, sticky="w", pady=3)
    tk.Label(id_cell, text="组号").pack(side="left")
    group = tk.StringVar()
    tk.Entry(id_cell, textvariable=group, width=6).pack(side="left", padx=3)
    tk.Label(id_cell, text="船型").pack(side="left")
    ship = tk.StringVar()
    tk.Entry(id_cell, textvariable=ship, width=8).pack(side="left", padx=3)

    opts = tk.Frame(main)
    opts.grid(row=7, column=0, columnspan=3, sticky="w", pady=(8, 4))
    reverse_bow = tk.BooleanVar(value=False)
    auto_drop = tk.BooleanVar(value=True)
    open_after = tk.BooleanVar(value=False)
    make_3d = tk.BooleanVar(value=True)
    tk.Checkbutton(opts, text="船首方向相反", variable=reverse_bow).pack(side="left", padx=(0, 14))
    tk.Checkbutton(opts, text="拖入后自动生成", variable=auto_drop).pack(side="left", padx=(0, 14))
    tk.Checkbutton(opts, text="完成后打开文件夹", variable=open_after).pack(side="left", padx=(0, 14))
    tk.Checkbutton(opts, text="生成3D模型与预览", variable=make_3d).pack(side="left")

    tk.Label(main, text="输出文件夹", font=("微软雅黑", 10, "bold")).grid(row=8, column=0, columnspan=2, sticky="w", pady=(8, 2))
    tk.Button(main, text="选择文件夹", command=lambda: outdir.set(filedialog.askdirectory() or outdir.get())).grid(row=8, column=2, sticky="e")
    outdir = tk.StringVar()
    tk.Entry(main, textvariable=outdir).grid(row=9, column=0, columnspan=3, sticky="ew", pady=2)

    logbox = scrolledtext.ScrolledText(main, height=11)
    logbox.grid(row=12, column=0, columnspan=3, sticky="nsew", pady=(8, 0))
    def log(msg):
        logbox.insert("end", str(msg) + "\n")
        logbox.see("end")

    def load_preset():
        model.set(str(PRESET["model"]))
        outdir.set(str(PRESET["outdir"]))
        drop_label.config(text="已载入 g23 预设：%s\n点此重新选择，或直接拖入新模型\n支持 STL / OBJ / PLY / OFF / 3MF" % PRESET["model"].name)
        vars_["lpp"].set(str(PRESET["lpp"]))
        vars_["b"].set(str(PRESET["b"]))
        vars_["depth"].set(str(PRESET["depth"]))
        vars_["draft"].set(str(PRESET["draft"]))
        vars_["cb"].set(str(PRESET["cb"]))
        vars_["stations"].set(str(N_STATIONS))
        vars_["waterlines"].set("")
        unit.set("auto")
        group.set(PRESET["group"])
        ship.set(PRESET["ship_type"])

    load_preset()
    main.grid_slaves(row=0, column=2)[0].config(command=load_preset)

    running = [False]
    def work():
        if running[0]:
            return
        if not model.get() or not outdir.get():
            messagebox.showwarning("提示", "请先选择模型文件和输出目录")
            return
        if not Path(model.get()).exists():
            messagebox.showerror("提示", "模型文件不存在：\n" + model.get())
            return
        params = {"group": group.get().strip() or PRESET["group"],
                  "ship_type": ship.get().strip() or PRESET["ship_type"],
                  "unit": unit.get(), "reverse_bow": reverse_bow.get(),
                  "open_after": open_after.get(), "make_3d": make_3d.get()}
        for key in ("lpp", "b", "depth", "draft", "cb"):
            s = vars_[key].get().strip()
            if s:
                try:
                    params[key] = float(s)
                except ValueError:
                    messagebox.showerror("输入错误", "%s 必须是数字" % key)
                    return
        s = vars_["stations"].get().strip()
        if s:
            try:
                params["stations"] = int(s)
            except ValueError:
                messagebox.showerror("输入错误", "站数必须是整数")
                return
        s = vars_["waterlines"].get().strip()
        if s:
            params["waterlines"] = s
        running[0] = True
        logbox.delete("1.0", "end")
        def task():
            try:
                generate(model.get(), outdir.get(), params, log)
                root.after(0, lambda: messagebox.showinfo("完成", "型线图与型值表已生成：\n" + outdir.get()))
            except Exception as exc:
                log("失败: %s" % exc)
                log(traceback.format_exc(limit=2))
                root.after(0, lambda: messagebox.showerror("生成失败", str(exc)))
            finally:
                running[0] = False
        threading.Thread(target=task, daemon=True).start()

    def set_model(path):
        p = str(path).strip().strip('"')
        if not p:
            return
        if Path(p).suffix.lower() not in SUPPORTED_EXTS:
            messagebox.showwarning("提示", "不支持的模型格式：" + Path(p).suffix)
            return
        model.set(p)
        drop_label.config(text="已选择：%s\n点此重新选择，或直接拖入新模型\n支持 STL / OBJ / PLY / OFF / 3MF" % Path(p).name)
        log("已选择模型：" + p)
        if auto_drop.get():
            work()

    def choose_model(_=None):
        p = filedialog.askopenfilename(
            filetypes=[("船体模型", "*.stl *.ply *.obj *.off *.3mf"), ("所有文件", "*.*")])
        if p:
            set_model(p)

    def on_drop(files):
        if not files:
            return
        f = files[0]
        if isinstance(f, bytes):
            f = f.decode("mbcs", "replace")
        root.after(0, lambda: set_model(f))

    drop_label.bind("<Button-1>", choose_model)
    try:
        import windnd
        windnd.hook_dropfiles(drop_label, func=on_drop, force_unicode=True)
        log("拖放功能已就绪，可直接把模型文件拖入上方区域。")
    except Exception as exc:
        log("拖放初始化失败（%s），仍可点击上方区域选择文件。" % exc)

    def open_3d():
        p = Path(outdir.get()) / "hull_3d.png"
        if p.exists():
            os.startfile(str(p))
        else:
            messagebox.showwarning("提示", "尚未生成 3D 预览，请先勾选「生成3D模型与预览」并生成。")

    tk.Button(main, text="生成型线图 / 型值表 / 3D模型", command=work, height=2,
              bg="#1976d2", fg="white", font=("微软雅黑", 11, "bold")).grid(
                  row=10, column=0, columnspan=2, sticky="ew", pady=(8, 4))
    tk.Button(main, text="打开输出文件夹", command=lambda: os.startfile(outdir.get())
              if outdir.get() and Path(outdir.get()).exists()
              else messagebox.showwarning("提示", "输出目录尚不存在")).grid(row=11, column=1, sticky="ew", pady=3)
    tk.Button(main, text="查看3D预览", command=open_3d).grid(row=11, column=2, sticky="ew", pady=3)
    log("已载入 g23 散货船预设，直接点「生成型线图 / 型值表 / 3D模型」即可出图出表与 3D 模型。")
    log("支持拖入模型、船首方向相反、自定义站数/水线/单位，并输出 OBJ / STL / 3D 预览图。")
    root.mainloop()


def main():
    ap = argparse.ArgumentParser(description="船舶型线图 / 型值表生成工具")
    ap.add_argument("--cli", action="store_true", help="命令行模式")
    ap.add_argument("model", nargs="?")
    ap.add_argument("-o", "--output")
    ap.add_argument("--lpp", type=float); ap.add_argument("--b", type=float)
    ap.add_argument("--depth", type=float); ap.add_argument("--draft", type=float)
    ap.add_argument("--cb", type=float)
    ap.add_argument("--stations", type=int)
    ap.add_argument("--waterlines", help="逗号分隔的水线高度(m)，留空自动生成")
    ap.add_argument("--unit", choices=("auto", "m", "mm"), default="auto")
    ap.add_argument("--reverse-bow", action="store_true")
    ap.add_argument("--open-after", action="store_true")
    ap.add_argument("--no-3d", action="store_true", help="不生成 3D 模型与预览")
    ap.add_argument("--group", default=PRESET["group"])
    ap.add_argument("--ship-type", default=PRESET["ship_type"])
    args = ap.parse_args()
    # 未显式传 --cli 但给了模型与 -o 时，也按验收入口格式进入命令行模式
    if not args.cli and not (args.model and args.output):
        gui(); return
    if not args.model or not args.output:
        ap.error("命令行模式需要模型文件和 -o 输出目录")
    keys = ("lpp", "b", "depth", "draft", "cb", "stations", "waterlines",
            "unit", "reverse_bow", "open_after", "group", "ship_type")
    params = {k: getattr(args, k) for k in keys if getattr(args, k) is not None}
    params["make_3d"] = not args.no_3d
    generate(args.model, args.output, params)


if __name__ == "__main__":
    main()
