# g23 · 散货船 · 型线图自动生成程序

《船舶CAD/CAM课程设计》题目「由三维船体模型生成 A0 型线图」的程序实现。

## 1. 组号与分工

- 组号：g23　班级：二班　船型：散货船
- 模型文件：`models/g23_bulk_01.stl`（ASCII 文本 STL，单位 mm）
- 主尺度：Lpp = 80.0 m，B = 13.2 m，D = 6.0 m，d = 4.86 m，Cb = 0.7619
- Gitee 仓库地址：https://gitee.com/hhhccccyyy/cadcam26-g23

| 姓名 | 学号 | 负责内容 | 对应文件或函数 |
|---|---|---|---|
| 张三 | （待填） | 模型读取、平面剖切、线段拼接、型值表提取 | `geom.py`、`hull2lines.py` 的 `chain_segments` / `build_curves` / `extract_offsets` |
| 李四 | （待填） | A0 成图、命令行与发行版、自检与报告 | `cadframe.py`、`hull2lines.py` 的 `draw_lines_plan`、`check.py`、`selfcheck.py` |

## 2. 开发语言与程序形式

- 开发语言：Python 3.10+
- 程序形式：CLI 命令行程序，同时提供 Windows 发行版入口 `hull2lines.exe`
- 依赖：`numpy`、`matplotlib`、`ezdxf`

## 3. 构建与运行

### 3.1 从源码运行

```bash
pip install numpy matplotlib ezdxf
python hull2lines.py models/g23_bulk_01.stl -o out --group g23 --ship-type 散货船 \
    --lpp 80.0 --b 13.2 --depth 6.0 --draft 4.86 --cb 0.7619
```

### 3.2 发行版启动

从 Gitee Releases 下载 `hull2lines-v1.0-win64.zip`，解压后：

```text
hull2lines.exe <模型文件> -o <输出目录> --group g23 --ship-type 散货船 \
    --lpp 80.0 --b 13.2 --depth 6.0 --draft 4.86
```

系统要求：Windows 10/11 64 位，无需安装 Python 或任何运行库。

### 3.3 图形界面快捷入口（无需 Python）

桌面 `型线图生成工具.exe` 为独立版 GUI 入口（符号链接指向项目内同名 exe），启动后已预设 g23 散货船模型与主尺度；支持拖放模型、拖入后自动生成、船首方向相反、自定义站数/水线/单位、完成后打开文件夹，并可由型线放样重建 3D 船体模型（`hull_3d.obj` / `hull_3d.stl` / `hull_3d.png`）。项目内 `一键生成型线图.bat` 可跳过界面直接生成到 `out_gui/` 并打开目录。详见 `README_独立版.md`。

### 3.4 命令行参数（验收入口）

| 参数 | 含义 |
|---|---|
| 第 1 个参数 | 船体模型文件路径，支持 stl / obj / ply / off / 3mf |
| `-o` | 输出目录，不存在时自动创建 |
| `--group` | 组号，写入标题栏 |
| `--ship-type` | 船型，写入标题栏 |
| `--lpp` / `--b` / `--depth` / `--draft` | 主尺度，单位 m |
| `--cb`（可选） | 方形系数，写入主尺度表 |
| `--members` / `--date`（可选） | 成员姓名、日期，写入标题栏 |

本组命令：

```text
hull2lines.exe models/g23_bulk_01.stl -o out --group g23 --ship-type 散货船 --lpp 80.0 --b 13.2 --depth 6.0 --draft 4.86 --cb 0.7619 --members "张三 李四" --date 2026-12-21
```

## 4. 输出文件

| 文件 | 内容 |
|---|---|
| `out/lines_a0.dxf` | A0（1189×841 mm）型线图：三视图、图框标题栏、站号/水线号、型值表、主尺度表，mm 单位，六个必需图层齐全 |
| `out/lines_a0.png` | 白底预览图，约 3370×2384 px |
| `out/offsets.csv` | 21 站 × 6 水线半宽，单位 m，4 位小数 |
| `out_verify/` | 验证模型 `models/verify_bulk_10_stl_ascii.stl` 的同样三个输出 |

## 5. 验证模型输出

```text
hull2lines.exe models/verify_bulk_10_stl_ascii.stl -o out_verify --group g23 --ship-type 散货船 --lpp 68.4 --b 11.3 --depth 5.9 --draft 4.74 --cb 0.7622
```

验证模型为散货船 bulk_10，主尺度与本组不同，用于证明参数确实从命令行读入而非写死。

## 6. 自检结果

```text
python check.py .
[OK] 文件 lines_a0.dxf / lines_a0.png / offsets.csv
[OK] 型值表格式 21×6
[OK] DXF 图面（A0、mm、图层实体数、标题栏文字）
[OK] PNG 预览（≥2000×1400）
[OK] 验证模型输出三文件齐全

python selfcheck.py models/g23_bulk_01.stl --lpp 80.0 --draft 4.86 --csv out/offsets.csv
[互校] 站线法 vs 水线法：MAE = 0.001 mm，最大 = 0.007 mm
[一致] 提交 offsets.csv vs 站线法：MAE = 0.023 mm，最大 = 0.050 mm
```

## 7. 已知问题 / 未完成部分

- 学生包未提供教师真值表，`selfcheck.py` 用两条独立剖切路径互校代替；最终精度以教师端比对为准。
- 站线/水线相交在艏艉尖端处对网格离散较敏感，最大误差通常出现在真值接近 0 的位置。
- 目前只实现了 CLI；GUI 交互调参为选做，未做。
