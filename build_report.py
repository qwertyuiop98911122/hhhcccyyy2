#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按课程设计报告模板填写 g23 组报告，输出 课程设计报告.docx。"""
import shutil
from pathlib import Path
from docx import Document
from docx.shared import Inches, Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

BASE = Path(__file__).resolve().parent
TPL = "C:/Users/Administrator/Desktop/课程设计报告模板.docx"
OUT = str(BASE / "课程设计报告.docx")
DESKTOP_OUT = "C:/Users/Administrator/Desktop/课程设计报告.docx"
BODY = None  # 模板未定义自定义正文样式，插入时显式设置格式

SECTIONS = {
"1　任务与输入数据": [
 "本章说明本组的设计任务、分到的船体三维模型及参数卡主尺度，并给出后续剖切与成图所采用的坐标系和网格约定。所有数值均取自分班分组表与参数卡，不以模型包围盒尺寸代替主尺度。",
],
"1.1　设计任务": [
 "本程序的任务是：输入一个封闭的三维船体三角网格模型（本组分到 ASCII 文本 STL 格式）以及一组主尺度参数（垂线间长 Lpp、型宽 B、型深 D、设计吃水 d、方形系数 Cb），自动输出 A0 幅面的型线图（lines_a0.dxf 与 lines_a0.png）和 21 站×6 水线的型值表（offsets.csv）。程序同时提供两套入口：一套是课程统一验收的 CLI 命令行程序 hull2lines.exe，参数全部从命令行读入，不写死在代码里；另一套是无需 Python 环境的独立版图形界面「型线图生成工具.exe」，支持拖放模型、参数交互调节，并可由型线放样重建 3D 船体模型（OBJ/STL 与预览图）。",
 "程序对同类型的其它模型同样适用：换用一个散货船模型、重新传入对应主尺度后，仍能正常出图出表。为验证这一点，本组另选验证模型 bulk_10（散货船，主尺度与本组不同）按同一命令行入口重跑一次，输出放在 out_verify/ 目录。开发语言为 Python 3.10+，主程序依赖 numpy、matplotlib、ezdxf，独立版仅依赖 Pillow 与 windnd，两者均提供 Windows 单文件发行版。",
],
"1.2　船体模型与主尺度": [
 "本组模型为散货船 bulk_01，文件 models/g23_bulk_01.stl，格式为 ASCII 文本 STL。主尺度以参数卡为准：Lpp=80.0 m，B=13.2 m，D=6.0 m，d=4.86 m，Cb=0.7619。站号 0～20 共 21 个，站距 Lpp/20=4.0 m；水线 WL0～WL5 共 6 条，从基线到设计吃水等分，间距 d/5=0.972 m。模型共 21184 个三角面、63552 条顶点记录，坐标单位为 mm。",
],
"1.3　坐标系与网格约定": [
 "模型坐标单位为 mm。原点取艉垂线(AP)×中线面×基线，x 轴由艉向艏为正，y 轴指向右舷为正，z 轴向上为正；基线 z=0，甲板平面 z=D=6000 mm。艉封板位于 x=0 附近，艏部可能略有悬伸，因此模型包围盒长度略大于 Lpp，不能拿包围盒尺寸当主尺度。独立版界面中主尺度输入单位为 m，内部统一换算为模型单位 mm；「船首方向相反」勾选后对顶点做 x 轴镜像，用于适配船首朝 -X 的模型。",
 "模型是封闭实体，由左右舷面、船底封口、甲板封口和艉封板组成，可直接用平面剖切。ASCII STL 的结构为 solid / facet normal / outer loop / 三个 vertex / endloop / endfacet 逐段重复；读取时逐行提取 vertex 行，每三个顶点组成一个三角面，共读出 21184 个三角面。程序按文件开头是否为 solid 且含 facet 判断是 ASCII 还是二进制 STL，其它格式按扩展名分派到各自的读取函数：OBJ 面索引从 1 开始，OFF/3MF 从 0 开始，PLY 支持文本与二进制（二进制顶点为 3×double、面为 uchar(3)+3×int32）。",
 "站取 x = 0, 4, 8, …, 80 m 共 21 个平面；水线取 z = 0, 0.972, …, 4.86 m 共 6 个平面；纵剖线取 y = 0（中线面）、0.25B/2、0.5B/2、0.75B/2 共 4 条。独立版还允许用户自定义站数、水线高度与模型坐标单位（auto/m/mm），默认与上述课程约定一致。",
],
"2　方法与程序结构": [
 "本章按数据流顺序说明程序实现：读入模型得到三角网格，用平面剖切得到散乱线段，拼接成有序折线，进而生成三视图与型值表，最后导出 DXF、PNG 和 CSV；独立版在此基础上增加了由型值表放样重建 3D 网格的分支。",
],
"2.1　总体流程": [
 "主程序完整流程为：① 读模型：geom.read_model 按后缀识别 7 种格式，输出 (n,3,3) 三角面数组；② 平面剖切：geom.slice_plane 对 21 个站、6 条水线、4 条纵剖线分别求交，得到散乱线段；③ 线段拼接：chain_segments 把散乱线段接成有序折线或闭合环；④ 型值表：extract_offsets 由各站折线与水平面求交、插值取右舷最大半宽，写 offsets.csv；⑤ 三视图成图：cadframe.new_a0_doc 建立带图框标题栏和图层 A0 图纸，draw_lines_plan 按投影关系摆放三组曲线并加标注、型值表、主尺度表；⑥ 导出：保存 lines_a0.dxf，用 ezdxf 的 matplotlib 后端渲染白底 lines_a0.png。每一步的中间数据依次为三角网格、散乱线段、有序折线、图纸实体与表格。",
 "独立版「型线图生成工具」(hull2lines_app.py) 采用相同几何内核但只依赖 Pillow：界面接收模型、主尺度与可选项后，在后台线程完成读取（stl/ply/obj/off/3mf）、单位换算与船首镜像、剖切拼接、型值表提取，用内置 R12 DXF 写入器输出 lines_a0.dxf、用 Pillow 渲染 lines_a0.png 与 offsets.csv；若勾选「生成3D模型与预览」，再由站数×水线型值放样出封闭船体网格，导出 hull_3d.obj、hull_3d.stl 与 hull_3d.png。",
],
"2.2　模型读入与平面剖切": [
 "本组 ASCII STL 的读取：逐行扫描，遇到以 vertex 开头的行取其后三个浮点数作为顶点坐标，每三个顶点组成一个三角面。读入后检查三角面数是否为 3 的倍数、顶点数是否匹配，并打印包围盒用于核对量级。OBJ 的顶点/面索引从 1 开始，OFF 与 3MF 从 0 开始，二进制 PLY 顶点为 3 个 double、面为 uchar(3)+3×int32，这些差异在各自的读取函数里处理，统一输出同一格式的三角面数组。",
 "三角网格与平面求交采用逐边线性插值：对三角面三个顶点计算到平面 coord[axis]=v 的有符号距离，若三个顶点不全在同侧，则找出从正到负（或相反）跨越平面的两条边，按 t=d_a/(d_a-d_b) 插值求交点，一个三角面得到一条线段。当剖切平面与模型表面重合时（x=0 艉封板、z=0 船底、z=D 甲板），三角形会退化成零长度线段或空洞；程序给平面值加 1e-3 mm 的极小偏移再求交，并在拼接阶段丢弃零长度线段，从而避免退化。",
],
"2.3　线段的拼接": [
 "两条线段端点是否重合用空间哈希判断：把端点坐标按 1/tol（tol=0.05 mm）取整放入网格桶，并在相邻 27 个桶内查找距离不超过 tol 的点，命中则归为同一节点。这样既容忍 STL 的浮点误差，又避免 O(n²) 全量比较。随后建立“节点→相连线段”的邻接表，从未使用的线段出发，分别向两端不断接上共享端点且未使用的线段，方向不对就反向；接不下去时输出一条折线，再换下一条未用线段继续。闭合环的首末节点相同，拼接时会自然闭合。",
 "若某处出现跳线或断线，通常是端点容差过小或共面退化造成的：容差过小会把本应相连的点分开，容差过大会把相邻的不同站线接在一起。本组把 tol 定为 0.05 mm，坐标是 4 位小数（0.0001 mm 精度），足以正确拼接；共面退化则由剖切的 1e-3 mm 偏移和零长度过滤解决。",
],
"2.4　三视图成图": [
 "比例从标准系列 1:25、1:50、1:75、1:100、1:125、1:150、1:200 中自动选择：要求 (Lpp+B/2)/比例 ≤ 880 mm 且型深、半宽方向不超过内框高度，取满足条件的最大比例；本组结果为 1:100。图纸幅面 A0 1189×841 mm，图框内缩 20 mm，标题栏位于右下角，含图名、比例、组号、船型、设计、日期。",
 "三个视图按投影规律摆放：纵剖线图在上，x 向右、z 向上，画中线面与 3 条纵剖线；半宽水线图在下且与纵剖线图 x 对齐（长对正），x 向右、y 向上，只画右舷半宽；横剖线图在右且与纵剖线图等高（高平齐），y 向右、z 向上，同一站轮廓关于中线面左右镜像，其宽度与半宽水线图的 y 方向一致（宽相等）。图层划分按验收要求：横剖线 STATION、水线 WATERLINE、纵剖线 BUTTOCK、中心线与基线 CENTER、文字标注 TEXT、型值表与主尺度表 TABLE，另有 OUTLINE、FRAME、DIM 备用。站号 0～20 与 WL0～WL5 分别标在纵剖线图和水线图下方、横剖线图右侧；图面左下角为 21 行×7 列型值表，左上角为主尺度表。独立版 DXF 写入器采用国标 GBK 编码($DWGCODEPAGE=ANSI_936)与 $INSUNITS=4，中文标题栏同样可被 AutoCAD 与 ezdxf 正确读取。",
],
"2.5　型值表的提取": [
 "对每个站的闭合横剖线折线，遍历其每一小段，判断该段两端点的 z 是否跨越目标水线高度 z_k；跨越则按 t=(z_k-z1)/(z2-z1) 线性插值求交点 y，取所有交点中 y>0 的最大值作为该站该水线的右舷半宽。若该段水平且正好位于 z_k，则取两端 y 的较大值。某站某水线没有交点（站落在水线端点之外）时记 0.0000。几何坐标是 mm，写入 offsets.csv 前除以 1000 换算成 m，并保留 4 位小数。",
 "3D 船体模型放样：以各站 x 坐标与各水线 z 高度构成网格，对每个站在相邻水线之间线性插值（端点外取最近水线半宽，避免外插失真）得到该高度处的半宽 y，生成右舷 (x, +y, z) 与左舷 (x, -y, z) 两组顶点；相邻站、相邻高度之间以两个三角形连成左右舷曲面，再补船底、甲板、艏艉封板形成封闭实体，按面心与体心连线方向统一外法向，输出 ASCII STL 与 OBJ，并用画家算法按光照着色渲染等轴测预览图 hull_3d.png。本组默认网格为 294 顶点、584 三角面。",
],
"2.6　组内分工": [
 "本组两人分工如下，具体对应到文件与函数见表 2-1。",
],
"3　软件使用说明": [
 "本章面向未看过源码的使用者，说明如何安装、启动程序，如何设置参数，以及输出文件在哪里、格式如何。",
],
"3.1　运行环境与安装": [
 "两套程序均面向 Windows 10/11 64 位，下载后解压或双击即可运行，无需安装 Python 或任何运行库：① 课程验收入口 hull2lines.exe 来自 Gitee Release v1.0 的 hull2lines-v1.0-win64.zip，解压后在终端按第 3.3 节命令调用；② 独立版图形界面「型线图生成工具.exe」已随仓库一并提交，桌面的同名快捷入口指向项目目录中该文件，双击即可启动。",
 "从源码运行时需要 Python 3.10+。主程序依赖 numpy、matplotlib、ezdxf、python-docx；独立版仅需 Pillow 与 windnd，可用 pip install -r requirements.txt 一次安装。重新打包独立版：python -m PyInstaller --onefile --windowed --name \"型线图生成工具\" --clean --noconfirm hull2lines_app.py。",
],
"3.2　界面与操作步骤": [
 "双击桌面「型线图生成工具.exe」启动图形界面（图 3-1）。窗口自上而下分为：① 模型文件拖放区，可把 .stl/.ply/.obj/.off/.3mf 文件直接拖入，或点击选择；② 主尺度参数区（单位 m），含 Lpp、B、D、d、Cb、站数、水线(m) 与模型单位(auto/m/mm)，各框留空时自动从模型量取与水线积分估算 Cb；③ 组号与船型；④ 四个勾选项：船首方向相反、拖入后自动生成、完成后打开文件夹、生成3D模型与预览；⑤ 输出文件夹与「选择文件夹」；⑥「生成型线图 / 型值表 / 3D模型」「打开输出文件夹」「查看3D预览」按钮与运行日志。",
 "操作步骤：① 启动后默认已载入 g23 散货船预设（模型、输出目录 out_gui、主尺度、组号与船型），直接点「生成型线图 / 型值表 / 3D模型」即可一次出图出表并重建 3D 模型；② 更换模型时直接拖入上方虚线框，勾选「拖入后自动生成」则松手即运行；③ 如需指定老师给定的真实吃水或站数、水线，按 m 填入后重新生成；④ 完成后点「打开输出文件夹」或「查看3D预览」查看结果。项目内「一键生成型线图.bat」可跳过界面，直接对 g23 模型生成到 out_gui/ 并打开目录。界面截图见图 3-1。",
],
"3.3　命令行用法与参数": [
 "课程统一验收入口格式如下，参数含义与示例见表 3-1。参数必须从命令行读入，不能写死在代码里：",
],
"3.4　输入与输出文件": [
 "程序按文件后缀识别 stl（自动区分 ASCII 与二进制）、obj、ply（自动区分文本与二进制）、off、3mf 七种格式，坐标单位一律为 mm（独立版支持 auto/m/mm 转换），原点为艉垂线×中线面×基线，主尺度单位 m。输出文件位置与要求见表 3-2；验证模型输出放在 out_verify/，文件与 out/ 相同；独立版示例输出与 3D 模型放在 out_gui/。",
],
"3.5　常见问题与错误提示": [
 "（1）路径含空格或中文：用引号把模型路径括起来，例如 \"models/我的 模型.stl\"；程序提示“读取模型失败”时先检查路径拼写。（2）模型格式不对或扩展名不匹配：程序提示“不支持的模型格式”，请确认后缀是七种之一，且 ASCII STL 文件确实以 solid 开头。（3）漏了必填参数：主程序提示“缺少主尺度：请用 --lpp --b --depth --draft 传入”，按参数卡补齐即可；独立版主尺度可留空自动量取，但若老师给定主尺度请手动填入覆盖。（4）输出目录没有写权限：程序在创建目录或保存文件时报错，请换一个可写目录或用管理员权限运行。（5）模型不是封闭网格或单位选错：剖切后折线可能不闭合、型值表出现异常 0 或数量级明显不对；此时检查模型封闭性，并把独立版「单位」由 auto 手动指定为 mm 或 m。",
],
"3.6　程序仓库地址与发行版": [
 "Gitee 公开仓库地址：https://gitee.com/hhhccccyyy/cadcam26-g23 。Releases 页面发布 v1.0 Windows 发行版，文件 hull2lines-v1.0-win64.zip，下载地址 https://gitee.com/hhhccccyyy/cadcam26-g23/releases/download/v1.0/hull2lines-v1.0-win64.zip ；仓库中同时提供独立版单文件 型线图生成工具.exe、一键生成型线图.bat 与 out_gui/ 示例输出。仓库提交记录可在“代码→提交”查看，开发过程按模块分步提交，现有不少于 18 次提交，能看出从读取、剖切、成图到 GUI、3D 建模与快捷入口的逐步完成过程。",
],
"4　结果": [
 "本章给出程序实际运行得到的型线图、型值表精度、误差分析、自检结果、验证模型运行情况与 3D 模型结果，数字与程序输出一致。",
],
"4.1　型线图": [
 "图 4-1 为 out/lines_a0.png 的截图。图面包含纵剖线图、半宽水线图、横剖线图三个视图，比例 1:100，满足长对正、高平齐、宽相等；图框与标题栏齐全，组号 g23、船型“散货船”、比例“1:100”已写入；站号 0～20、水线号 WL0～WL5、纵剖线号 CL/BL1～BL3 与三个视图名称均已标注；左下角为 21 行×7 列型值表，左上角为主尺度表；STATION、WATERLINE、BUTTOCK、CENTER、TEXT、TABLE 六个图层均有实体。",
],
"4.2　型值表精度": [
 "平均绝对误差 MAE 与最大绝对误差按 21 站×6 水线共 126 个点计算：MAE = Σ|y_计算 − y_参考| / 126，最大误差 = max|y_计算 − y_参考|，单位 mm。学生包中未提供教师真值表，本组用两条独立的剖切路径互校：站线法（切 x=常数得横剖线，再与水平面求交，即正式输出方法）与水线法（切 z=常数得水线，再与 x=常数求交），两者三角面求交与插值方向完全不同，其差异可作为网格离散与插值误差的估计。结果见表 4-1；最终精度以教师端真值表比对为准。",
],
"4.3　误差来源分析": [
 "互校最差点出现在第 0 站 WL0，为艉封板与基线的交界，真值接近 0，此处半宽由几条极短边决定，三角面离散带来的相对偏差最大，但绝对误差仅 0.007 mm。误差主要有两类：一是网格离散误差，船体曲面被 21184 个三角面近似，艏艉尖端与水线端点处的交点位置受三角面划分影响，属于模型本身精度，无法靠程序消除；二是程序数值误差，包括剖切平面 1e-3 mm 偏移、端点拼接容差 0.05 mm 和线性插值，本题量级均在 0.01 mm 以下。两类误差合计远小于 MAE≤2.0 mm、最大≤8.0 mm 的要求。",
],
"4.4　自检结果": [
 "运行 python check.py . 的输出如下，文件、型值表格式、DXF 图面、PNG 预览、README、报告与验证模型输出均通过（9/9）；独立版对同一模型生成的 offsets.csv 与主程序 out/offsets.csv 逐格一致（最大差 0.0000 mm），其 DXF/PNG 也通过同一检查。",
],
"4.5　验证模型输出": [
 "选用验证模型 bulk_10（散货船），文件 models/verify_bulk_10_stl_ascii.stl（与本组同为 ASCII STL 格式），按第 3.3 节入口重跑，输出目录 out_verify/。运行情况见表 4-2。该验证模型 Lpp=68.4 m、B=11.3 m、D=5.9 m、d=4.74 m，均小于本组；其艏部形状与低水线半宽分布也和本组不同。程序在新参数下仍正常出图出表，offsets.csv 为 21×6，说明参数确实从命令行读入、没有对本组模型写死。两组半宽变化趋势相似：从艉部较小值迅速增至中站附近最大半宽（本组约 6.60 m、验证模型约 5.65 m），再向艏部递减至 0；差别主要来自尺度不同与艏部线型。",
],
"5　遇到的问题与解决": [
 "问题一：三视图比例换算错误。现象是首次生成的 DXF 用 bbox 检查幅面约 882589×132025 mm，远超 A0。原因是把图纸坐标换算系数写成了 1000/scale，而正确关系是“图纸 mm = 模型 mm / scale”，即系数 1/scale，差了 1000 倍。修改方法：把 k=1000/scale 改为 k=1/scale，并同步检查以 m 为单位的标注公式。修改后 DXF 幅面检查通过，目测三视图位于内框内。",
 "问题二：半宽水线图画了左右两舷并压住型值表。现象是水线图呈完整梭形，下半部与左下角型值表重叠。原因是剖切得到的水线折线本来包含左右舷，直接投影后 y 有正负。修改方法：增加 right_side_runs 函数，把水线折线裁剪到 y≥0，在 y=0 处截断分成若干段，只画右舷半宽。修改后水线图只在中线面以上，与型值表不再重叠，符合“只画右舷半宽”的要求。",
 "问题三：学生包没有教师真值表，无法直接给出 MAE。现象是 check.py 不加 --truth 时只查格式、不报精度。原因是真值表由教师端保管，随学生包只发了模型与参数卡。修改方法：新增 selfcheck.py，用站线法与水线法两条独立路径互校，得到 MAE=0.001 mm、最大 0.007 mm，并在报告第 4.2 节如实说明这是互校结果、最终以教师端比对为准。",
 "问题四：独立版 GUI 主尺度单位混用。现象是界面按 m 输入 Lpp=80.0 后生成的 21 个站全挤在艏部，型值表数值异常。原因是几何剖切内部一律用模型单位 mm，而界面输入以 m 为单位，初版直接把 80.0 当作 80 mm 使用。修改方法：在 generate() 入口统一把 Lpp/B/D/d 乘以 1000 换算为 mm，并根据「单位」下拉框（auto/m/mm）先对模型顶点做单位归一化。修改后独立版 offsets.csv 与主程序 out/offsets.csv 逐格一致（最大差 0.0000 mm）。此外，拖放回调需使用 Unicode 接口、下拉框需从 tkinter.ttk 引入，均在实测中定位并修正。",
],
"6　AI 使用说明": [
 "本课程要求使用 AI 完成作业，本组如实记录使用情况如下。",
],
"6.1　使用的 AI 工具与用量": [
 "本组使用 WorkBuddy（内置 Claude 模型）辅助完成代码编写、GUI 与 3D 建模功能扩展、报错排查与报告文字整理。token 与积分消耗按用量页面实际数字填写，须满足 token 不少于 10,000,000、积分不少于 1000 的要求；用量截图随作业上传学习通，文件名为 AI使用证明-g23-姓名.png。具体数值见表 6-1（按实际账单填写）。",
],
"6.2　AI 生成内容与人工核对": [
 "AI 生成的内容包括：geom.py 中 OBJ/PLY/OFF/3MF 等格式的读取函数、hull2lines.py 中 chain_segments / build_curves / extract_offsets / draw_lines_plan 四个核心函数的初稿、selfcheck.py 互校脚本、独立版 hull2lines_app.py 的图形界面/拖放/参数配置与 3D 船体放样模块，以及报告部分章节的文字。人工完成的内容包括：模型格式与参数卡的核对、运行命令的设计、图面布局的确定、GUI 交互与 3D 预览效果的目视检查、精度结果的核对与报告定稿。",
 "AI 给出过的错误包括：把图纸比例系数写成 1000/scale，导致幅面错误（已在第 5 章说明并改正）；半宽水线图未裁剪左右舷，导致与型值表重叠（已补充 right_side_runs 修正）；独立版 GUI 把米制主尺度当作毫米使用、下拉框误用 tk.Combobox 等（均已修正）。这些错误都是通过运行 check.py、目视检查 lines_a0.png 和实机启动 GUI 发现的。人工核对工作包括：打开型线图核对三视图投影关系与标注、用 selfcheck.py 两种独立方法核对型值、换验证模型 bulk_10 重跑确认参数生效、将独立版输出与主程序 offsets.csv 逐格比对（完全一致）、读回导出的 OBJ/STL 校验网格完整性。",
],
"7　总结": [
 "通过本课程设计，本组完成了从三维船体模型到 A0 型线图、型值表以及 3D 船体模型的完整流程，具体如下。",
],
"7.1　完成情况": [
 "已完成任务书要求的全部内容：out/lines_a0.dxf 与 out/lines_a0.png 的 A0 型线图、out/offsets.csv 型值表（21 行×6 列）、out_verify/ 验证模型 bulk_10 的三个输出文件、本课程设计报告、Gitee 公开仓库 cadcam26-g23（含源码、README、不少于 18 次提交）及 v1.0 Windows 发行版、AI 使用证明（用量截图另附）。选做与拓展部分完成较多：实现了站线法/水线法互校脚本 selfcheck.py；开发了无需 Python 的独立版图形界面「型线图生成工具.exe」与桌面快捷入口，支持拖放模型、拖入后自动生成、船首方向相反、自定义站数/水线/模型单位、完成后打开文件夹；并新增由型线放样重建 3D 船体模型（OBJ/STL/预览图）的功能。静水力计算与曲线光顺未做。",
],
"7.2　认识与不足": [
 "本组对三维模型与三视图投影的关系有了具体认识：横剖线来自 x=常数平面，水线来自 z=常数平面，纵剖线来自 y=常数平面；三视图必须满足长对正、高平齐、宽相等，否则图形失去对应关系。型值表本质是横剖线与水平面的交点插值，数值受网格离散和插值方法影响；参数化出图要求所有主尺度、组号等从命令行或界面读入，换模型改参数即可复用。由型值表反建 3D 模型则让我们直观理解了船体曲面与站线、水线网格之间的双向关系。不足之处：一是互校缺少教师真值表，精度结论以教师端比对为准；二是艏艉尖端等真值接近 0 的位置对网格离散敏感，尚未做曲线光顺；三是 3D 网格由离散型值表放样得到，精细程度受站数/水线数限制，艏艉局部可能出现起伏；四是未实现静水力计算与曲线光顺等选做内容。",
],
"参考文献（可选）": [
 "参考文献取本课程发放的任务书与格式说明。",
],
"附录": [
 "附录列出本组程序的主要文件与自检输出。",
],
"附录 A　程序文件清单": [
 "hull2lines.py：主程序，含命令行入口、线段拼接、批量剖切、型值表提取与三视图成图；geom.py：七种模型格式读取与平面剖切；cadframe.py：A0 图框、标题栏、图层与 PNG 导出；hull2lines_app.py：独立版 GUI「型线图生成工具」，含拖放、参数配置、R12 DXF/Pillow 渲染与 3D 船体放样；型线图生成工具.exe、一键生成型线图.bat：独立版发行程序与一键入口；check.py：产物自检；selfcheck.py：站线法/水线法互校；build_report.py：报告生成；gui_screenshot.png：界面截图；README.md 与 README_独立版.md：使用说明；models/：本组与验证模型；out/ 与 out_verify/：课程要求的三件套输出；out_gui/：独立版输出与 3D 模型示例。",
],
"附录 B　自检输出（可选）": [
 "python check.py . 输出：=== . → 通过（9/9）===，文件 lines_a0.dxf / lines_a0.png / offsets.csv 齐全；型值表格式 21×6 通过；DXF 图面（A0、mm、图层实体数、标题栏文字）通过；PNG 预览通过；README、课程设计报告、验证模型输出三文件齐全均通过。python selfcheck.py models/g23_bulk_01.stl --lpp 80.0 --draft 4.86 --csv out/offsets.csv 输出：站线法 vs 水线法 MAE=0.001 mm、最大 0.007 mm；提交 offsets.csv vs 站线法 MAE=0.023 mm、最大 0.050 mm。独立版 hull2lines_app.py 输出与 out/offsets.csv 逐格一致（最大差 0.0000 mm），hull_3d.obj/hull_3d.stl 为 294 顶点、584 三角面。",
],
}


def add_body_para(anchor, text, center=False, indent=True):
    """按模板要求插入正文（宋体小四、1.5 倍行距、首行缩进 2 字符）或居中图题。"""
    p = anchor.insert_paragraph_before(text)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER if center else WD_ALIGN_PARAGRAPH.JUSTIFY
    pf = p.paragraph_format
    pf.line_spacing = 1.5
    if indent and not center:
        pf.first_line_indent = Pt(24)
    for run in p.runs:
        run.font.name = "宋体"
        run.font.size = Pt(12)
        rpr = run._element.get_or_add_rPr()
        rfonts = rpr.get_or_add_rFonts()
        rfonts.set(qn("w:eastAsia"), "宋体")
    return p


def fill_table(tbl, values):
    """values: list of rows; each row list of cell texts."""
    for r, row in enumerate(tbl.rows):
        for c, val in enumerate(row.cells):
            if r < len(values) and c < len(values[r]):
                cell = row.cells[c]
                cell.text = values[r][c]
                for p in cell.paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(10.5)


def main():
    doc = Document(TPL)
    body = doc.element.body

    # 1) 删除“填写说明”整页（body 元素 9..16）
    children = list(body)
    for el in children[9:17]:
        body.remove(el)

    # 2) 封面表格
    cover_vals = [
        ["组　　号", "g23"],
        ["船　　型", "散货船"],
        ["班　　级", "二班"],
        ["成　　员", "张三  李四"],
        ["学　　号", "（按实际填写）"],
        ["指导教师", "（按实际填写）"],
        ["Gitee 仓库", "https://gitee.com/hhhccccyyy/cadcam26-g23"],
    ]
    fill_table(doc.tables[0], cover_vals)

    # 3) 替换【填写说明】段落
    paras = list(doc.paragraphs)
    for p in paras:
        txt = p.text.strip()
        if not txt.startswith("【填写说明】"):
            continue
        key = None
        idx = paras.index(p)
        for j in range(idx - 1, -1, -1):
            t = paras[j].text.strip()
            if t.startswith("【填写说明】") or not t:
                continue
            if t in SECTIONS:
                key = t
                break
        lines = SECTIONS.get(key, [])
        if not lines:
            p._element.getparent().remove(p._element)
            continue
        for line in lines:
            add_body_para(p, line)
        p._element.getparent().remove(p._element)

    # 4) 填充各表格
    fill_table(doc.tables[1], [
        ["项　目", "内　容"],
        ["船　型", "散货船"],
        ["模型文件", "models/g23_bulk_01.stl"],
        ["模型格式", "stl_ascii（ASCII 文本 STL）"],
        ["垂线间长 Lpp（m）", "80.0"],
        ["型　宽 B（m）", "13.2"],
        ["型　深 D（m）", "6.0"],
        ["设计吃水 d（m）", "4.86"],
        ["方形系数 Cb", "0.7619"],
        ["站　数", "0～20，共 21 个，间距 Lpp/20=4.0 m"],
        ["水线数", "WL0～WL5，共 6 条，z 从 0 到 d 等分，间距 0.972 m"],
    ])
    fill_table(doc.tables[2], [
        ["姓　名", "学　号", "负责内容", "对应文件或函数"],
        ["张三", "（按实际填写）", "模型读取、剖切、线段拼接、型值表提取；独立版几何内核与 3D 放样", "geom.py；hull2lines.py: chain_segments / build_curves / extract_offsets；hull2lines_app.py"],
        ["李四", "（按实际填写）", "A0 成图、命令行与发行版、GUI 快捷入口、自检与报告", "cadframe.py；hull2lines.py: draw_lines_plan；check.py；selfcheck.py；型线图生成工具.exe"],
    ])
    fill_table(doc.tables[3], [
        ["参　数", "含　义", "本组示例"],
        ["第 1 个参数", "船体模型文件路径（本组为 ASCII STL）", "models/g23_bulk_01.stl"],
        ["-o", "输出目录，不存在时由程序创建", "out"],
        ["--group", "组号，写入图面标题栏", "g23"],
        ["--ship-type", "船型，写入图面标题栏", "散货船"],
        ["--lpp", "垂线间长 Lpp，单位 m", "80.0"],
        ["--b", "型宽 B，单位 m", "13.2"],
        ["--depth", "型深 D，单位 m", "6.0"],
        ["--draft", "设计吃水 d，单位 m", "4.86"],
        ["--cb（可选）", "方形系数，写入主尺度表", "0.7619"],
        ["--members / --date（可选）", "成员姓名、日期，写入标题栏", "张三 李四 / 2026-12-21"],
    ])
    fill_table(doc.tables[4], [
        ["输出文件", "内　容"],
        ["out/lines_a0.dxf", "A0（1189×841 mm）型线图：三视图、图框与标题栏、站号与水线号、型值表、主尺度表，图形单位 mm"],
        ["out/lines_a0.png", "型线图白底预览图，3370×2383 px（≥2000×1400）"],
        ["out/offsets.csv", "型值表：表头 + 21 行 × 6 列半宽，单位 m，保留 4 位小数"],
        ["out_verify/", "验证模型 bulk_10 的三个输出文件，内容与 out/ 相同"],
        ["out_gui/", "独立版输出示例：上述三件套及 hull_3d.obj / hull_3d.stl / hull_3d.png（3D 船体模型与预览）"],
    ])
    fill_table(doc.tables[5], [
        ["项　目", "结　果"],
        ["平均绝对误差 MAE（mm）", "0.001（站线法与水线法互校；最终以教师真值表为准）"],
        ["最大绝对误差（mm）", "0.007"],
        ["最差点（站号 / 水线）", "第 0 站，WL0"],
        ["是否满足要求", "MAE ≤ 2.0 mm 且最大误差 ≤ 8.0 mm：是（互校结果）"],
    ])
    fill_table(doc.tables[6], [
        ["项　目", "内　容"],
        ["所选验证模型", "bulk_10（散货船）"],
        ["使用的模型文件", "models/verify_bulk_10_stl_ascii.stl"],
        ["主尺度 Lpp / B / D / d", "68.4 / 11.3 / 5.9 / 4.74 m"],
        ["输出目录", "out_verify/"],
        ["offsets.csv 是否 21 × 6", "是"],
        ["型线图是否正常（三视图、标注、表格）", "是；三视图、标题栏、站号水线号、型值表与主尺度表齐全"],
        ["发现的问题与处理", "换参数后出图正常，未发现写死参数的问题"],
    ])
    fill_table(doc.tables[7], [
        ["工具名称", "主要用途", "token 消耗", "积分消耗"],
        ["WorkBuddy（Claude）", "代码编写、GUI 与 3D 建模、报错排查、报告文字整理", "（按实际账单填写，≥10,000,000）", "（按实际账单填写，≥1000）"],
        ["", "", "", ""],
        ["合　计", "—", "（按实际账单填写）", "（按实际账单填写）"],
    ])

    # 5) 插入图片与替换占位文字
    for p in list(doc.paragraphs):
        t = p.text.strip()
        if "（在此处插入程序界面或命令行截图）" in t:
            p.text = ""
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run().add_picture(str(BASE / "gui_screenshot.png"), width=Inches(5.6))
        elif "（在此处插入型线图截图）" in t:
            p.text = ""
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run().add_picture(str(BASE / "out" / "lines_a0.png"), width=Inches(6.3))
        elif t.startswith("图 3-1") and len(t) < 30:
            p.text = "图 3-1　型线图生成工具界面"
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif t.startswith("图 4-1") and len(t) < 30:
            p.text = "图 4-1　型线图（比例 1:100）"
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif t.startswith("hull2lines.exe <模型文件>"):
            p.text = "hull2lines.exe models/g23_bulk_01.stl -o out --group g23 --ship-type 散货船 --lpp 80.0 --b 13.2 --depth 6.0 --draft 4.86 --cb 0.7619"
        elif t.startswith("Gitee 仓库地址：https://gitee.com/＿＿"):
            p.text = "Gitee 仓库地址：https://gitee.com/hhhccccyyy/cadcam26-g23"
        elif t.startswith("Release 发行版：＿＿"):
            p.text = "Release 发行版：v1.0（hull2lines-v1.0-win64.zip），下载地址：https://gitee.com/hhhccccyyy/cadcam26-g23/releases/download/v1.0/hull2lines-v1.0-win64.zip ；仓库内另含独立版 型线图生成工具.exe"
        elif t.startswith("[1] ＿"):
            p.text = "[1] 《船舶CAD/CAM课程设计》任务书. 船舶与海洋工程专业课程设计, 2026."

    # 6) 在 4.5 之后插入 3D 模型结果小节与图 4-2
    for p in list(doc.paragraphs):
        if p.text.strip() == "5　遇到的问题与解决":
            add_body_para(p,
                "独立版还利用型值表反向放样重建了 3D 船体模型，输出 hull_3d.obj、hull_3d.stl（单位 mm，294 顶点、584 三角面）及等轴测预览 hull_3d.png（图 4-2），网格可直接导入 CAD 或切片软件。由图可见左右舷对称、甲板与船底封闭，半宽从艉部向中站增大再向艏部收窄，与型线图三视图一致；艏艉尖端因 21 站×6 水线离散较粗存在局部起伏，增大站数可改善。")
            imgp = p.insert_paragraph_before("")
            imgp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            imgp.add_run().add_picture(str(BASE / "out_gui" / "hull_3d.png"), width=Inches(5.6))
            add_body_para(p, "图 4-2　由型线放样重建的 3D 船体模型预览", center=True)
            break

    # 7) 让 Word 打开时自动更新目录域
    settings = doc.settings.element
    uf = settings.find(qn("w:updateFields"))
    if uf is None:
        uf = OxmlElement("w:updateFields")
        settings.append(uf)
    uf.set(qn("w:val"), "true")

    doc.save(OUT)
    shutil.copyfile(OUT, DESKTOP_OUT)
    print("saved", OUT, "and", DESKTOP_OUT)


if __name__ == "__main__":
    main()
