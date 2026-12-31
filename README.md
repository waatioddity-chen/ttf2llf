# ttf2lff — TTF/OTF 转 LibreCAD LFF 字体工具

## 1. 项目简介

本工具把 TrueType / OpenType 字体（`.ttf`、`.otf`）转换为 LibreCAD 使用的 LFF 1 轮廓字体（`.lff`），生成的字库采用 **Unicode 码点索引 + UTF-8 编码**，与 LibreCAD 自带的中文字库（如 `wqy-microhei.lff`、`noto-sans-sc.lff`）格式一致。

核心特性：

- **Unicode / UTF-8**：字符条目写作 `[#4e00] 一`，支持基本多文种平面及扩展区码点
- **轮廓模式**：将 TTF 二次贝塞尔 / OTF 三次贝塞尔曲线自适应离散为闭合折线
- **实心填充模式**：用水平扫描线填充笔画内部（模拟实心字），解决 LFF 格式不支持填充属性的限制
- **双模式运行**：双击打开图形界面（PySide6），同时兼容命令行调用
- **批量与进度**：支持拖放/多选、后台线程转换、进度条、取消与日志

## 2. 文件夹内容

| 文件 | 说明 |
| --- | --- |
| `ttf2lff.py` | 完整源代码（738 行，Python 3），包含转换核心与 GUI |
| `README.md` | 本文档 |
| `requirements.txt` | 运行与打包依赖 |
| `build_exe.bat` | 重新打包单文件 `ttf2lff.exe` 的命令脚本 |
| `效果对比_实心与轮廓.png` | 扫描线实心版与原始轮廓版的渲染对比 |

## 3. 快速使用

### 3.1 图形界面（推荐）

双击 `ttf2lff.exe`（或直接运行 `python ttf2lff.py`，无参数即打开窗口）：

1. 把 `.TTF / .OTF` 文件拖进虚线框，或点击「添加字体…」多选；也可以直接把字体文件拖到 exe 图标上，会自动载入并开始转换
2. 设置输出位置（默认与源文件同目录）、曲线精度、是否启用实心填充
3. 点击「开始转换」，等待进度条完成

界面选项：

- **曲线精度**：精细 `0.6` / 标准 `1.0`（推荐）/ 轻快 `1.8`，单位为字体设计单位（font units），控制贝塞尔离散误差
- **实心填充**：勾选后以扫描线填充笔画内部；密度可选粗 `0.30` / 标准 `0.20`（推荐）/ 细 `0.12`（LFF 单位）；可同时保留外轮廓线
- **字体名称**：留空则自动读取 TTF 内部 `name` 表（nameID 4）

### 3.2 命令行

```bat
ttf2lff.exe input.ttf output.lff
ttf2lff.exe input.ttf output.lff --name "方正楷体_GBK" --flatness 1.0
ttf2lff.exe input.ttf output.lff --fill --spacing 0.20
ttf2lff.exe input.ttf output.lff --codepoints cps.txt
```

参数说明：

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `ttf` | 必填 | 源 TTF/OTF 文件路径 |
| `lff` | 必填 | 输出 LFF 文件路径 |
| `--name` | 自动读取 | LFF 头部的字体名称 |
| `--scale` | `10.45 / unitsPerEm` | 每字体单位对应的 LFF 单位，决定字高；默认全角宽约 10.45，与 LibreCAD 自带中文字库比例一致 |
| `--flatness` | `1.0` | 曲线离散容差（font units），越小越精细、文件越大 |
| `--codepoints` | 无 | 仅转换指定码点列表文件（每行一个十六进制码点，如 `4e00`） |
| `--fill` | 关闭 | 启用扫描线实心填充 |
| `--spacing` | `0.20` | 扫描线间距（LFF 单位），配合 LibreCAD 默认 `0.25 mm` 线宽即可呈实心 |
| `--keep-outline` | 关闭 | 配合 `--fill` 使用，同时保留外轮廓线 |

程序启动时按参数形态自动分流：若第 1 个参数为存在的文件且第 2 个参数以 `.lff` 结尾（或含 `-h/--help`），走命令行模式；否则打开 GUI，并把传入的文件路径作为初始列表。

### 3.3 安装到 LibreCAD

将生成的 `.lff` 复制到 `C:\Program Files\LibreCAD\resources\fonts\`，重启 LibreCAD 后在字体列表中选择对应文件名。

## 4. 核心实现说明

### 4.1 代码结构

| 位置 | 名称 | 职责 |
| --- | --- | --- |
| L28 | `OutlinePen` | 继承 `fontTools.pens.basePen.BasePen`，抽取字形轮廓；`_qCurveToOne` / `_curveToOne` 用 de Casteljau 自适应细分二次/三次贝塞尔曲线；`addComponent` 由基类处理复合字形 |
| L108 | `fmt` | 坐标格式化为两位小数，消除 `-0.00` |
| L113 | `glyph_to_contours` | 将字形轮廓转换为 LFF 坐标系下的闭合点列（`x*scale, y*scale`，y 轴保持向上） |
| L131 | `glyph_to_lff_lines` | 轮廓模式：把点列序列化为 `x,y;x,y;...` 折线 |
| L136 | `fill_scanlines` | 实心模式：水平扫描线与所有多边形边求交，按**非零环绕规则**配对内部区间，输出平行短线；可选附加轮廓线 |
| L178 | `safe_char` | 过滤控制字符，生成标签行中的可读字符 |
| L189 | `read_font_info` | `lazy=True` 快速读取字体名称、字符数与 `unitsPerEm`，供 GUI 列表展示 |
| L202 | `convert_font` | 转换主流程：读取 cmap/glyphSet → 写 LFF 头与逐字条目 → 先写 `.tmp` 再 `os.replace` 原子落盘；支持进度回调与取消 |
| L284 | `run_gui` | PySide6 图形界面，内含 `Worker(QThread)` 与 `MainWindow(QMainWindow)` |
| L696 | `looks_like_cli` / `main` | 运行模式分流与入口 |

### 4.2 输出格式

```
# Format:            LibreCAD Font 1
# Creator:           ttf2lff (fontTools)
# Version:           1
# Name:              方正楷体_GBK
# Encoding:          UTF-8
# LetterSpacing:     3
# WordSpacing:       6.75
# LineSpacingFactor: 1
# Created:           2026-12-30
# Last modified:     2026-12-30
# Source:            方正楷体_GBK.TTF (unitsPerEm=256, scale=0.04082031)
# Fill:              Scanlines (spacing=0.2)

[#41] A
...
[#4e00] 一
...
```

- 每个字符以 `[#<小写十六进制 Unicode 码点>]` 开头，后接可读字符（控制字符省略）
- 每个字符下每行一条折线，顶点以 `;` 分隔、坐标以 `,` 分隔，坐标保留两位小数
- 条目之间空一行；注释行以 `#` 开头

### 4.3 实心填充的实现原理

LibreCAD 官方说明 LFF 格式**不支持填充字形**（`LFF does not support filled glyphs`），只能保存线条。因此本工具用扫描线模拟实心：

1. 由轮廓折线构造所有边；对每一条水平扫描线 `y = ymin + spacing/2 + k*spacing` 求与所有边的交点
2. 交点按 x 排序，依据边方向累计非零环绕数（winding number），`0 → 非0` 为笔画起点、`非0 → 0` 为终点，从而正确处理“口”“国”等字的内孔留白
3. 每个区间输出一条两顶点水平线段；`spacing` 小于或等于 CAD 图层线宽时，视觉上即为实心

该方案无需在 LibreCAD 中炸开文字或手动 Hatch，且扫描线每段仅两个顶点，生成文件通常比轮廓版更小（例如方正楷体 21993 字：轮廓版约 90.4 MB，实心版约 54.5 MB）。

## 5. 依赖与重新打包

依赖见 `requirements.txt`：

```bat
python -m pip install -r requirements.txt
python ttf2lff.py                    # 直接运行 GUI
python build_exe.bat                 # 生成 ttf2lff.exe
```

`build_exe.bat` 使用 PyInstaller 以 `--onefile --windowed` 打包，并排除 PySide6 中未使用的 WebEngine/Qml/Pdf/Network 等模块以减小体积，产物约 47 MB。

## 6. 已知限制

- LFF 只有线条，没有真正的填充命令；“实心”是密集扫描线模拟效果，放大到极大倍数仍可见平行线，可通过减小 `--spacing` 改善
- 仅处理 cmap 默认映射与 GSUB 未展开的字形；不处理竖排替代等 OpenType 特性
- 支持单字体 `.ttf` / `.otf`，不支持 `.ttc` 字体集合选择指定子字体
- 实心填充对超复杂字形计算量较大，21993 字全量转换约需 2 分钟
