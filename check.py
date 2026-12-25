#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
check.py —— 自动验收脚本（学生自检 / 教师判分 同一个脚本；不限定开发语言与模型格式）

产物检查（与语言无关）：
    python check.py .                         # 学生自检：文件、型值表格式、DXF 图面、PNG、README、报告、验证模型输出

教师判分（加 --truth 查精度；加 --exe + --model 用学生的 Windows 发行版重跑）：
    python check.py <仓库目录> --truth <kit>/truth/bulk_01.csv --group g02 --ship-type 散货船
    python check.py <仓库目录> --truth <kit>/truth/bulk_01.csv --group g02 --ship-type 散货船 \
        --verify-truth-dir <kit>/truth \
        --exe <解压后的发行版>/hull2lines.exe --model <kit>/student_pkg/models/g02_bulk_08.stl --rerun

    --model 要传该组分到的格式文件（见 assignments.csv 的 model_file 列）。
    --verify-truth-dir 给出 truth 目录后，会用 fish_10.csv / bulk_10.csv 中误差较小的一个核对 out_verify/。

盲测（同类型隐藏模型，按本组格式转换，调发行版重跑并检查 out_blind/）：
    python check.py <仓库目录> --truth <kit>/blind/truth/blind_bulk.csv --group g02 --ship-type 散货船 \
        --exe <解压后的发行版>/hull2lines.exe --model <kit>/blind/by_format/stl_ascii/blind_bulk.stl \
        --rerun --subdir out_blind

批量（33 组；--models-dir 用 <kit>/student_pkg，按各组 model_file 取本组格式的模型；
      --release-dir 下按组号放各组解压后的发行版目录，如 release/g01/…）：
    python check.py --batch <repos目录> --assignments <kit>/assignments.csv --truth-dir <kit>/truth \
        --models-dir <kit>/student_pkg --release-dir <release目录> --rerun --report batch_report.csv

检查项：
  [文件] out/lines_a0.dxf、out/lines_a0.png、out/offsets.csv、README.md、课程设计报告 齐全
  [型值表] 21 行 × 6 列数值；给了真值则比对：MAE ≤ 2.0 mm 且 最大误差 ≤ 8.0 mm
  [DXF] 可读、单位 mm、幅面 A0、必需图层齐全且实体数量够、标题栏含“型线图”与组号
  [PNG] 宽 ≥ 2000 px、高 ≥ 1400 px
  [README] ≥ 300 字，含分工、运行/使用/启动说明
  [课程设计报告] 课程设计报告.docx（≥1200 字、已删除【填写说明】、含“使用说明”和 Gitee 地址）/
                  .md（≥400 字且含 AI、使用说明、Gitee 地址）/ .pdf（≥15 KB）
  [验证模型输出] out_verify/ 三个文件齐全且合格；给了验证模型真值则 MAE ≤ 2.0 mm、最大 ≤ 8.0 mm
  [--rerun] 用学生的 Windows 发行版入口（--exe）重跑，结果与提交的 offsets.csv 一致（差 ≤ 0.5 mm）

发行版入口约定（写进任务书）：
    <入口> <模型文件> -o <输出目录> --group gXX --ship-type 船型 --lpp 80.0 --b 13.2 --depth 6.0 --draft 4.86
  入口可以是 hull2lines.exe（推荐）或 hull2lines.bat；GUI/TUI 程序也必须支持这一命令行调用。
"""
import argparse
import csv
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
from collections import Counter

KIT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

REQUIRED_LAYERS = {"STATION": 10, "WATERLINE": 4, "BUTTOCK": 2, "CENTER": 3,
                   "TEXT": 12, "TABLE": 15}
MAE_LIMIT_MM = 2.0
MAX_LIMIT_MM = 8.0
RERUN_LIMIT_MM = 0.5


# ------------------------------------------------------------------ 读取
def read_truth(path):
    """读真值表：返回 (xs[21], zs[6], table[21][6] 单位 m, params dict)"""
    params = {}
    xs, tab = [], []
    with open(path, encoding="utf-8-sig") as f:
        lines = [ln.strip() for ln in f if ln.strip()]
    m = re.search(r"Lpp=,\s*([\d.]+),\s*B=,\s*([\d.]+),\s*D=,\s*([\d.]+),\s*d=,\s*([\d.]+)", lines[0])
    if m:
        params = dict(lpp=float(m.group(1)), b=float(m.group(2)),
                      depth=float(m.group(3)), draft=float(m.group(4)))
    zs = None
    for ln in lines:
        if ln.startswith("#"):
            continue
        parts = [p.strip() for p in ln.split(",")]
        try:
            vals = [float(p) for p in parts]
        except ValueError:
            if zs is None:
                zs = [float(x.split("z=")[1]) for x in parts[1:]]
            continue
        if len(vals) == 7:
            xs.append(vals[0])
            tab.append(vals[1:])
    return xs, zs, tab, params


def read_offsets(path):
    """读学生提交的 offsets.csv：容忍 # 注释行、有无表头、6 列或 7 列（首列站号 x）。
    返回 (table[21][6] 单位 m 或 None, 错误说明)"""
    rows = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = [p.strip() for p in s.split(",")]
            try:
                vals = [float(p) for p in parts]
            except ValueError:
                continue
            if len(vals) == 7:
                rows.append(vals[1:])
            elif len(vals) == 6:
                rows.append(vals)
            else:
                return None, f"有一行不是 6 或 7 列数值：{s[:60]}"
    if len(rows) != 21:
        return None, f"数值行数应为 21 行（0..20 站），实际 {len(rows)} 行"
    if any(len(r) != 6 for r in rows):
        return None, "每行应为 6 个半宽数值（WL0..WL5）"
    return rows, ""


# ------------------------------------------------------------------ 各项检查
def check_offsets(table, truth_tab):
    res = dict(mae_mm=None, max_mm=None, max_at=None, ok_format=True, ok_acc=None)
    if table is None:
        res["ok_format"] = False
        return res
    if truth_tab is None:
        return res
    errs = []
    for i in range(21):
        for k in range(6):
            errs.append((abs(table[i][k] - truth_tab[i][k]) * 1000.0, i, k))
    mae = sum(e[0] for e in errs) / len(errs)
    worst = max(errs)
    res.update(mae_mm=round(mae, 3), max_mm=round(worst[0], 3),
               max_at=f"station {worst[1]} / WL{worst[2]}",
               ok_acc=bool(mae <= MAE_LIMIT_MM and worst[0] <= MAX_LIMIT_MM))
    return res


def check_dxf(path, group=""):
    res = dict(ok=False, detail="", extents=None, layers={}, n_text=0)
    try:
        import ezdxf
        from ezdxf import bbox
    except Exception as e:  # pragma: no cover
        res["detail"] = f"缺 ezdxf：{e}"
        return res
    try:
        doc = ezdxf.readfile(path)
    except Exception as e:
        res["detail"] = f"DXF 打不开：{e}"
        return res
    msp = doc.modelspace()
    problems = []
    if doc.units != 4:
        problems.append(f"图形单位不是 mm（units={doc.units}）")
    ext = bbox.extents(msp)
    w = ext.extmax.x - ext.extmin.x
    h = ext.extmax.y - ext.extmin.y
    res["extents"] = [round(w, 1), round(h, 1)]
    if not (1130 <= w <= 1200 and 795 <= h <= 850):
        problems.append(f"幅面不是 A0（实测 {w:.0f} × {h:.0f} mm）")
    cnt = Counter(e.dxf.layer for e in msp)
    res["layers"] = {k: int(v) for k, v in cnt.items()}
    for lay, need in REQUIRED_LAYERS.items():
        if cnt.get(lay, 0) < need:
            problems.append(f"图层 {lay} 实体 {cnt.get(lay, 0)} 个（至少 {need} 个）")
    texts = []
    for e in msp.query("TEXT MTEXT"):
        try:
            texts.append(e.plain_text() if e.dxftype() == "MTEXT" else e.dxf.text)
        except Exception:
            pass
    res["n_text"] = len(texts)
    joined = "".join(texts)
    if "型线图" not in joined:
        problems.append("图面文字里没找到“型线图”")
    if group and group not in joined:
        problems.append(f"图面文字里没找到组号 {group}")
    res["ok"] = not problems
    res["detail"] = "；".join(problems)
    return res


def check_png(path):
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        if head[:8] != b"\x89PNG\r\n\x1a\n":
            return dict(ok=False, detail="不是 PNG 文件")
        w, h = struct.unpack(">II", head[16:24])
        ok = w >= 2000 and h >= 1400
        return dict(ok=ok, detail="" if ok else f"分辨率偏低 {w}×{h}（要求 ≥2000×1400）",
                    size=[w, h])
    except Exception as e:
        return dict(ok=False, detail=str(e))


def check_readme(path):
    """README 必须完整：≥300 字，包含分工，以及运行/使用/启动说明（不限语言）。"""
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            t = f.read()
    except Exception:
        return dict(ok=False, detail="README.md 不存在")
    miss = []
    if len(t.strip()) < 300:
        miss.append(f"内容太少（{len(t.strip())} 字，至少 300 字）")
    if "分工" not in t:
        miss.append("缺组内分工")
    if not any(k in t for k in ("运行", "使用", "启动")):
        miss.append("缺运行/使用/启动说明")
    return dict(ok=not miss, detail="；".join(miss))


def _report_common_checks(text, min_len, is_md=False):
    low = text.lower()
    miss = []
    body = re.sub(r"\s", "", text)
    if len(body) < min_len:
        miss.append(f"正文太少（{len(body)} 字，至少 {min_len} 字）")
    if is_md and "ai" not in low:
        miss.append("缺少 AI 使用说明")
    if "使用说明" not in text and "用户手册" not in text:
        miss.append("缺少软件使用说明（第 3 章）")
    if "gitee" not in low and "码云" not in low:
        miss.append("缺少 Gitee 仓库地址")
    return miss


def check_report(target_dir):
    """课程设计报告：docx 正文 ≥1200 字、已删除【填写说明】，且含软件使用说明与 Gitee 地址；
    md ≥400 字（含 AI 说明）；pdf 看文件大小。"""
    import zipfile
    try:
        names = os.listdir(target_dir)
    except Exception:
        return dict(ok=False, detail="目录不存在")
    cands = [n for n in names if ("课程设计报告" in n or n.startswith("报告")) and not n.startswith("~$")]
    if not cands:
        return dict(ok=False, detail="没有找到 课程设计报告.docx（或 .pdf）")
    md_miss = None
    for n in cands:
        ext = os.path.splitext(n)[1].lower()
        p = os.path.join(target_dir, n)
        if ext == ".docx":
            try:
                with zipfile.ZipFile(p) as z:
                    xml = z.read("word/document.xml").decode("utf-8", errors="ignore")
                text = re.sub(r"<[^>]+>", "", xml)
            except Exception as e:
                return dict(ok=False, detail=f"docx 打不开：{e}")
            if "【填写说明】" in text:
                return dict(ok=False, detail="报告里还留着模板的【填写说明】，请删除提示文字后再提交")
            miss = _report_common_checks(text, 1200)
            return dict(ok=not miss, detail="；".join(miss))
        if ext == ".md":
            with open(p, encoding="utf-8", errors="ignore") as f:
                t = f.read()
            miss = _report_common_checks(t, 400, is_md=True)
            if not miss:
                return dict(ok=True, detail="")
            md_miss = "；".join(miss)
        if ext == ".pdf" and os.path.getsize(p) >= 15000:
            return dict(ok=True, detail="")
    if md_miss:
        return dict(ok=False, detail="课程设计报告：" + md_miss)
    return dict(ok=False, detail="课程设计报告不符合要求（docx 需 ≥1200 字、删除【填写说明】、含软件使用说明与 Gitee 地址；md ≥400 字；pdf ≥15 KB）")


def check_verify(target_dir, truth_candidates=None, group=""):
    """检查 out_verify/（任选一个验证模型的输出）：三个文件齐全、格式合格；
    truth_candidates 为 [(模型 id, 真值 csv), ...] 时，取误差较小的一个比对精度。"""
    base = os.path.join(target_dir, "out_verify")
    need = ("lines_a0.dxf", "lines_a0.png", "offsets.csv")
    miss = [f for f in need if not os.path.exists(os.path.join(base, f))]
    if miss:
        return dict(ok=False, detail="out_verify/ 缺 " + "、".join(miss) + "（两个验证模型任选其一运行）")
    tab, err = read_offsets(os.path.join(base, "offsets.csv"))
    if tab is None:
        return dict(ok=False, detail=f"out_verify/offsets.csv 格式不对：{err}")
    png_res = check_png(os.path.join(base, "lines_a0.png"))
    if not png_res["ok"]:
        return dict(ok=False, detail="out_verify/lines_a0.png：" + png_res["detail"])
    dxf_res = check_dxf(os.path.join(base, "lines_a0.dxf"), group)
    if not dxf_res["ok"]:
        return dict(ok=False, detail="out_verify/lines_a0.dxf：" + dxf_res["detail"])
    best = None
    for name, path in (truth_candidates or []):
        if not os.path.exists(path):
            continue
        _, _, ttab, _ = read_truth(path)
        r = check_offsets(tab, ttab)
        if r["mae_mm"] is not None and (best is None or r["mae_mm"] < best[1]["mae_mm"]):
            best = (name, r)
    if best:
        name, r = best
        ok = r["ok_acc"]
        detail = f"按 {name} 真值：MAE={r['mae_mm']} mm，最大={r['max_mm']} mm" + ("" if ok else "，超过阈值")
        return dict(ok=ok, detail=detail)
    return dict(ok=True, detail="三个文件齐全（未提供验证模型真值，未比对精度）")


def find_entry(release_dir):
    """在发行版解压目录里找可运行入口：hull2lines.exe / hull2lines.bat / run.bat / 任意单个 exe。"""
    names = ["hull2lines.exe", "hull2lines.bat", "hull2lines.cmd", "run.bat", "run.cmd"]
    roots = [release_dir]
    try:
        for d in os.listdir(release_dir):
            p = os.path.join(release_dir, d)
            if os.path.isdir(p):
                roots.append(p)
    except Exception:
        return None
    for root in roots:
        for n in names:
            p = os.path.join(root, n)
            if os.path.isfile(p):
                return p
    for root in roots:
        exes = [os.path.join(root, n) for n in os.listdir(root)
                if n.lower().endswith(".exe") and "unins" not in n.lower()] if os.path.isdir(root) else []
        if len(exes) == 1:
            return exes[0]
    return None


def _build_cmd(exe, args):
    exe = os.path.abspath(exe)
    ext = os.path.splitext(exe)[1].lower()
    if ext == ".py":
        return [sys.executable, exe] + args
    if ext in (".bat", ".cmd"):
        return ["cmd", "/c", exe] + args
    return [exe] + args


def run_rerun(exe, model_path, params, group, ship_type, submitted_table):
    """用学生的发行版入口（--exe）重跑一遍（临时目录），比对 offsets 是否一致。"""
    if not exe or not os.path.exists(exe):
        return dict(ok=False, detail="没有找到发行版入口（用 --exe 指定 hull2lines.exe / .bat）")
    args = [os.path.abspath(model_path)]
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "out")
        args += ["-o", out]
        if group:
            args += ["--group", group]
        if ship_type:
            args += ["--ship-type", ship_type]
        if params:
            args += ["--lpp", str(params["lpp"]), "--b", str(params["b"]),
                     "--depth", str(params["depth"]), "--draft", str(params["draft"])]
        cmd = _build_cmd(exe, args)
        try:
            p = subprocess.run(cmd, cwd=os.path.dirname(os.path.abspath(exe)),
                               capture_output=True, text=True, timeout=600)
        except Exception as e:
            return dict(ok=False, detail=f"重跑失败：{e}")
        if p.returncode != 0:
            tail = ((p.stderr or p.stdout or "").strip().splitlines() or [""])[-1]
            return dict(ok=False, detail=f"发行版入口退出码 {p.returncode}：{tail[:140]}")
        off = os.path.join(out, "offsets.csv")
        if not os.path.exists(off):
            return dict(ok=False, detail="重跑后输出目录里没有 offsets.csv（检查 -o 参数是否生效）")
        for f in ("lines_a0.dxf", "lines_a0.png"):
            if not os.path.exists(os.path.join(out, f)):
                return dict(ok=False, detail=f"重跑后没有生成 {f}")
        tab2, err = read_offsets(off)
        if tab2 is None:
            return dict(ok=False, detail=f"重跑生成的 offsets.csv 格式不对：{err}")
        if submitted_table is None:
            return dict(ok=True, detail="重跑成功（提交的 offsets.csv 无法解析，未比对）")
        diff = max(abs(tab2[i][k] - submitted_table[i][k]) * 1000.0
                   for i in range(21) for k in range(6))
        ok = diff <= RERUN_LIMIT_MM
        return dict(ok=ok, detail="" if ok else f"重跑结果与提交不一致（最大差 {diff:.2f} mm）",
                    diff_mm=round(diff, 3))


def check_repo(target_dir, truth_path=None, model_path=None, group="",
               ship_type="", rerun=False, do_readme=True, subdir="out", exe=None,
               verify_truths=None):
    items = []

    def add(name, ok, detail=""):
        items.append(dict(item=name, ok=bool(ok), detail=detail))

    out_dir = os.path.join(target_dir, subdir)
    if not os.path.isdir(out_dir):
        out_dir = target_dir
    dxf = os.path.join(out_dir, "lines_a0.dxf")
    png = os.path.join(out_dir, "lines_a0.png")
    off = os.path.join(out_dir, "offsets.csv")
    readme = os.path.join(target_dir, "README.md")

    add("文件 lines_a0.dxf", os.path.exists(dxf))
    add("文件 lines_a0.png", os.path.exists(png))
    add("文件 offsets.csv", os.path.exists(off))

    truth_tab = params = None
    if truth_path:
        _, _, truth_tab, params = read_truth(truth_path)

    table, err = (read_offsets(off) if os.path.exists(off) else (None, "文件不存在"))
    add("型值表格式 21×6", table is not None, err)
    off_res = check_offsets(table, truth_tab)
    if truth_tab is not None and table is not None:
        ok = off_res["ok_acc"]
        detail = (f"MAE={off_res['mae_mm']} mm（≤{MAE_LIMIT_MM}），"
                  f"最大={off_res['max_mm']} mm（≤{MAX_LIMIT_MM}），最差点 {off_res['max_at']}")
        add("型值表精度", ok, detail)

    dxf_res = check_dxf(dxf, group) if os.path.exists(dxf) else dict(ok=False, detail="文件不存在")
    add("DXF 图面", dxf_res["ok"], dxf_res["detail"])
    png_res = check_png(png) if os.path.exists(png) else dict(ok=False, detail="文件不存在")
    add("PNG 预览", png_res["ok"], png_res["detail"])
    if do_readme:
        rm = check_readme(readme)
        add("README", rm["ok"], rm["detail"])
        rp = check_report(target_dir)
        add("课程设计报告", rp["ok"], rp["detail"])
        vr = check_verify(target_dir, verify_truths, group)
        add("验证模型输出", vr["ok"], vr["detail"])
    if rerun:
        if not model_path:
            add("发行版重跑", False, "未提供 --model，无法重跑")
        elif not exe:
            add("发行版重跑", False, "未提供 --exe（发行版入口 hull2lines.exe / .bat）")
        else:
            rr = run_rerun(exe, model_path, params, group, ship_type, table)
            add("发行版重跑", rr["ok"], rr["detail"])

    n_pass = sum(1 for it in items if it["ok"])
    return dict(target=target_dir, n_pass=n_pass, n_total=len(items),
                verdict="通过" if n_pass == len(items) else "未通过",
                items=items, offsets=off_res, dxf=dxf_res, png=png_res)


def print_result(res):
    print(f"\n=== {res['target']}  →  {res['verdict']}（{res['n_pass']}/{res['n_total']}） ===")
    for it in res["items"]:
        print(f"  [{'OK' if it['ok'] else 'XX'}] {it['item']}" + (f" — {it['detail']}" if it["detail"] else ""))


def batch(repos_dir, assignments, truth_dir, report_path, rerun, models_dir, subdir="out", release_dir=None):
    rows = []
    with open(assignments, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["cls"] == "备用":
                continue
            rows.append(r)
    out_rows = []
    for r in rows:
        g = r["group"]
        cand = [os.path.join(repos_dir, g)]
        if os.path.isdir(repos_dir):
            for d in os.listdir(repos_dir):
                if d.startswith(g) and os.path.isdir(os.path.join(repos_dir, d)):
                    cand.append(os.path.join(repos_dir, d))
        repo = next((c for c in cand if os.path.isdir(c)), None)
        if repo is None:
            print(f"{g}: 找不到仓库目录，跳过")
            continue
        truth = os.path.join(truth_dir, r["model_id"] + ".csv")
        model = None
        if models_dir:
            mf = (r.get("model_file") or "").strip()
            if mf and not mf.endswith("/"):
                model = mf if os.path.isabs(mf) else os.path.join(models_dir, mf)
            else:
                model = os.path.join(models_dir, r["model_id"] + ".stl")
        vtruths = []
        if truth_dir:
            for vid in ("fish_10", "bulk_10"):
                vp = os.path.join(truth_dir, vid + ".csv")
                if os.path.exists(vp):
                    vtruths.append((vid, vp))
        exe = None
        if release_dir:
            cands = [os.path.join(release_dir, g)] + [
                os.path.join(release_dir, d) for d in (os.listdir(release_dir) if os.path.isdir(release_dir) else [])
                if d.startswith(g) and os.path.isdir(os.path.join(release_dir, d))]
            rel = next((c for c in cands if os.path.isdir(c)), None)
            exe = find_entry(rel) if rel else None
        res = check_repo(repo, truth_path=truth, model_path=model, group=g,
                         ship_type=r["type_cn"], rerun=rerun, subdir=subdir, exe=exe,
                         verify_truths=vtruths)
        failed = "；".join(it["item"] for it in res["items"] if not it["ok"])
        out_rows.append(dict(group=g, model_id=r["model_id"], type_cn=r["type_cn"],
                             difficulty=r["difficulty"], verdict=res["verdict"],
                             n_pass=f"{res['n_pass']}/{res['n_total']}",
                             mae_mm=res["offsets"].get("mae_mm"),
                             max_mm=res["offsets"].get("max_mm"),
                             failed=failed))
        print(f"{g}  {r['model_id']:<10} {res['verdict']}  {res['n_pass']}/{res['n_total']}  "
              f"MAE={res['offsets'].get('mae_mm')}  MAX={res['offsets'].get('max_mm')}  {failed}")
    if report_path and out_rows:
        with open(report_path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
            w.writeheader()
            w.writerows(out_rows)
        print("batch report →", report_path)
    return out_rows


def main():
    ap = argparse.ArgumentParser(description="cadcam26 自动验收")
    ap.add_argument("target", nargs="?", default=".", help="学生仓库目录（或直接是 out 目录）")
    ap.add_argument("--truth", default=None, help="真值型值表 csv（教师端）")
    ap.add_argument("--verify-truth-dir", default=None, help="验证模型真值目录（含 fish_10.csv、bulk_10.csv）")
    ap.add_argument("--model", default=None, help="模型文件路径（本组分到的格式，配合 --rerun）")
    ap.add_argument("--exe", default=None, help="Windows 发行版入口（hull2lines.exe 或 .bat），配合 --rerun")
    ap.add_argument("--release-dir", default=None, help="批量模式：各组发行版解压目录的根目录（g01、g02…）")
    ap.add_argument("--rerun", action="store_true", help="用发行版入口重跑，检查可复现")
    ap.add_argument("--group", default="", help="组号（检查标题栏文字）")
    ap.add_argument("--ship-type", default="", help="船型（重跑时传给 hull2lines.py）")
    ap.add_argument("--json", default=None, help="把结果写成 json")
    ap.add_argument("--subdir", default="out", help="输出子目录名，默认 out（盲测时可用 out_blind）")
    ap.add_argument("--batch", default=None, metavar="REPOS_DIR", help="批量模式：仓库根目录")
    ap.add_argument("--assignments", default=None)
    ap.add_argument("--truth-dir", default=None)
    ap.add_argument("--models-dir", default=None)
    ap.add_argument("--report", default=None)
    a = ap.parse_args()

    if a.batch:
        batch(a.batch, a.assignments, a.truth_dir, a.report, a.rerun, a.models_dir, a.subdir, a.release_dir)
        return

    vtruths = []
    if a.verify_truth_dir:
        for vid in ("fish_10", "bulk_10"):
            vp = os.path.join(a.verify_truth_dir, vid + ".csv")
            if os.path.exists(vp):
                vtruths.append((vid, vp))
    res = check_repo(a.target, truth_path=a.truth, model_path=a.model, group=a.group,
                     ship_type=a.ship_type, rerun=a.rerun, subdir=a.subdir, exe=a.exe,
                     verify_truths=vtruths)
    print_result(res)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
    sys.exit(0 if res["verdict"] == "通过" else 1)


if __name__ == "__main__":
    main()
