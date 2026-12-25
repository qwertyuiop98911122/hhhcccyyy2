# -*- coding: utf-8 -*-
"""
cadframe.py —— A0 图框 / 标题栏 / 图层模板（starter 已给，直接用）

用法：
    import cadframe
    doc, msp = cadframe.new_a0_doc({
        "group": "g01", "ship_type": "散货船", "drawing_name": "型线图",
        "scale": "1:100", "members": "张三 李四", "date": "2026-12-21",
    })
    #  ... 你们往 msp 里画三视图（记得 dxfattribs={"layer": "OUTLINE"} 等）...
    doc.saveas("out/lines_a0.dxf")
    cadframe.export_png(doc, "out/lines_a0.png")

已给内容：
  A0 幅面 1189 × 841（mm），内框四周缩 20；右下角标题栏 180 × 56；
  已建好图层：FRAME / OUTLINE / WATERLINE / STATION / BUTTOCK / CENTER / TEXT / DIM / TABLE
  add_main_particulars(msp, x, y, {...})  主尺度表（可选，直接调用）
  export_png(doc, path, dpi=72)           把 DXF 渲染成白底 PNG 预览

图层约定（验收会查 STATION / WATERLINE / BUTTOCK / CENTER / TEXT / TABLE 六个）：
  站线（横剖线图里的横剖线）     → STATION
  水线（半宽水线图）             → WATERLINE
  纵剖线（纵剖线图）             → BUTTOCK
  中心线/基线/水线基准线         → CENTER
  文字、站号、水线号、图名       → TEXT
  型值表、主尺度表               → TABLE
  加粗轮廓线（甲板边线等，可选） → OUTLINE
  尺寸标注（选做）               → DIM
"""
import ezdxf
from ezdxf import units

A0_W, A0_H = 1189.0, 841.0
MARGIN = 20.0
TB_W, TB_H = 180.0, 56.0

# 图层名: (ACI 颜色, 线型, 线宽 1/100 mm)
LAYERS = {
    "FRAME": (7, "CONTINUOUS", 50),
    "OUTLINE": (7, "CONTINUOUS", 35),
    "WATERLINE": (4, "CONTINUOUS", 25),
    "STATION": (3, "CONTINUOUS", 25),
    "BUTTOCK": (6, "CONTINUOUS", 25),
    "CENTER": (1, "CENTER", 18),
    "TEXT": (7, "CONTINUOUS", 18),
    "DIM": (2, "CONTINUOUS", 18),
    "TABLE": (8, "CONTINUOUS", 18),
}
REQUIRED_LAYERS = ["STATION", "WATERLINE", "BUTTOCK", "CENTER", "TEXT", "TABLE"]


def _text_style(doc):
    if "CN" not in doc.styles:
        doc.styles.add("CN", font="simsun.ttc")
    return "CN"


def add_text(msp, text, x, y, height=3.5, layer="TEXT", align="left", style="CN"):
    """加一行文字（height 为字高 mm）。align: left / center / right。"""
    e = msp.add_text(text, height=height,
                     dxfattribs={"layer": layer, "style": style})
    if align == "center":
        e.set_placement((x, y), align=ezdxf.enums.TextEntityAlignment.CENTER)
    elif align == "right":
        e.set_placement((x, y), align=ezdxf.enums.TextEntityAlignment.RIGHT)
    else:
        e.set_placement((x, y))
    return e


def new_a0_doc(info=None):
    """新建 A0 图纸：图层 + 图框 + 标题栏。返回 (doc, msp)。"""
    info = dict(info or {})
    doc = ezdxf.new("R2010", setup=True)
    doc.units = units.MM
    doc.header["$MEASUREMENT"] = 1
    doc.header["$LTSCALE"] = 5.0
    _text_style(doc)

    for name, (color, lt, lw) in LAYERS.items():
        if name not in doc.layers:
            doc.layers.add(name, color=color, linetype=lt, lineweight=lw)

    msp = doc.modelspace()
    # 外框 + 内框
    msp.add_lwpolyline([(0, 0), (A0_W, 0), (A0_W, A0_H), (0, A0_H)], close=True,
                       dxfattribs={"layer": "FRAME", "lineweight": 25})
    msp.add_lwpolyline([(MARGIN, MARGIN), (A0_W - MARGIN, MARGIN),
                        (A0_W - MARGIN, A0_H - MARGIN), (MARGIN, A0_H - MARGIN)],
                       close=True, dxfattribs={"layer": "FRAME", "lineweight": 50})

    # 标题栏（右下角，贴内框）
    x1, y1 = A0_W - MARGIN, MARGIN
    x0, y0 = x1 - TB_W, y1
    x3, y3 = x1, y1 + TB_H
    msp.add_lwpolyline([(x0, y0), (x3, y0), (x3, y3), (x0, y3)], close=True,
                       dxfattribs={"layer": "FRAME", "lineweight": 50})
    cols = [x0 + 44, x0 + 88, x0 + 132]
    rows = [y0 + TB_H / 3, y0 + 2 * TB_H / 3]
    for x in cols:
        msp.add_line((x, y0), (x, y3), dxfattribs={"layer": "FRAME"})
    for y in rows:
        msp.add_line((x0, y), (x3, y), dxfattribs={"layer": "FRAME"})

    def cell(c, r, text, height=3.0, bold=False):
        cx = [x0, cols[0], cols[1], cols[2]][c]
        cw = [44, 44, 44, 48][c]
        cy = [y0 + TB_H / 6, y0 + TB_H / 2, y0 + 5 * TB_H / 6][r]
        add_text(msp, text, cx + cw / 2, cy, height=height, layer="TEXT", align="center")

    cell(0, 2, "图  名", 3.0)
    cell(1, 2, info.get("drawing_name", "型线图"), 4.5)
    cell(2, 2, "比  例", 3.0)
    cell(3, 2, info.get("scale", "1:100"), 3.5)
    cell(0, 1, "组  号", 3.0)
    cell(1, 1, info.get("group", ""), 3.5)
    cell(2, 1, "船  型", 3.0)
    cell(3, 1, info.get("ship_type", ""), 3.5)
    cell(0, 0, "设  计", 3.0)
    cell(1, 0, info.get("members", ""), 3.2)
    cell(2, 0, "日  期", 3.0)
    cell(3, 0, info.get("date", ""), 3.5)
    return doc, msp


def add_main_particulars(msp, x, y, data):
    """主尺度表（可选）：data 例 {"Lpp": 80.0, "B": 13.2, "D": 6.0, "d": 4.86, "Cb": 0.762}
    画在左上角 (x, y) 为表格左上角，单位 mm。"""
    rows = [("主尺度", ""), ("垂线间长 Lpp", f"{data['Lpp']:.2f} m"),
            ("型宽 B", f"{data['B']:.2f} m"), ("型深 D", f"{data['D']:.2f} m"),
            ("设计吃水 d", f"{data['d']:.2f} m"), ("方形系数 Cb", f"{data.get('Cb', 0):.3f}")]
    w1, w2, rh = 46.0, 38.0, 6.5
    w = w1 + w2
    h = rh * len(rows)
    for i in range(len(rows) + 1):
        msp.add_line((x, y - i * rh), (x + w, y - i * rh), dxfattribs={"layer": "TABLE"})
    for xx in (x, x + w1, x + w):
        msp.add_line((xx, y), (xx, y - h), dxfattribs={"layer": "TABLE"})
    for i, (k, v) in enumerate(rows):
        cy = y - (i + 0.5) * rh
        add_text(msp, k, x + w1 / 2, cy, height=2.8, layer="TABLE", align="center")
        add_text(msp, v, x + w1 + w2 / 2, cy, height=2.8, layer="TABLE", align="center")


def export_png(doc, path, dpi=72):
    """把图纸渲染成白底 PNG（不需要装 CAD）。A0 @72dpi ≈ 3370 × 2384 px。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import matplotlib as mpl_draw

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "SimSun", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    mpl_draw.qsave(doc.modelspace(), path, bg="#FFFFFF", dpi=dpi,
                   size_inches=(A0_W / 25.4, A0_H / 25.4))
