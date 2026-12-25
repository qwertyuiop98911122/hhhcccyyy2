# -*- coding: utf-8 -*-
"""
geom.py —— 三维几何读取与平面剖切

坐标约定（全课程统一）：
  原点 = 艉垂线(AP) × 中线面 × 基线；x 向艏为正，y 向右舷为正，z 向上为正。
  模型文件里的长度单位均为 mm。

对外接口：
  read_model(path)              按扩展名/文件内容自动识别格式，返回 (n_tri, 3, 3) 三角面
  read_stl / read_stl_ascii / read_obj / read_ply / read_off / read_3mf
  slice_plane(tri, axis, value) 单平面剖切，返回散乱线段 (k, 2, 3)
"""
import os
import struct
import xml.etree.ElementTree as ET
import zipfile

import numpy as np


# ------------------------------------------------------------------ 读取
def read_stl(path):
    """读取二进制 STL（80 字节头 + 4 字节面数 + 每面 50 字节）。"""
    with open(path, "rb") as f:
        head = f.read(84)
        if len(head) < 84:
            raise ValueError(f"{path} 不是合法的二进制 STL（文件太短）")
        n = struct.unpack("<I", head[80:84])[0]
        rec = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
        data = np.frombuffer(f.read(n * 50), dtype=rec)
    if len(data) != n:
        raise ValueError(f"{path} 三角面数量与文件头不符")
    return data["v"].astype(np.float64)


def read_stl_ascii(path):
    """读取 ASCII 文本 STL：每 3 行 `vertex x y z` 构成一个三角面。"""
    verts = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.strip().split()
            if len(parts) >= 4 and parts[0].lower() == "vertex":
                verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
    if len(verts) % 3 != 0 or not verts:
        raise ValueError(f"{path} 不是合法的 ASCII STL（顶点数 {len(verts)} 不是 3 的倍数）")
    return np.asarray(verts, dtype=np.float64).reshape(-1, 3, 3)


def read_obj(path):
    """读取 Wavefront OBJ：v 顶点、f 三角面（索引从 1 开始）。"""
    verts, faces = [], []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = s.split()
            if parts[0] == "v" and len(parts) >= 4:
                verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
            elif parts[0] == "f" and len(parts) >= 4:
                idx = [int(p.split("/")[0]) for p in parts[1:4]]
                faces.append(idx)
    V = np.asarray(verts, dtype=np.float64)
    tri = np.array([[V[i - 1], V[j - 1], V[k - 1]] for i, j, k in faces], dtype=np.float64)
    return tri.reshape(-1, 3, 3)


def read_ply(path):
    """读取 PLY（ascii / binary_little_endian），顶点含 x/y/z，面为 3 个 int 索引。"""
    with open(path, "rb") as f:
        magic = f.readline().strip()
        if magic != b"ply":
            raise ValueError(f"{path} 不是 PLY 文件")
        fmt, nv, nf = "ascii", 0, 0
        while True:
            line = f.readline()
            if not line:
                raise ValueError("PLY 缺少 end_header")
            s = line.decode("ascii", "replace").strip()
            if s.startswith("format"):
                fmt = s.split()[1]
            elif s.startswith("element vertex"):
                nv = int(s.split()[2])
            elif s.startswith("element face"):
                nf = int(s.split()[2])
            elif s == "end_header":
                break
        if fmt == "ascii":
            V = []
            for _ in range(nv):
                V.append([float(x) for x in f.readline().split()[:3]])
            F = []
            for _ in range(nf):
                F.append([int(x) for x in f.readline().split()[1:4]])
            V = np.asarray(V, dtype=np.float64)
            return np.array([[V[i], V[j], V[k]] for i, j, k in F], dtype=np.float64)
        elif fmt == "binary_little_endian":
            vt = np.frombuffer(f.read(nv * 24), dtype="<f8").reshape(nv, 3)
            ft = np.frombuffer(f.read(nf * 13), dtype=np.dtype([("n", "u1"), ("i", "<i4", (3,))]))
            return vt[ft["i"]].astype(np.float64)
        else:
            raise ValueError(f"暂不支持的 PLY 格式：{fmt}")


def read_off(path):
    """读取 Geomview OFF（索引从 0 开始）。"""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = [ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines[0].startswith("OFF"):
        raise ValueError(f"{path} 不是 OFF 文件")
    head = lines[0][3:].strip().split()
    idx = 1
    if head:
        nv, nf = int(head[0]), int(head[1])
    else:
        nv, nf = map(int, lines[1].split()[:2])
        idx = 2
    V = np.array([[float(x) for x in ln.split()[:3]] for ln in lines[idx:idx + nv]])
    F = [[int(x) for x in ln.split()[1:4]] for ln in lines[idx + nv:idx + nv + nf]]
    return np.array([[V[i], V[j], V[k]] for i, j, k in F], dtype=np.float64)


def read_3mf(path):
    """读取 3MF（ZIP 包内 3D/3dmodel.model，索引从 0 开始，单位 mm）。"""
    with zipfile.ZipFile(path) as z:
        name = [n for n in z.namelist() if n.lower().endswith("3dmodel.model")][0]
        root = ET.fromstring(z.read(name))
    ns = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
    V = []
    for obj in root.findall(".//m:object", ns):
        verts = obj.findall(".//m:vertex", ns)
        V += [[float(v.get("x")), float(v.get("y")), float(v.get("z"))] for v in verts]
    V = np.asarray(V, dtype=np.float64).reshape(-1, 3)
    tri = []
    for obj in root.findall(".//m:object", ns):
        for t in obj.findall(".//m:triangle", ns):
            tri.append([V[int(t.get("v1"))], V[int(t.get("v2"))], V[int(t.get("v3"))]])
    return np.array(tri, dtype=np.float64).reshape(-1, 3, 3)


def read_model(path):
    """按扩展名自动识别并读取模型，统一返回 (n_tri, 3, 3) 的 float64 三角面数组。"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".stl":
        with open(path, "rb") as f:
            head = f.read(84)
        if head[:5].lower().strip() == b"solid" and b"facet" in head:
            return read_stl_ascii(path)
        return read_stl(path)
    if ext == ".obj":
        return read_obj(path)
    if ext == ".ply":
        return read_ply(path)
    if ext == ".off":
        return read_off(path)
    if ext == ".3mf":
        return read_3mf(path)
    raise ValueError(f"不支持的模型格式：{ext}")


# ------------------------------------------------------------------ 剖切
def slice_plane(tri, axis, value, eps=1e-3):
    """用平面 coord[axis] = value 切三角网格，返回线段数组 (k, 2, 3)。

    axis: 0 → 站（x=const）；1 → 纵剖线（y=const）；2 → 水线（z=const）。
    平面与模型表面重合时加 1e-3 mm 偏移，避免退化。
    """
    v = float(value) + eps
    d = tri[:, :, axis] - v
    pos = d > 0
    cnt = pos.sum(axis=1)
    sel = tri[(cnt > 0) & (cnt < 3)]
    if len(sel) == 0:
        return np.zeros((0, 2, 3))
    ds = sel[:, :, axis] - v
    segs = []
    for i in range(len(sel)):
        p, dd = sel[i], ds[i]
        pts = []
        for a, b in ((0, 1), (1, 2), (2, 0)):
            if (dd[a] > 0) != (dd[b] > 0):
                t = dd[a] / (dd[a] - dd[b])
                pts.append(p[a] + t * (p[b] - p[a]))
        if len(pts) == 2:
            segs.append(pts)
    if not segs:
        return np.zeros((0, 2, 3))
    return np.array(segs)
