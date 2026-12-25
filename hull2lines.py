#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""船舶型线图 / 型值表一键生成工具。

读入三维船体模型（PLY/STL/OBJ/OFF），自动量取主尺度，剖切生成
21 站 × 6 水线的型值表（offsets.csv）以及 A0 幅面型线图
（lines_a0.dxf / lines_a0.png）。

用法：
    python hull2lines.py <模型文件> [-o 输出目录] [主尺度覆盖参数]
    python hull2lines.py --gui            图形界面
    python hull2lines.py <模型文件> --probe   只量测几何并打印诊断信息
"""

from __future__ import annotations

import argparse
import csv
import math
import os
import struct
import sys
from collections import defaultdict
from pathlib import Path

EPS = 1e-3  # mm，平面与模型表面重合时的偏移量
CHAIN_TOL = 0.05  # mm，线段拼接容差
N_STATIONS = 21
N_WATERLINES = 6
N_BUTTOCKS = 4


# --------------------------------------------------------------------------- #
# 模型读取
# --------------------------------------------------------------------------- #
def read_ply(path):
    """读取 PLY（ascii 1.0 / binary_little_endian 1.0），返回 (顶点, 三角面)。"""
    data = Path(path).read_bytes()
    pos = 0

    def readline():
        nonlocal pos
        end = data.find(b"\n", pos)
        if end < 0:
            end = len(data)
        line = data[pos:end].strip()
        pos = end + 1
        return line

    magic = readline()
    if magic != b"ply":
        raise ValueError("不是 PLY 文件")
    fmt = "ascii"
    nv = nf = 0
    props = []
    while True:
        parts = readline().split()
        if not parts:
            continue
        key = parts[0].decode("ascii", "ignore")
        if key == "format":
            fmt = parts[1].decode("ascii", "ignore")
        elif key == "element":
            if parts[1] == b"vertex":
                nv = int(parts[2])
                props = []
            elif parts[1] == b"face":
                nf = int(parts[2])
        elif key == "property":
            props.append((parts[-1].decode("ascii", "ignore"), parts[1].decode("ascii", "ignore")))
        elif key == "end_header":
            break

    verts = []
    if fmt == "ascii":
        text = data[pos:].decode("ascii", "ignore").split()
        idx = 0
        for _ in range(nv):
            verts.append((float(text[idx]), float(text[idx + 1]), float(text[idx + 2])))
            idx += 3
        faces = []
        for _ in range(nf):
            n = int(text[idx]); idx += 1
            ids = [int(text[idx + k]) for k in range(n)]
            idx += n
            for k in range(1, len(ids) - 1):
                faces.append((ids[0], ids[k], ids[k + 1]))
        return verts, faces

    if fmt == "binary_little_endian":
        off = pos
        for _ in range(nv):
            vals = []
            for name, typ in props:
                if name not in ("x", "y", "z"):
                    continue
                f = "<d" if typ == "double" else "<f"
                size = struct.calcsize(f)
                vals.append(struct.unpack_from(f, data, off)[0])
                off += size
            verts.append(tuple(vals))
        faces = []
        for _ in range(nf):
            n = data[off]; off += 1
            ids = list(struct.unpack_from("<%di" % n, data, off))
            off += 4 * n
            for k in range(1, len(ids) - 1):
                faces.append((ids[0], ids[k], ids[k + 1]))
        return verts, faces

    raise ValueError("不支持的 PLY 格式: %s" % fmt)


def read_stl(path):
    """读取 STL（ascii 或 binary），返回 (顶点, 三角面)。"""
    data = Path(path).read_bytes()
    if data[:5].lower() == b"solid" and b"facet normal" in data[:2000].lower():
        text = data.decode("ascii", "ignore").split()
        verts, faces = [], []
        i = 0
        while i < len(text):
            if text[i].lower() == "vertex" and i + 3 < len(text):
                v = (float(text[i + 1]), float(text[i + 2]), float(text[i + 3]))
                faces.append((len(verts), len(verts) + 1, len(verts) + 2))
                verts.extend([v, (float(text[i + 1]), float(text[i + 2]), float(text[i + 3])),
                              (float(text[i + 1]), float(text[i + 2]), float(text[i + 3]))])
                i += 4
            else:
                i += 1
        # ascii STL 每个 facet 的 3 个 vertex 是连续的，修正索引
        uniq = []
        faces2 = []
        for tri in faces:
            ids = []
            for k in tri:
                v = verts[k]
                if v not in uniq:
                    uniq.append(v)
                ids.append(uniq.index(v))
            faces2.append(tuple(ids))
        return uniq, faces2

    n = struct.unpack_from("<I", data, 80)[0]
    verts, faces = [], []
    off = 84
    for _ in range(n):
        vals = struct.unpack_from("<12f", data, off)
        off += 50
        base = len(verts)
        for k in range(3):
            verts.append((vals[3 + 3 * k], vals[4 + 3 * k], vals[5 + 3 * k]))
        faces.append((base, base + 1, base + 2))
    return verts, faces


def read_model(path):
    ext = Path(path).suffix.lower()
    if ext == ".ply":
        return read_ply(path)
    if ext == ".stl":
        return read_stl(path)
    raise ValueError("暂不支持的格式: %s（支持 .ply / .stl）" % ext)


# --------------------------------------------------------------------------- #
# 几何处理
# --------------------------------------------------------------------------- #
def slice_plane(verts, faces, axis, value):
    """平面 axis=value 剖切三角面，返回线段列表 [((x,y,z),(x,y,z)), ...]。"""
    segs = []
    ai = {"x": 0, "y": 1, "z": 2}[axis]
    for i0, i1, i2 in faces:
        v0, v1, v2 = verts[i0], verts[i1], verts[i2]
        a, b, c = v0[ai], v1[ai], v2[ai]
        pts = []
        edges = ((v0, v1, a, b), (v1, v2, b, c), (v2, v0, c, a))
        for p, q, pv, qv in edges:
            if (pv < value and qv >= value) or (qv < value and pv >= value):
                t = (value - pv) / (qv - pv)
                pts.append(tuple(p[k] + t * (q[k] - p[k]) for k in range(3)))
        if len(pts) >= 2:
            # 取距离最远的两点，避免退化三角形产生重复点
            best = max(
                ((math.dist(pts[i], pts[j]), i, j)
                 for i in range(len(pts)) for j in range(i + 1, len(pts))),
                default=None,
            )
            if best and best[0] > EPS:
                segs.append((pts[best[1]], pts[best[2]]))
    return segs


def chain_segments(segs, tol=CHAIN_TOL):
    """空间哈希拼接线段为折线。"""
    if not segs:
        return []

    def key(p):
        return (math.floor(p[0] / tol), math.floor(p[1] / tol), math.floor(p[2] / tol))

    buckets = defaultdict(list)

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

    for idx, (p, q) in enumerate(segs):
        buckets[key(p)].append(idx)
        buckets[key(q)].append(idx)

    used = [False] * len(segs)
    runs = []
    for start in range(len(segs)):
        if used[start]:
            continue
        used[start] = True
        p0, p1 = segs[start]
        run = [p0, p1]
        # 向尾端扩展
        while True:
            hit = find(run[-1], used)
            if hit is None:
                break
            idx, end = hit
            used[idx] = True
            a, b = segs[idx]
            run.append(a if end == 1 else b)
        # 向首端扩展
        while True:
            hit = find(run[0], used)
            if hit is None:
                break
            idx, end = hit
            used[idx] = True
            a, b = segs[idx]
            run.insert(0, b if end == 0 else a)
        if sum(math.dist(run[i], run[i + 1]) for i in range(len(run) - 1)) > EPS:
            runs.append(run)
    return runs


def profile_branch(run, depth):
    """从闭合纵剖环中取出龙骨→舷侧→甲板的船体主支，去掉甲板回程与艉封板闭合段。"""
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
    """折线与水平面 z 的交点中，右舷 (y>0) 最大 y。"""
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
    """水平剖面闭合轮廓的面积（mm^2），用鞋带公式。"""
    area = 0.0
    for run in chain_segments(slice_plane(verts, faces, "z", z)):
        if len(run) < 4:
            continue
        a = 0.0
        for i in range(len(run) - 1):
            x1, y1 = run[i][0], run[i][1]
            x2, y2 = run[i + 1][0], run[i + 1][1]
            a += x1 * y2 - x2 * y1
        area += abs(a) / 2
    return area


def mesh_volume_below(verts, faces, zcut):
    """沿 z 积分水线面面积，计算 z<=zcut 的体积（mm^3）。"""
    steps = 60
    dz = zcut / steps
    total = 0.0
    prev = waterplane_area(verts, faces, EPS)
    for k in range(1, steps + 1):
        cur = waterplane_area(verts, faces, dz * k)
        total += (prev + cur) / 2 * dz
        prev = cur
    return total


def auto_params(verts, faces, draft_ratio=0.80):
    """从几何自动量取 Lpp / B / D，并按经验比估算吃水与方吨系数。"""
    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    zs = [v[2] for v in verts]
    lpp = max(xs) - min(xs)
    breadth = max(ys) - min(ys)
    depth = max(zs) - min(zs)
    draft = depth * draft_ratio

    # 用三角网格裁剪精确计算排水体积，反算 Cb
    vol_d = abs(mesh_volume_below(verts, faces, draft))
    cb = vol_d / (lpp * breadth * draft) if lpp * breadth * draft else 0.0
    return {
        "lpp": lpp, "b": breadth, "depth": depth, "draft": draft,
        "cb": round(cb, 4), "xmin": min(xs),
    }


# --------------------------------------------------------------------------- #
# 型值表与出图
# --------------------------------------------------------------------------- #
def build_offsets(verts, faces, params):
    """返回 (station_x 列表, water_z 列表, offsets[21][6])。"""
    lpp = params["lpp"]
    draft = params["draft"]
    stations = [params["xmin"] + lpp * i / (N_STATIONS - 1) for i in range(N_STATIONS)]
    waters = [draft * i / (N_WATERLINES - 1) for i in range(N_WATERLINES)]

    offsets = []
    for si, x in enumerate(stations):
        xv = x + EPS if si == 0 else x
        runs = chain_segments(slice_plane(verts, faces, "x", xv))
        row = []
        for wi, z in enumerate(waters):
            zv = z + EPS if wi == 0 else z
            row.append(max((poly_intersect_z(r, zv) for r in runs), default=0.0) / 1000.0)
        offsets.append(row)
    return stations, waters, offsets


def draw_dxf(path, params, stations, waters, offsets, verts, faces):
    """生成 A0 幅面型线图 DXF。"""
    import ezdxf

    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 4  # mm
    msp = doc.modelspace()
    layers = {
        "FRAME": 7, "STATION": 1, "WATERLINE": 3, "BUTTOCK": 5,
        "CENTER": 2, "TEXT": 7, "TABLE": 7,
    }
    for name, color in layers.items():
        doc.layers.new(name, dxfattribs={"color": color})

    scale = 100.0
    k = 1.0 / scale
    lpp, b, depth, draft = params["lpp"], params["b"], params["depth"], params["draft"]

    def X(x):
        return 55 + (x - params["xmin"]) * k

    def Z(z):
        return 630 + z * k

    def Y(y):
        return 970 + y * k

    py_half = 470
    # 图框 A0 1189×841
    msp.add_lwpolyline([(10, 10), (1179, 10), (1179, 831), (10, 831), (10, 10)],
                       close=True, dxfattribs={"layer": "FRAME"})
    msp.add_lwpolyline([(25, 10), (25, 831)], dxfattribs={"layer": "FRAME"})
    msp.add_text("型线图  A0  1:%d" % scale, dxfattribs={"layer": "TEXT", "height": 6}).set_placement((30, 820))

    # 纵剖线图：中纵剖线 + 水线（水平）+ 纵剖线 + 甲板线
    center_runs = chain_segments(slice_plane(verts, faces, "y", EPS))
    for run in center_runs:
        pts = [(X(p[0]), Z(p[2])) for p in profile_branch(run, depth)]
        if len(pts) > 1:
            msp.add_lwpolyline(pts, dxfattribs={"layer": "CENTER"})
    msp.add_line((X(params["xmin"]), Z(0)), (X(params["xmin"] + lpp), Z(0)),
                 dxfattribs={"layer": "CENTER"})
    for i, z in enumerate(waters):
        msp.add_line((X(params["xmin"]), Z(z)), (X(params["xmin"] + lpp), Z(z)),
                     dxfattribs={"layer": "WATERLINE"})
        msp.add_text("WL%d" % i, dxfattribs={"layer": "TEXT", "height": 3}).set_placement((X(params["xmin"]) - 12, Z(z) - 1))
    for j in range(N_BUTTOCKS):
        y = b / 2 * (j + 1) / (N_BUTTOCKS + 1)
        runs = chain_segments(slice_plane(verts, faces, "y", y))
        for run in runs:
            pts = [(X(p[0]), Z(p[2])) for p in profile_branch(run, depth)]
            if len(pts) > 1:
                msp.add_lwpolyline(pts, dxfattribs={"layer": "BUTTOCK"})
    msp.add_line((X(params["xmin"]), Z(depth)), (X(params["xmin"] + lpp), Z(depth)),
                 dxfattribs={"layer": "TEXT"})

    # 半宽水线图：只画 y>=0
    for i, z in enumerate(waters):
        zv = z + EPS if i == 0 else z
        runs = chain_segments(slice_plane(verts, faces, "z", zv))
        for run in runs:
            pts = [(X(p[0]), py_half + p[1] * k) for p in run if p[1] >= -EPS]
            if len(pts) > 1:
                msp.add_lwpolyline(pts, dxfattribs={"layer": "WATERLINE"})
    msp.add_line((X(params["xmin"]), py_half), (X(params["xmin"] + lpp), py_half),
                 dxfattribs={"layer": "CENTER"})

    # 横剖线图：21 站，左右镜像
    msp.add_line((Y(0), Z(0)), (Y(0), Z(depth)), dxfattribs={"layer": "CENTER"})
    for si, x in enumerate(stations):
        xv = x + EPS if si == 0 else x
        runs = chain_segments(slice_plane(verts, faces, "x", xv))
        for run in runs:
            pts = [(Y(p[1]), Z(p[2])) for p in run]
            if len(pts) > 1:
                msp.add_lwpolyline(pts, dxfattribs={"layer": "STATION"})
                msp.add_lwpolyline([(2 * Y(0) - px, py) for px, py in pts], dxfattribs={"layer": "STATION"})
        msp.add_text(str(si), dxfattribs={"layer": "TEXT", "height": 3}).set_placement((Y(0) - 1, Z(depth) + 4))

    # 型值表
    tx, ty, rh = 45, 440, 5
    heads = ["站号", "x(m)"] + ["WL%d" % i for i in range(N_WATERLINES)]
    widths = [12, 16] + [18] * N_WATERLINES
    xs = [tx]
    for w in widths[:-1]:
        xs.append(xs[-1] + w)
    for c, h in enumerate(heads):
        msp.add_text(h, dxfattribs={"layer": "TABLE", "height": 2.6}).set_placement((xs[c], ty))
    for r, row in enumerate(offsets):
        y = ty - (r + 1) * rh
        vals = [str(r)] + ["%.2f" % (stations[r] / 1000)] + ["%.4f" % v for v in row]
        for c, v in enumerate(vals):
            msp.add_text(v, dxfattribs={"layer": "TABLE", "height": 2.4}).set_placement((xs[c], y))

    # 主尺度表
    info = [
        ("Lpp (m)", "%.2f" % (lpp / 1000)), ("B (m)", "%.2f" % (b / 1000)),
        ("D (m)", "%.2f" % (depth / 1000)), ("d (m)", "%.2f" % (draft / 1000)),
        ("Cb", "%.4f" % params["cb"]),
    ]
    for i, (a, c) in enumerate(info):
        yy = 810 - i * 5
        msp.add_text(a, dxfattribs={"layer": "TEXT", "height": 3}).set_placement((45, yy))
        msp.add_text(c, dxfattribs={"layer": "TEXT", "height": 3}).set_placement((90, yy))

    doc.saveas(str(path))


def render_png(dxf_path, png_path):
    """用 ezdxf + matplotlib 把 DXF 渲染成 PNG 预览。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import ezdxf
    from ezdxf.addons.drawing import RenderContext, Frontend
    from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend

    doc = ezdxf.readfile(str(dxf_path))
    fig = plt.figure(figsize=(16, 11.3), dpi=180, facecolor="white")
    ax = fig.add_axes([0.02, 0.02, 0.96, 0.96])
    ax.set_facecolor("white")
    ctx = RenderContext(doc)
    out = MatplotlibBackend(ax)
    config = Configuration(
        background_policy=BackgroundPolicy.WHITE,
        color_policy=ColorPolicy.BLACK,
    )
    Frontend(ctx, out, config=config).draw_layout(doc.modelspace(), finalize=True)
    fig.savefig(str(png_path), dpi=180, facecolor="white")
    plt.close(fig)


def write_csv(path, stations, waters, offsets):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Station", "X(m)"] + ["WL%d" % i for i in range(N_WATERLINES)])
        for i, row in enumerate(offsets):
            w.writerow([i, "%.2f" % (stations[i] / 1000)] + ["%.4f" % v for v in row])


def run(model, outdir, overrides=None, probe=False):
    verts, faces = read_model(model)
    params = auto_params(verts, faces)
    if overrides:
        params.update(overrides)
    print("[模型] %s" % model)
    print("[量测] 顶点=%d  三角面=%d" % (len(verts), len(faces)))
    print("[主尺度] Lpp=%.2f m  B=%.2f m  D=%.2f m  d=%.2f m  Cb=%.4f" % (
        params["lpp"] / 1000, params["b"] / 1000, params["depth"] / 1000,
        params["draft"] / 1000, params["cb"]))
    if probe:
        return params

    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    stations, waters, offsets = build_offsets(verts, faces, params)
    dxf = outdir / "lines_a0.dxf"
    png = outdir / "lines_a0.png"
    csvp = outdir / "offsets.csv"
    draw_dxf(dxf, params, stations, waters, offsets, verts, faces)
    render_png(dxf, png)
    write_csv(csvp, stations, waters, offsets)
    print("[完成] %s" % outdir)
    for p in (dxf, png, csvp):
        print("   %s  (%d bytes)" % (p.name, p.stat().st_size))
    return params


def gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext

    root = tk.Tk()
    root.title("船舶型线图 / 型值表一键生成")
    root.geometry("720x520")

    f = tk.Frame(root, padx=12, pady=12)
    f.pack(fill="both", expand=True)
    tk.Label(f, text="模型文件：").grid(row=0, column=0, sticky="w")
    pathvar = tk.StringVar(value=r"C:\Users\Administrator\Desktop\g18_bulk_02.ply")
    tk.Entry(f, textvariable=pathvar, width=62).grid(row=0, column=1, sticky="w")
    tk.Button(f, text="选择...", command=lambda: pathvar.set(filedialog.askopenfilename(
        filetypes=[("模型", "*.ply *.stl"), ("全部", "*.*")]) or pathvar.get())).grid(row=0, column=2)

    params = {}
    tk.Label(f, text="吃水 d (m，留空自动)：").grid(row=1, column=0, sticky="w")
    dv = tk.StringVar()
    tk.Entry(f, textvariable=dv, width=12).grid(row=1, column=1, sticky="w")
    tk.Label(f, text="输出目录：").grid(row=2, column=0, sticky="w")
    ov = tk.StringVar(value=str(Path.home() / "Desktop" / "g18_out"))
    tk.Entry(f, textvariable=ov, width=62).grid(row=2, column=1, sticky="w")

    log = scrolledtext.ScrolledText(f, width=84, height=18)
    log.grid(row=3, column=0, columnspan=3, pady=10)

    def work():
        log.delete("1.0", "end")
        try:
            overrides = {}
            if dv.get().strip():
                overrides["draft"] = float(dv.get()) * 1000
            run(pathvar.get(), ov.get(), overrides)
            log.insert("end", "生成成功！\n")
            messagebox.showinfo("完成", "型线图与型值表已生成：\n" + ov.get())
        except Exception as exc:
            log.insert("end", "失败：%s\n" % exc)
            messagebox.showerror("错误", str(exc))

    tk.Button(f, text="一键生成", command=work, height=2, bg="#2a7", fg="white").grid(row=4, column=1, pady=6)
    root.mainloop()


def main():
    ap = argparse.ArgumentParser(description="船舶型线图 / 型值表一键生成工具")
    ap.add_argument("model", nargs="?", help="模型文件 (.ply / .stl)")
    ap.add_argument("-o", "--output", default=None, help="输出目录")
    ap.add_argument("--lpp", type=float, help="垂线间长 (m)")
    ap.add_argument("--b", type=float, help="型宽 (m)")
    ap.add_argument("--depth", type=float, help="型深 (m)")
    ap.add_argument("--draft", type=float, help="吃水 (m)")
    ap.add_argument("--cb", type=float, help="方形系数")
    ap.add_argument("--probe", action="store_true", help="只量测几何")
    ap.add_argument("--gui", action="store_true", help="启动图形界面")
    args = ap.parse_args()

    if args.gui:
        gui()
        return
    if not args.model:
        ap.error("请提供模型文件，或使用 --gui")
    overrides = {}
    for key in ("lpp", "b", "depth", "draft", "cb"):
        val = getattr(args, key)
        if val is not None:
            overrides[key] = val if key == "cb" else val * 1000
    outdir = args.output or str(Path(args.model).parent / (Path(args.model).stem + "_out"))
    run(args.model, outdir, overrides, args.probe)


if __name__ == "__main__":
    main()
