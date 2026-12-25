#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
selfcheck.py —— 型值表独立互校

学生包里不含教师真值表，因此用两条独立的剖切路径互相校验：
  A) 站线法：切 x=xi 得横剖线，再求与 z=zk 的交点 → 半宽（正式输出所用方法）
  B) 水线法：切 z=zk 得水线，再求与 x=xi 的交点 → 半宽
两条路径的三角面求交、插值方向完全不同，二者的差异可作为网格离散/插值误差的估计。

用法：python selfcheck.py <模型文件> --lpp 80.0 --draft 4.86 [--b ...]
"""
import argparse
import csv
import numpy as np

import geom
from hull2lines import chain_segments, N_ST, N_WL


def table_by_stations(tri, lpp, draft):
    xs = np.linspace(0.0, lpp * 1000.0, N_ST + 1)
    zs = np.linspace(0.0, draft * 1000.0, N_WL + 1)
    tab = np.zeros((N_ST + 1, N_WL + 1))
    for i, x in enumerate(xs):
        loops = chain_segments(geom.slice_plane(tri, 0, x))
        for lp in loops:
            for a, b in zip(lp[:-1], lp[1:]):
                z1, z2 = float(a[2]), float(b[2])
                for k, zz in enumerate(zs):
                    if abs(z2 - z1) < 1e-9:
                        if abs(z1 - zz) < 1e-6:
                            tab[i][k] = max(tab[i][k], float(a[1]), float(b[1]))
                        continue
                    lo, hi = min(z1, z2), max(z1, z2)
                    if lo - 1e-6 <= zz <= hi + 1e-6:
                        t = max(0.0, min(1.0, (zz - z1) / (z2 - z1)))
                        y = float(a[1]) + t * (float(b[1]) - float(a[1]))
                        tab[i][k] = max(tab[i][k], y)
    return tab / 1000.0


def table_by_waterlines(tri, lpp, draft):
    xs = np.linspace(0.0, lpp * 1000.0, N_ST + 1)
    zs = np.linspace(0.0, draft * 1000.0, N_WL + 1)
    tab = np.zeros((N_ST + 1, N_WL + 1))
    for k, z in enumerate(zs):
        loops = chain_segments(geom.slice_plane(tri, 2, z))
        for lp in loops:
            for a, b in zip(lp[:-1], lp[1:]):
                x1, x2 = float(a[0]), float(b[0])
                for i, xx in enumerate(xs):
                    if abs(x2 - x1) < 1e-9:
                        if abs(x1 - xx) < 1e-6:
                            tab[i][k] = max(tab[i][k], float(a[1]), float(b[1]))
                        continue
                    lo, hi = min(x1, x2), max(x1, x2)
                    if lo - 1e-6 <= xx <= hi + 1e-6:
                        t = max(0.0, min(1.0, (xx - x1) / (x2 - x1)))
                        y = float(a[1]) + t * (float(b[1]) - float(a[1]))
                        tab[i][k] = max(tab[i][k], y)
    return tab / 1000.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--lpp", type=float, required=True)
    ap.add_argument("--draft", type=float, required=True)
    ap.add_argument("--csv", default=None, help="与提交 offsets.csv 比对")
    a = ap.parse_args()

    tri = geom.read_model(a.model)
    print(f"[读取] {a.model}: {len(tri)} 三角面")
    A = table_by_stations(tri, a.lpp, a.draft)
    B = table_by_waterlines(tri, a.lpp, a.draft)
    err = np.abs(A - B) * 1000.0  # mm
    idx = np.unravel_index(np.argmax(err), err.shape)
    print(f"[互校] 站线法 vs 水线法：MAE = {err.mean():.3f} mm，"
          f"最大 = {err.max():.3f} mm（第 {idx[0]} 站 / WL{idx[1]}）")
    if a.csv:
        with open(a.csv, encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        C = np.array([[float(v) for v in r[1:]] for r in rows[1:] if len(r) == 7])
        e2 = np.abs(C - A) * 1000.0
        print(f"[一致] 提交 offsets.csv vs 站线法：MAE = {e2.mean():.3f} mm，最大 = {e2.max():.3f} mm")


if __name__ == "__main__":
    main()
