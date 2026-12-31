#!/usr/bin/env python3
"""TTF/OTF -> LibreCAD LFF 1 font converter (Unicode / UTF-8).

Double-click with no arguments to open the graphical window, or drag font files
onto the .exe / window. Legacy command-line usage is still supported:

    ttf2lff.exe input.ttf output.lff [--name NAME] [--flatness N] [--scale S]

The generated .lff uses Unicode code point tags ([#4e00] ...) and stores glyph
outlines as closed polylines, matching LibreCAD's bundled CJK .lff fonts.
"""

import argparse
import datetime
import math
import os
import sys
import traceback

from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont


class ConversionCancelled(Exception):
    pass


class OutlinePen(BasePen):
    """Collect glyph outlines as lists of (x, y) points in font units."""

    def __init__(self, glyphSet, flatness=1.0):
        super().__init__(glyphSet)
        self.flatness = flatness
        self.contours = []
        self.current = None

    def _moveTo(self, pt):
        self.current = [pt]

    def _lineTo(self, pt):
        if self.current is None:
            self.current = [pt]
        else:
            self.current.append(pt)

    def _qCurveToOne(self, pt1, pt2):
        """Adaptive de Casteljau subdivision of a quadratic Bezier segment."""
        p0 = self.current[-1]
        stack = [(p0, pt1, pt2)]
        flatness = self.flatness
        while stack:
            a, b, c = stack.pop()
            dx = c[0] - a[0]
            dy = c[1] - a[1]
            denom = math.hypot(dx, dy)
            if denom < 1e-9:
                dist = math.hypot(b[0] - a[0], b[1] - a[1])
            else:
                dist = abs(dx * (b[1] - a[1]) - dy * (b[0] - a[0])) / denom
            if dist <= flatness:
                self.current.append(c)
            else:
                ab = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
                bc = ((b[0] + c[0]) * 0.5, (b[1] + c[1]) * 0.5)
                ac = ((a[0] + c[0]) * 0.5, (a[1] + c[1]) * 0.5)
                stack.append((ac, bc, c))
                stack.append((a, ab, ac))

    def _curveToOne(self, pt1, pt2, pt3):
        """Adaptive subdivision of a cubic Bezier segment."""
        p0 = self.current[-1]
        stack = [(p0, pt1, pt2, pt3)]
        flatness = self.flatness
        while stack:
            a, b, c, d = stack.pop()
            dx = d[0] - a[0]
            dy = d[1] - a[1]
            denom = math.hypot(dx, dy)
            if denom < 1e-9:
                dist = max(math.hypot(b[0] - a[0], b[1] - a[1]),
                           math.hypot(c[0] - a[0], c[1] - a[1]))
            else:
                dist = max(abs(dx * (b[1] - a[1]) - dy * (b[0] - a[0])) / denom,
                           abs(dx * (c[1] - a[1]) - dy * (c[0] - a[0])) / denom)
            if dist <= flatness:
                self.current.append(d)
            else:
                ab = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)
                bc = ((b[0] + c[0]) * 0.5, (b[1] + c[1]) * 0.5)
                cd = ((c[0] + d[0]) * 0.5, (c[1] + d[1]) * 0.5)
                abc = ((ab[0] + bc[0]) * 0.5, (ab[1] + bc[1]) * 0.5)
                bcd = ((bc[0] + cd[0]) * 0.5, (bc[1] + cd[1]) * 0.5)
                mid = ((abc[0] + bcd[0]) * 0.5, (abc[1] + bcd[1]) * 0.5)
                stack.append((mid, bcd, cd, d))
                stack.append((a, ab, abc, mid))

    def _closePath(self):
        if self.current is not None:
            self.contours.append(self.current)
            self.current = None

    def _endPath(self):
        if self.current is not None:
            self.contours.append(self.current)
            self.current = None


def fmt(v):
    s = f"{v:.2f}"
    return "0.00" if s == "-0.00" else s


def glyph_to_contours(glyph, glyphSet, scale, flatness):
    """Return closed contours in LFF coordinates."""
    pen = OutlinePen(glyphSet, flatness=flatness)
    glyph.draw(pen)
    out = []
    for contour in pen.contours:
        pts = []
        for x, y in contour:
            p = (round(x * scale, 2), round(y * scale, 2))
            if not pts or pts[-1] != p:
                pts.append(p)
        if len(pts) >= 2 and pts[0] != pts[-1]:
            pts.append(pts[0])
        if len(pts) >= 3:
            out.append(pts)
    return out


def glyph_to_lff_lines(glyph, glyphSet, scale, flatness):
    return [";".join(f"{fmt(x)},{fmt(y)}" for x, y in pts)
            for pts in glyph_to_contours(glyph, glyphSet, scale, flatness)]


def fill_scanlines(contours, spacing=0.20, keep_outline=False, min_len=0.02):
    """Fill glyph interior with horizontal scanlines (non-zero winding rule).

    LFF has no fill command, so dense parallel lines are used to simulate a
    solid glyph. `spacing` is in LFF units; with LibreCAD's default 0.25 mm
    line width, spacing <= 0.25 renders as a visually solid stroke.
    """
    edges = []
    for contour in contours:
        for (x1, y1), (x2, y2) in zip(contour, contour[1:]):
            if y1 != y2:
                edges.append((x1, y1, x2, y2))
    if not edges:
        return []
    ys = [y for _, y1, _, y2 in edges for y in (y1, y2)]
    ymin, ymax = min(ys), max(ys)
    lines = []
    y = ymin + spacing * 0.5
    while y < ymax:
        hits = []
        for x1, y1, x2, y2 in edges:
            if (y1 <= y < y2) or (y2 <= y < y1):
                x = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                hits.append((x, 1 if y2 > y1 else -1))
        hits.sort(key=lambda t: t[0])
        winding = 0
        start = None
        for x, direction in hits:
            prev = winding
            winding += direction
            if prev == 0 and winding != 0:
                start = x
            elif prev != 0 and winding == 0 and start is not None:
                if x - start >= min_len:
                    lines.append(f"{fmt(start)},{fmt(y)};{fmt(x)},{fmt(y)}")
                start = None
        y += spacing
    if keep_outline:
        lines.extend(";".join(f"{fmt(x)},{fmt(y)}" for x, y in c) for c in contours)
    return lines


def safe_char(cp):
    ch = chr(cp)
    if ch.isspace() or (ord(ch) < 0x20) or (0x7f <= ord(ch) <= 0x9f):
        return ""
    try:
        ch.encode("utf-8")
    except UnicodeEncodeError:
        return ""
    return ch


def read_font_info(path):
    """Quickly read font family name and character count without building outlines."""
    font = TTFont(path, lazy=True)
    try:
        names = [n.toUnicode() for n in font["name"].names if n.nameID == 4]
        name = names[0] if names else os.path.splitext(os.path.basename(path))[0]
        count = len(font.getBestCmap())
        upem = font["head"].unitsPerEm
    finally:
        font.close()
    return name, count, upem


def convert_font(ttf_path, lff_path, name=None, scale=None, flatness=1.0,
                 codepoints=None, progress=None, cancel=None,
                 fill=False, spacing=0.20, keep_outline=False):
    """Convert one TrueType/OpenType font into a Unicode/UTF-8 LibreCAD LFF font."""
    font = TTFont(ttf_path)
    try:
        upem = font["head"].unitsPerEm
        scale = scale if scale is not None else 10.45 / upem
        cmap = font.getBestCmap()
        glyphSet = font.getGlyphSet()
        if not name:
            names = [n.toUnicode() for n in font["name"].names if n.nameID == 4]
            name = names[0] if names else os.path.splitext(os.path.basename(ttf_path))[0]

        cps = sorted(cmap.keys())
        if codepoints:
            wanted = set()
            with open(codepoints, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        wanted.add(int(line.split()[0], 16))
            cps = [cp for cp in cps if cp in wanted]

        today = datetime.date.today().isoformat()
        header = [
            "# Format:            LibreCAD Font 1",
            "# Creator:           ttf2lff (fontTools)",
            "# Version:           1",
            f"# Name:              {name}",
            "# Encoding:          UTF-8",
            "# LetterSpacing:     3",
            "# WordSpacing:       6.75",
            "# LineSpacingFactor: 1",
            f"# Created:           {today}",
            f"# Last modified:     {today}",
            f"# Source:            {os.path.basename(ttf_path)} (unitsPerEm={upem}, scale={scale:.8f})",
            f"# Fill:              {'Scanlines (spacing=' + str(spacing) + ')' if fill else 'Outline only'}",
            "",
            "",
        ]

        os.makedirs(os.path.dirname(os.path.abspath(lff_path)), exist_ok=True)
        tmp_path = lff_path + ".tmp"
        total = len(cps)
        step = max(1, total // 200)
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as out:
            out.write("\n".join(header))
            for i, cp in enumerate(cps):
                if cancel is not None and cancel():
                    raise ConversionCancelled()
                glyph_name = cmap[cp]
                if fill:
                    contours = glyph_to_contours(glyphSet[glyph_name], glyphSet, scale, flatness)
                    lines = fill_scanlines(contours, spacing, keep_outline)
                else:
                    lines = glyph_to_lff_lines(glyphSet[glyph_name], glyphSet, scale, flatness)
                ch = safe_char(cp)
                out.write(f"[#{cp:x}]" + (f" {ch}" if ch else "") + "\n")
                for line in lines:
                    out.write(line + "\n")
                out.write("\n")
                if progress is not None and (i % step == 0 or i == total - 1):
                    progress(i + 1, total)
        os.replace(tmp_path, lff_path)
        return {"count": total, "upem": upem, "scale": scale,
                "size": os.path.getsize(lff_path)}
    except BaseException:
        try:
            if os.path.exists(lff_path + ".tmp"):
                os.remove(lff_path + ".tmp")
        except OSError:
            pass
        raise
    finally:
        font.close()


# --------------------------------------------------------------------------- #
# Graphical interface (PySide6)
# --------------------------------------------------------------------------- #

def run_gui(initial_files=None, auto_start=False):
    from PySide6.QtCore import Qt, QThread, Signal
    from PySide6.QtGui import QDragEnterEvent, QDropEvent, QFont
    from PySide6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
        QFrame, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
        QGroupBox, QRadioButton, QCheckBox, QLineEdit, QComboBox, QProgressBar,
        QPlainTextEdit, QFileDialog, QMessageBox, QAbstractItemView, QSizePolicy,
    )

    STYLE = """
    QWidget { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; color: #1e293b; }
    QMainWindow, QDialog { background: #f5f7fa; }
    QFrame#card { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; }
    QFrame#drop { background: #f8fbff; border: 2px dashed #93c5fd; border-radius: 10px; }
    QFrame#drop:hover { background: #eff6ff; border-color: #3b82f6; }
    QLabel#title { font-size: 20px; font-weight: 700; color: #0f172a; }
    QLabel#subtitle { font-size: 12px; color: #64748b; }
    QLabel#hint { font-size: 13px; color: #475569; }
    QPushButton { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 6px;
                  padding: 6px 14px; color: #1e293b; }
    QPushButton:hover { background: #f1f5f9; }
    QPushButton:disabled { color: #94a3b8; background: #f8fafc; }
    QPushButton#primary { background: #2563eb; border: 1px solid #2563eb;
                          color: #ffffff; font-weight: 600; padding: 9px 20px; }
    QPushButton#primary:hover { background: #1d4ed8; }
    QPushButton#primary:disabled { background: #93c5fd; border-color: #93c5fd; }
    QPushButton#danger { color: #dc2626; border-color: #fecaca; }
    QTableWidget { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 6px;
                   gridline-color: #f1f5f9; selection-background-color: #dbeafe; }
    QHeaderView::section { background: #f8fafc; border: none; border-bottom: 1px solid #e2e8f0;
                           padding: 6px; color: #475569; font-weight: 600; }
    QGroupBox { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px;
                margin-top: 10px; font-weight: 600; }
    QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; }
    QLineEdit, QComboBox { background: #ffffff; border: 1px solid #cbd5e1;
                           border-radius: 5px; padding: 5px 8px; }
    QProgressBar { background: #e2e8f0; border: none; border-radius: 5px;
                   height: 10px; text-align: center; }
    QProgressBar::chunk { background: #2563eb; border-radius: 5px; }
    QPlainTextEdit { background: #0f172a; color: #e2e8f0; border: 1px solid #334155;
                     border-radius: 6px; font-family: Consolas, "Microsoft YaHei UI", monospace;
                     font-size: 11px; padding: 6px; }
    """

    class Worker(QThread):
        log = Signal(str)
        progress = Signal(int)
        item_done = Signal(int, str)
        item_error = Signal(int, str)
        finished_all = Signal()

        def __init__(self, jobs, flatness, name_override, custom_scale,
                     fill=False, spacing=0.20, keep_outline=False):
            super().__init__()
            self.jobs = jobs
            self.flatness = flatness
            self.name_override = name_override
            self.custom_scale = custom_scale
            self.fill = fill
            self.spacing = spacing
            self.keep_outline = keep_outline
            self._cancel = False

        def cancel(self):
            self._cancel = True

        def run(self):
            weights = [j["chars"] for j in self.jobs]
            total_work = max(1, sum(weights))
            done_work = 0
            cancelled = False
            for idx, job in enumerate(self.jobs):
                if self._cancel:
                    cancelled = True
                    self.log.emit("已取消转换。")
                    break
                src, dst = job["src"], job["dst"]
                self.log.emit(f"[{idx + 1}/{len(self.jobs)}] 开始转换：{os.path.basename(src)}")
                try:
                    def on_progress(done, total, base=done_work, weight=weights[idx]):
                        self.progress.emit(min(99, int((base + weight * done / max(1, total))
                                                       / total_work * 100)))

                    res = convert_font(
                        src, dst,
                        name=self.name_override or None,
                        scale=self.custom_scale,
                        flatness=self.flatness,
                        progress=on_progress,
                        cancel=lambda: self._cancel,
                        fill=self.fill,
                        spacing=self.spacing,
                        keep_outline=self.keep_outline,
                    )
                    done_work += weights[idx]
                    self.progress.emit(min(99, int(done_work / total_work * 100)))
                    msg = (f"完成：{os.path.basename(dst)}  "
                           f"({res['count']} 字符, {res['size'] / 1048576:.1f} MB)")
                    self.log.emit(msg)
                    self.item_done.emit(idx, "已完成")
                except ConversionCancelled:
                    cancelled = True
                    self.log.emit("已取消，已清理未完成的文件。")
                    break
                except Exception as exc:
                    self.log.emit(f"失败：{os.path.basename(src)} -> {exc}")
                    self.item_error.emit(idx, "失败")
            if not cancelled:
                self.progress.emit(100)
            self.finished_all.emit()

    class MainWindow(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("TTF → LFF 字体转换器  |  LibreCAD")
            self.resize(880, 700)
            self.setAcceptDrops(True)
            self.jobs = []
            self.worker = None

            root = QWidget()
            root.setStyleSheet(STYLE)
            self.setCentralWidget(root)
            lay = QVBoxLayout(root)
            lay.setContentsMargins(18, 16, 18, 16)
            lay.setSpacing(12)

            # Header
            head = QFrame(); head.setObjectName("card")
            hl = QVBoxLayout(head); hl.setContentsMargins(16, 12, 16, 12); hl.setSpacing(2)
            hl.addWidget(QLabel("TTF → LFF 字体转换器", objectName="title"))
            hl.addWidget(QLabel("将 TrueType / OpenType 字体转换为 LibreCAD 的 Unicode (UTF-8) 轮廓字库",
                                objectName="subtitle"))
            lay.addWidget(head)

            # Drop zone
            self.drop = QFrame(); self.drop.setObjectName("drop")
            dl = QVBoxLayout(self.drop); dl.setContentsMargins(12, 10, 12, 10); dl.setSpacing(8)
            dl.addWidget(QLabel("把 .TTF / .OTF 字体文件拖到这里（可多选）", objectName="hint"),
                         alignment=Qt.AlignCenter)
            btn_row = QHBoxLayout()
            btn_row.addStretch()
            self.btn_add = QPushButton("添加字体…")
            self.btn_add.clicked.connect(self.pick_files)
            btn_row.addWidget(self.btn_add)
            btn_row.addStretch()
            dl.addLayout(btn_row)
            lay.addWidget(self.drop)

            # File table
            self.table = QTableWidget(0, 4)
            self.table.setHorizontalHeaderLabels(["源字体", "字符数", "输出文件", "状态"])
            self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
            self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
            self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
            self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
            self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
            self.table.setMaximumHeight(180)
            lay.addWidget(self.table)

            act = QHBoxLayout()
            self.btn_remove = QPushButton("移除选中")
            self.btn_remove.clicked.connect(self.remove_selected)
            self.btn_clear = QPushButton("清空列表")
            self.btn_clear.clicked.connect(self.clear_jobs)
            act.addWidget(self.btn_remove)
            act.addWidget(self.btn_clear)
            act.addStretch()
            lay.addLayout(act)

            # Settings
            box = QGroupBox("转换设置")
            gl = QGridLayout(box)
            gl.setContentsMargins(14, 12, 14, 12)
            gl.setHorizontalSpacing(14)
            gl.setVerticalSpacing(8)
            self.rb_same = QRadioButton("输出到源文件所在目录")
            self.rb_same.setChecked(True)
            self.rb_same.toggled.connect(self.refresh_output_paths)
            self.rb_custom = QRadioButton("输出到指定目录：")
            self.rb_custom.toggled.connect(self.refresh_output_paths)
            self.ed_dir = QLineEdit()
            self.ed_dir.setPlaceholderText("选择输出文件夹…")
            self.ed_dir.setEnabled(False)
            self.ed_dir.textChanged.connect(self.refresh_output_paths)
            self.btn_dir = QPushButton("浏览…")
            self.btn_dir.setEnabled(False)
            self.btn_dir.clicked.connect(self.pick_dir)
            self.rb_custom.toggled.connect(lambda v: (self.ed_dir.setEnabled(v), self.btn_dir.setEnabled(v)))
            gl.addWidget(self.rb_same, 0, 0)
            gl.addWidget(self.rb_custom, 0, 1)
            gl.addWidget(self.ed_dir, 0, 2)
            gl.addWidget(self.btn_dir, 0, 3)

            gl.addWidget(QLabel("曲线精度："), 1, 0)
            self.cb_quality = QComboBox()
            self.cb_quality.addItem("精细  (文件较大，最平滑)", 0.6)
            self.cb_quality.addItem("标准  (推荐，平衡质量与体积)", 1.0)
            self.cb_quality.addItem("轻快  (文件较小，加载更快)", 1.8)
            self.cb_quality.setCurrentIndex(1)
            gl.addWidget(self.cb_quality, 1, 1, 1, 3)

            gl.addWidget(QLabel("字体名称（可选）："), 2, 0)
            self.ed_name = QLineEdit()
            self.ed_name.setPlaceholderText("留空则自动读取字体内部名称；批量转换时建议留空")
            gl.addWidget(self.ed_name, 2, 1, 1, 3)

            self.cb_fill = QCheckBox("实心填充（扫描线模拟实心字；LFF 格式本身不支持填充属性）")
            self.cb_fill.toggled.connect(self.on_fill_toggled)
            gl.addWidget(self.cb_fill, 3, 0, 1, 2)
            gl.addWidget(QLabel("填充密度："), 4, 0)
            self.cb_spacing = QComboBox()
            self.cb_spacing.addItem("粗  (间距 0.30，配合默认线宽即可实心)", 0.30)
            self.cb_spacing.addItem("标准  (间距 0.20，推荐)", 0.20)
            self.cb_spacing.addItem("细  (间距 0.12，细线宽/激光雕刻)", 0.12)
            self.cb_spacing.setCurrentIndex(1)
            gl.addWidget(self.cb_spacing, 4, 1, 1, 2)
            self.cb_keep_outline = QCheckBox("同时保留外轮廓线")
            gl.addWidget(self.cb_keep_outline, 4, 3)
            self.on_fill_toggled(False)
            lay.addWidget(box)

            # Progress + buttons
            prog_row = QHBoxLayout()
            self.bar = QProgressBar()
            self.bar.setRange(0, 100)
            self.bar.setValue(0)
            self.lbl_status = QLabel("就绪，请添加字体文件")
            self.lbl_status.setMinimumWidth(210)
            prog_row.addWidget(self.bar, 1)
            prog_row.addWidget(self.lbl_status)
            lay.addLayout(prog_row)

            btn_bottom = QHBoxLayout()
            btn_bottom.addStretch()
            self.btn_cancel = QPushButton("取消")
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.clicked.connect(self.cancel_convert)
            self.btn_start = QPushButton("开始转换")
            self.btn_start.setObjectName("primary")
            self.btn_start.clicked.connect(self.start_convert)
            btn_bottom.addWidget(self.btn_cancel)
            btn_bottom.addWidget(self.btn_start)
            lay.addLayout(btn_bottom)

            # Log
            self.log = QPlainTextEdit()
            self.log.setReadOnly(True)
            self.log.setMaximumBlockCount(500)
            self.log.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            lay.addWidget(self.log, 1)
            self.log.appendPlainText("提示：生成的 .lff 为 Unicode / UTF-8 编码，可直接放入 LibreCAD 的 resources/fonts 目录。")
            self.update_buttons()

        def dragEnterEvent(self, ev: QDragEnterEvent):
            if ev.mimeData().hasUrls():
                ev.acceptProposedAction()

        def dropEvent(self, ev: QDropEvent):
            paths = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
            self.add_files(paths)
            ev.acceptProposedAction()

        def pick_files(self):
            paths, _ = QFileDialog.getOpenFileNames(
                self, "选择 TTF / OTF 字体", "", "字体文件 (*.ttf *.otf *.TTF *.OTF);;所有文件 (*.*)")
            self.add_files(paths)

        def pick_dir(self):
            d = QFileDialog.getExistingDirectory(self, "选择输出目录")
            if d:
                self.ed_dir.setText(d)

        def output_dir_for(self, src):
            if self.rb_custom.isChecked() and self.ed_dir.text().strip():
                return self.ed_dir.text().strip()
            return os.path.dirname(os.path.abspath(src))

        def output_path_for(self, src):
            return os.path.join(self.output_dir_for(src),
                                os.path.splitext(os.path.basename(src))[0] + ".lff")

        def add_files(self, paths):
            added = 0
            for p in paths:
                if not os.path.isfile(p):
                    continue
                if os.path.splitext(p)[1].lower() not in (".ttf", ".otf"):
                    self.log.appendPlainText(f"跳过（非 TTF/OTF）：{p}")
                    continue
                ap = os.path.abspath(p)
                if any(j["src"] == ap for j in self.jobs):
                    continue
                try:
                    name, count, upem = read_font_info(ap)
                except Exception as exc:
                    self.log.appendPlainText(f"无法读取字体 {os.path.basename(p)}：{exc}")
                    continue
                self.jobs.append({"src": ap, "name": name, "chars": count, "upem": upem,
                                  "status": "待转换"})
                added += 1
            if added:
                self.refresh_table()
                self.lbl_status.setText(f"已添加 {len(self.jobs)} 个字体")
                self.log.appendPlainText(f"已添加 {added} 个字体文件。")
            self.update_buttons()

        def refresh_output_paths(self, *_):
            for i, job in enumerate(self.jobs):
                self.table.setItem(i, 2, QTableWidgetItem(self.output_path_for(job["src"])))

        def refresh_table(self):
            self.table.setRowCount(len(self.jobs))
            for i, job in enumerate(self.jobs):
                self.table.setItem(i, 0, QTableWidgetItem(os.path.basename(job["src"])))
                self.table.setItem(i, 1, QTableWidgetItem(str(job["chars"])))
                self.table.setItem(i, 2, QTableWidgetItem(self.output_path_for(job["src"])))
                self.table.setItem(i, 3, QTableWidgetItem(job["status"]))
            self.table.resizeRowsToContents()

        def remove_selected(self):
            rows = sorted({idx.row() for idx in self.table.selectedIndexes()}, reverse=True)
            for r in rows:
                del self.jobs[r]
            self.refresh_table()
            self.update_buttons()

        def clear_jobs(self):
            self.jobs.clear()
            self.refresh_table()
            self.lbl_status.setText("就绪，请添加字体文件")
            self.update_buttons()

        def on_fill_toggled(self, checked):
            self.cb_spacing.setEnabled(checked)
            self.cb_keep_outline.setEnabled(checked)

        def update_buttons(self):
            busy = self.worker is not None and self.worker.isRunning()
            self.btn_start.setEnabled(bool(self.jobs) and not busy)
            self.btn_cancel.setEnabled(busy)
            self.btn_add.setEnabled(not busy)
            self.btn_remove.setEnabled(not busy)
            self.btn_clear.setEnabled(not busy)
            self.table.setEnabled(not busy)
            self.cb_fill.setEnabled(not busy)
            self.cb_spacing.setEnabled(not busy and self.cb_fill.isChecked())
            self.cb_keep_outline.setEnabled(not busy and self.cb_fill.isChecked())

        def start_convert(self):
            if not self.jobs or (self.worker and self.worker.isRunning()):
                return
            if self.rb_custom.isChecked() and not self.ed_dir.text().strip():
                QMessageBox.warning(self, "提示", "请先指定输出目录，或选择「输出到源文件所在目录」。")
                return
            for job in self.jobs:
                job["dst"] = self.output_path_for(job["src"])
                job["status"] = "待转换"
            self.refresh_table()
            scale_text = self.ed_name.property("scale_override")
            custom_scale = float(scale_text) if scale_text else None
            self.worker = Worker(self.jobs, self.cb_quality.currentData(),
                                 self.ed_name.text().strip(), custom_scale,
                                 fill=self.cb_fill.isChecked(),
                                 spacing=self.cb_spacing.currentData(),
                                 keep_outline=self.cb_keep_outline.isChecked())
            self.worker.log.connect(self.log.appendPlainText)
            self.worker.progress.connect(self.bar.setValue)
            self.worker.item_done.connect(lambda i, s: self.set_status(i, s))
            self.worker.item_error.connect(lambda i, s: self.set_status(i, s))
            self.worker.finished_all.connect(self.on_finished)
            self.bar.setValue(0)
            self.lbl_status.setText("正在转换…")
            self.update_buttons()
            self.worker.start()

        def set_status(self, idx, text):
            if idx < len(self.jobs):
                self.jobs[idx]["status"] = text
                if idx < self.table.rowCount():
                    self.table.setItem(idx, 3, QTableWidgetItem(text))

        def cancel_convert(self):
            if self.worker and self.worker.isRunning():
                self.worker.cancel()
                self.lbl_status.setText("正在取消…")
                self.btn_cancel.setEnabled(False)

        def on_finished(self):
            self.update_buttons()
            ok = sum(1 for j in self.jobs if j["status"] == "已完成")
            self.lbl_status.setText(f"完成 {ok}/{len(self.jobs)} 个字体")
            if ok:
                self.log.appendPlainText(f"全部结束：成功 {ok} 个，失败 {len(self.jobs) - ok} 个。")

    def excepthook(exc_type, exc_value, exc_tb):
        msg = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        QMessageBox.critical(None, "程序错误", msg[-2000:])

    sys.excepthook = excepthook
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    if initial_files:
        win.add_files(initial_files)
        if auto_start and win.jobs:
            win.start_convert()
    sys.exit(app.exec())


def looks_like_cli(argv):
    if not argv:
        return False
    if "-h" in argv or "--help" in argv:
        return True
    return (len(argv) >= 2 and os.path.isfile(argv[0])
            and argv[1].lower().endswith(".lff"))


def main():
    argv = sys.argv[1:]
    if looks_like_cli(argv):
        ap = argparse.ArgumentParser()
        ap.add_argument("ttf", help="source TrueType/OpenType font")
        ap.add_argument("lff", help="output LibreCAD LFF font")
        ap.add_argument("--name", default=None, help="font family name in LFF header")
        ap.add_argument("--scale", type=float, default=None,
                        help="LFF units per font unit (default: 10.45 / unitsPerEm)")
        ap.add_argument("--flatness", type=float, default=1.0,
                        help="curve subdivision tolerance in font units")
        ap.add_argument("--codepoints", default=None,
                        help="optional file with hex code points to include (one per line)")
        ap.add_argument("--fill", action="store_true",
                        help="fill glyphs with horizontal scanlines to simulate solid text")
        ap.add_argument("--spacing", type=float, default=0.20,
                        help="scanline spacing in LFF units (default: 0.20)")
        ap.add_argument("--keep-outline", action="store_true",
                        help="also keep the outline polylines when using --fill")
        args = ap.parse_args(argv)
        res = convert_font(args.ttf, args.lff, name=args.name, scale=args.scale,
                           flatness=args.flatness, codepoints=args.codepoints,
                           fill=args.fill, spacing=args.spacing,
                           keep_outline=args.keep_outline)
        print(f"Wrote {args.lff}: {res['count']} Unicode code points, "
              f"upem={res['upem']}, scale={res['scale']:.8f}")
        return

    files = [os.path.abspath(a) for a in argv if os.path.isfile(a)]
    run_gui(initial_files=files, auto_start=bool(files))


if __name__ == "__main__":
    main()
