# 型线图生成工具（独立版）

## 快捷入口

- **桌面 `型线图生成工具.exe`**：双击直接打开全中文图形界面，无需安装 Python 或任何依赖。
  启动后已自动载入 g23 散货船预设（模型、输出目录、Lpp/B/D/d/Cb、组号、船型），
  点「生成型线图 / 型值表 / 3D模型」即可一次生成型线图、型值表与 3D 船体模型。
- **项目内 `一键生成型线图.bat`**：双击跳过界面，直接对 `models/g23_bulk_01.stl`
  按 g23 主尺度生成到 `out_gui/` 并自动打开该目录，适合固定模型快速出图。
- 若桌面快捷入口丢失，直接双击项目内 `型线图生成工具.exe` 即可（两者指向同一程序）。

## 操作步骤（图形界面）

1. 默认已载入 g23 预设；换模型时**直接拖入上方虚线框**，或点击该区域选择 `.stl / .ply / .obj / .off / .3mf`。
2. 点「选择文件夹」指定输出目录（默认 `out_gui`）。
3. 主尺度单位为 **m**；可全部留空，程序自动从模型量取并估算 Cb。老师给定主尺度时直接填写或点「恢复 g23 预设」。
4. 可配置「站数」（默认 21）、「水线(m)」（逗号分隔，留空自动生成 6 条）、「单位」（auto / m / mm，auto 自动识别模型坐标单位）。
5. 勾选项：「船首方向相反」（X 轴镜像，适用于船首朝 -X 的模型）、「拖入后自动生成」、「完成后打开文件夹」、「生成3D模型与预览」。
6. 点「生成型线图 / 型值表 / 3D模型」，完成后点「打开输出文件夹」或「查看3D预览」。

输出文件（单位见说明）：
- `lines_a0.dxf` — A0（1189×841 mm）幅面 1:100 型线图，单位 mm，含图框、标题栏（型线图 / 组号 / 船型）、
  主尺度表、21×6 型值表及 STATION / WATERLINE / BUTTOCK / CENTER / TEXT / TABLE / FRAME 图层，可用 AutoCAD / 中望 CAD 打开
- `lines_a0.png` — 白底预览图，2000×1414 px
- `offsets.csv` — 站 × 水线右舷半宽型值表（单位 m，4 位小数）
- `hull_3d.obj` / `hull_3d.stl` — 由型线/型值表放样反建的 3D 船体网格（左右舷 + 船底 + 甲板 + 艏艉封板，单位 mm），可导入 CAD / 3D 打印软件
- `hull_3d.png` — 3D 船体等轴测预览图

已验证：独立版对 `models/g23_bulk_01.stl` 生成的 `offsets.csv` 与主程序 `out/offsets.csv`
逐格完全一致（最大差 0.0000 mm），DXF/PNG 均通过 `check.py` 检查；导出的 OBJ/STL 可被程序自身重新读回（294 顶点 / 584 三角面）。

## 给维护者（重新打包）

源码：`hull2lines_app.py`。界面用 tkinter + windnd（拖放），DXF 由内置 R12 写入器生成（GBK 中文 + `$DWGCODEPAGE=ANSI_936`），
3D 网格放样与预览、2D 预览图用 Pillow，不依赖 numpy / matplotlib / ezdxf。

```bash
pip install pillow windnd pyinstaller
python -m PyInstaller --onefile --windowed --name "型线图生成工具" --clean --noconfirm hull2lines_app.py
# 产物 dist/型线图生成工具.exe → 复制到项目根目录（与 models/ 同级）即可
```

命令行模式（供脚本调用，主尺度单位 m）：

```bash
型线图生成工具.exe --cli <模型.stl|ply|obj|off|3mf> -o <输出目录> \
    [--lpp 80.0 --b 13.2 --depth 6.0 --draft 4.86 --cb 0.7619 \
     --stations 21 --waterlines "1,2,3,4.86" --unit auto \
     --reverse-bow --open-after --no-3d --group g23 --ship-type 散货船]
```

## 算法说明

- 平面剖切逐边线性插值；线段按 0.05 mm 容差空间哈希拼接成折线。
- 闭合水线轮廓用鞋带公式求面积，沿 z 积分得排水体积，反算 Cb。
- 吃水默认取型深 80%，可用界面或 `--draft` 覆盖；米制输入在内部统一换算为模型单位 mm。
- 型值表取右舷半宽，默认 21 站 × 6 水线，mm → m 保留 4 位小数。
- 3D 模型：按「站 × 水线」网格插值半宽，放样出左右舷曲面并以船底、甲板、艏艉封板封闭，统一外法向后输出 OBJ / ASCII STL，并用画家算法渲染等轴测预览图。

## 已知限制

- 自动量测把 x 全跨度当 Lpp、y 全跨度当 B、z 全跨度当型深；若模型含甲板室或艏部突出，请用参数覆盖。
- 3D 网格由离散型值表放样得到，精细程度受站数/水线数限制；艏艉尖端处可能因网格离散出现局部起伏，可增大站数改善。
- exe 为 Windows 64 位；其他系统请用源码运行（`python hull2lines_app.py`）。
