"""火叶 TIDFinder desktop application."""
from __future__ import annotations

import csv
import gc
from statistics import median
from pathlib import Path
import sys
from threading import Event

import shiboken6
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QThread, Signal, QSize, QUrl
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
    QPushButton, QSpinBox, QDoubleSpinBox, QTableView, QTabWidget, QVBoxLayout, QWidget, QPlainTextEdit,
)

from emulator import GAMES
import switch_usb
import switch_finder
from experiments import switch_soft, switch_calibrate, switch_sequence, switch_cold, switch_home
from experiments import switch_factors, switch_factor_report
from experiments import switch_search, switch_target, switch_easycon, switch_name, switch_verify
import named_finder
from finder import (
    FPS, HOME, MIN_F2, Profile, delta, id16, measure_window, neighbors, read_json,
    replay, verify_batch, write_json,
)

STYLE = """
QWidget {font-family: "Microsoft YaHei UI"; font-size:14px; color:#213742;}
QWidget#base, QTabWidget::pane {background:#f2f5f7; border:none;}
QFrame#top {background:#152e37;}
QLabel#brand {font-size:21px; font-weight:bold; color:white;}
QLabel#sub {font:13px "Consolas"; color:#91d9cb;}
QLabel#toptext {color:#ccdcdc; font-size:13px;}
QFrame#panel {background:white; border:1px solid #dce5e8; border-radius:12px;}
QLabel#h {font-weight:bold; font-size:16px;}
QLabel#small {color:#607883; font-size:13px;}
QLabel#note {color:#006c5e; background:#e7f6f1; padding:9px 12px; border-radius:6px;}
QLabel#output {font: bold 17px "Consolas"; color:#00665b;}
QLabel#status {background:white; border-top:1px solid #dce5e8; padding:9px 20px; color:#405b66;}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {background:white; border:1px solid #cddade;
  border-radius:6px; padding:5px 7px; min-height:21px; selection-background-color:#077e70;}
QLineEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus,QComboBox:focus {border:1px solid #098775;}
QLineEdit#big {font: bold 24px "Consolas"; padding:6px 10px; color:#163840;}
QPushButton {background:white; color:#244f56; border:1px solid #cad9dd;
  font-weight:500; border-radius:7px; padding:7px 13px; min-height:19px;}
QPushButton:hover {background:#f0faf7; border-color:#0a8778;}
QPushButton#primary {background:#087b6e; color:white; border:1px solid #087b6e; font-weight:bold;}
QPushButton#primary:hover {background:#07675c;}
QPushButton:disabled,QSpinBox:disabled,QDoubleSpinBox:disabled,QComboBox:disabled,QLineEdit:disabled {
  color:#879da4; background:#eff3f4; border-color:#dee6e8;}
QTabBar::tab {color:#617581; margin-right:24px; padding:12px 6px 9px; border-bottom:3px solid transparent;}
QTabBar::tab:selected {color:#087b6e; font-weight:bold; border-color:#087b6e;}
QTableView {background:white; alternate-background-color:#f7f9fa; border:1px solid #e2e9eb;
  border-radius:6px; outline:none; selection-color:#005447; selection-background-color:#d8f2ea;}
QTableView::item {border:none; padding:0px;}
QHeaderView::section {background:#eaf0f3; border:none; color:#405d69; padding:9px 0px; font-size:13px;}
QCheckBox {spacing:7px; color:#42606a; font-size:13px;}
QCheckBox::indicator {width:15px; height:15px;}
QToolTip {background:white; color:#283e49; border:1px solid #ccdcdf; padding:4px;}
"""


def make_icon():
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#087b6e"))
    painter.drawRoundedRect(0, 0, 64, 64, 15, 15)
    painter.setPen(QPen(QColor("#f6fffa"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for x, y, dx, dy in ((13, 14, 10, 10), (51, 14, -10, 10),
                         (13, 50, 10, -10), (51, 50, -10, -10)):
        painter.drawLine(x, y, x + dx, y)
        painter.drawLine(x, y, x, y + dy)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#ffcb75"))
    painter.drawEllipse(24, 24, 16, 16)
    painter.end()
    return QIcon(pix)


def label(text, kind="", wrap=False):
    w = QLabel(text)
    w.setObjectName(kind)
    w.setWordWrap(wrap)
    return w


def button(text, slot, primary=False):
    w = QPushButton(text)
    w.clicked.connect(slot)
    if primary:
        w.setObjectName("primary")
    return w


def spin(low, high, value):
    w = QSpinBox()
    w.setRange(low, high)
    w.setValue(value)
    return w


def panel():
    w = QFrame()
    w.setObjectName("panel")
    box = QVBoxLayout(w)
    box.setContentsMargins(17, 15, 17, 15)
    box.setSpacing(11)
    return w, box


def line(*widgets):
    box = QHBoxLayout()
    box.setSpacing(8)
    for w in widgets:
        if w is None:
            box.addStretch()
        else:
            box.addWidget(w)
    return box


def parse_id(w):
    text = w.text().strip()
    if not text.isascii() or not text.isdecimal() or len(text) > 5:
        raise ValueError("请填写 00000 到 65535 之间的十进制 ID。")
    return id16(int(text))


class Data(QAbstractTableModel):
    def __init__(self, headers, parent):
        super().__init__(parent)
        self.headers = headers
        self.items = []
        self.highlight = set()

    def set_rows(self, items, highlight=()):
        self.beginResetModel()
        self.items = items
        self.highlight = set(highlight)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self.items)

    def columnCount(self, parent=QModelIndex()):
        return len(self.headers)

    def headerData(self, section, orientation, role):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.headers[section]

    def data(self, idx, role):
        if not idx.isValid():
            return None
        if role == Qt.DisplayRole:
            return self.items[idx.row()][idx.column()]
        if role == Qt.ToolTipRole:
            value = str(self.items[idx.row()][idx.column()])
            return ("计划 → 实际    " if "→" in value else "") + value
        if role == Qt.TextAlignmentRole:
            return Qt.AlignCenter
        if idx.row() in self.highlight:
            if role == Qt.ForegroundRole:
                return QColor("#057769")
            if role == Qt.BackgroundRole:
                return QColor("#e6f7f0")
            if role == Qt.FontRole:
                f = QFont("Microsoft YaHei UI")
                f.setBold(True)
                return f


def table(headers):
    t = QTableView()
    m = Data(headers, t)
    t.setModel(m)
    t.setSelectionBehavior(QTableView.SelectRows)
    t.setSelectionMode(QTableView.SingleSelection)
    t.setAlternatingRowColors(True)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(34)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    t.setShowGrid(False)
    t.setEditTriggers(QTableView.NoEditTriggers)
    return t, m


class Worker(QThread):
    observation = Signal(int, int, int)
    status = Signal(str)

    def __init__(self, profile, path, target, plan, mode):
        super().__init__()
        self.profile, self.path, self.target, self.plan, self.mode = profile, path, target, plan, mode
        self.stop = Event()
        self.result = self.error = None
        self.complete = 0

    def run(self):
        try:
            row = self.plan[0]
            if self.mode != "cold":
                self.status.emit(f"启动 mGBA    ·    准备验证 {len(self.plan)} 组…")
                if self.mode == "near":
                    checks = measure_window(self.profile, self.path, self.plan, self.stop.is_set)
                else:
                    checks = verify_batch(self.profile, self.path, self.plan, self.target, self.stop.is_set)
                hit = None
                for i, (r, v) in enumerate(checks, 1):
                    self.complete = i
                    self.observation.emit(*r.pair, v)
                    self.status.emit(f"验证 {i} / {len(self.plan)}    ·    F1 {r.f1}    F2 {r.f2}    ·    "
                                     f"实测 {v:05d}    ·    距目标 {delta(v, self.target):+d}")
                    if v == self.target:
                        hit = r
                if self.mode == "near" or hit is None or self.stop.is_set():
                    return
                row = hit
            self.status.emit(f"冷启动复验中    ·    F1 {row.f1}    F2 {row.f2}    ·    正在核对新档 TID…")
            value = replay(self.profile, self.path, *row.pair, self.stop.is_set)
            if value is not None:
                self.result = (*row.pair, value)
        except Exception as exc:
            self.error = str(exc)


class UsbWorker(QThread):
    status = Signal(str)
    measured = Signal(object)

    def __init__(self, mode, plan):
        super().__init__()
        self.mode, self.plan = mode, plan
        self.stop = Event()
        self.error = None
        self.result = None

    def run(self):
        try:
            if self.mode=="target":
                self.result=switch_target.run(**self.plan,stop=self.stop,report=self.status.emit,notify=self.measured.emit)
            elif self.mode == "find":
                self.result = switch_finder.follow(**self.plan, stop=self.stop,
                                                   report=self.status.emit, notify=self.measured.emit)
            elif self.mode=="factor":
                self.result=switch_factors.run(**self.plan,stop=self.stop,report=self.status.emit,notify=self.measured.emit)
            elif self.mode=="cold":
                launch=switch_cold.collect_grid if self.plan.pop("grid",False) else switch_cold.run
                self.result=launch(**self.plan,stop=self.stop,report=self.status.emit,notify=self.measured.emit)
            elif self.mode == "sequence":
                self.result = switch_sequence.run(**self.plan, stop=self.stop,report=self.status.emit, notify=self.measured.emit)
            elif self.mode == "calibrate":
                self.result = switch_calibrate.collect(**self.plan, stop=self.stop,
                                                       report=self.status.emit, notify=self.measured.emit)
            elif self.mode == "soft":
                self.result = switch_soft.run(*self.plan, stop=self.stop,
                                              report=self.status.emit, notify=self.measured.emit)
            else:
                self.result = switch_usb.work(self.mode, plan=self.plan, stop=self.stop,
                                              report=self.status.emit, notify=self.measured.emit)
        except Exception as e:
            self.error = str(e) or type(e).__name__


class TargetSearchWorker(QThread):
    status=Signal(str)

    def __init__(self,target,player,rom,table=None,*,gender="male",local=False):
        super().__init__()
        self.target,self.player,self.rom,self.table=target,player,rom,table
        self.gender,self.local=gender,local
        self.stop=Event()
        self.error=None
        self.result=None

    def run(self):
        try:
            if self.local:
                self.result=named_finder.solve(self.rom,self.target,self.player,self.gender,
                                               report=self.status.emit,stop=self.stop.is_set)
                if not self.result:self.error="搜索已停止。" if self.stop.is_set() else "本轮未精确命中。再次搜索会继续核对其余候选。"
            else:
                table=self.table or switch_search.name_table(self.player,self.rom,gender=self.gender,
                                                             report=self.status.emit,stop=self.stop)
                rows=switch_search.search(self.target,table=table,player=self.player,gender=self.gender,limit=100)
                self.result=(rows,table)
        except Exception as exc:
            self.error=str(exc) or type(exc).__name__


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("火叶 TIDFinder")
        self.setWindowIcon(make_icon())
        self.resize(1140, 762)
        self.setMinimumSize(990, 650)
        self.paths = read_json(HOME / "games.json", {})
        if not isinstance(self.paths, dict):
            self.paths = {}
        self.worker = None
        self.usb_worker = None
        self.target_worker=None
        self.target_table=None
        self.evidence=None
        self.pick_verified=None
        self.target_table_player=None
        self.target_query_gender=None
        self.local_result=None
        self.target_run_pending=False
        self.closing = False
        self.rows = []
        self.target = 0
        self.near_rows = []
        host = QWidget()
        host.setObjectName("base")
        self.setCentralWidget(host)
        outer = QVBoxLayout(host)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        top = QFrame()
        top.setObjectName("top")
        bar = QHBoxLayout(top)
        bar.setContentsMargins(21, 13, 21, 13)
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(QSize(38, 38)))
        bar.addWidget(logo)
        bar.addSpacing(5)
        bar.addWidget(label("火叶 TIDFinder", "brand"))
        bar.addSpacing(8)
        self.engine_name = label("GBA  /  mGBA", "sub")
        bar.addWidget(self.engine_name)
        bar.addStretch()
        self.game = QComboBox()
        for k, (title, _) in GAMES.items():
            self.game.addItem(title, k)
        self.game.setMinimumWidth(170)
        self.file_button = button("选择游戏文件", self.choose_file)
        self.game_caption = label("计时表  ", "toptext")
        bar.addWidget(self.game_caption)
        bar.addWidget(self.game)
        bar.addSpacing(4)
        bar.addWidget(self.file_button)
        self.usb_caption = label("Switch  /  USB-Botbase     ·     USB 自动识别", "toptext")
        bar.addWidget(self.usb_caption)
        self.usb_caption.hide()
        outer.addWidget(top)
        wrap = QVBoxLayout()
        wrap.setContentsMargins(20, 3, 20, 14)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        wrap.addWidget(self.tabs)
        outer.addLayout(wrap, 1)
        self.message = label("", "status")
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)
        outer.addWidget(self.message)
        self.build_tid()
        self.build_near()
        self.build_guide()
        self.build_usb()
        self.tabs.currentChanged.connect(self.update_header)
        self.game.currentIndexChanged.connect(self.change_game)
        self.change_game()
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(self.width(), screen.width() - 12), min(self.height(), screen.height() - 48))

    def page(self, name):
        tab = QWidget()
        self.tabs.addTab(tab, name)
        box = QHBoxLayout(tab)
        box.setContentsMargins(0, 11, 0, 0)
        box.setSpacing(14)
        left, a = panel()
        left.setFixedWidth(292)
        right, b = panel()
        box.addWidget(left)
        box.addWidget(right, 1)
        return a, b

    def build_usb(self):
        self.usb_index = self.tabs.count()
        left, right = self.page("Switch USB")
        self.usb_kind = QComboBox()
        self.usb_kind.addItems(["键盘快速试号", "软复位对照  ·  英文火红", "实机 TID 反查  ·  英文火红",
                                "预测与标定  ·  英文火红", "低频冷启动  ·  Ten Lines","单项对照  ·  完整重开",
                                "目标搜索  ·  英文火红"])
        left.addWidget(self.usb_kind)
        self.usb_menu = QComboBox()
        self.usb_menu.addItem("普通存档  ·  有 CONTINUE", "ordinary")
        self.usb_menu.addItem("无旧档  ·  直接进入操作说明", "empty")
        left.addWidget(self.usb_menu)
        self.target_labels=[label("目标 TID", "h"),label("00000 – 65535", "small")]
        left.addLayout(line(self.target_labels[0], None, self.target_labels[1]))
        self.usb_tid = QLineEdit("00000")
        self.usb_tid.setObjectName("big")
        left.addWidget(self.usb_tid)
        self.usb_rounds = spin(1, 10000, 1)
        self.usb_wait = spin(15, 3600, 40)
        self.usb_step = spin(0, 120, 1)
        self.usb_select = spin(0, 6, 0)
        self.quick_panel = QWidget()
        quick = QVBoxLayout(self.quick_panel)
        quick.setContentsMargins(0, 0, 0, 0)
        quick.setSpacing(9)
        for title, field in [("最多尝试", self.usb_rounds), ("确认等待", self.usb_wait),
                             ("每轮增加", self.usb_step), ("SELECT", self.usb_select)]:
            field.setSuffix(" 次" if field in (self.usb_rounds, self.usb_select) else " 帧")
            field.setMinimumWidth(106)
            quick.addLayout(line(label(title), None, field))
        quick.addWidget(label("从 START 或最后一次 SELECT 到确认 A，按游戏 VBlank 计时。这段等待只是 F2 的一部分。", "small", True))
        quick.addStretch()
        quick.addWidget(label("停在主角取名的空白键盘，光标保持左上角。日版输入「あ」，英文版输入 A。", "note", True))
        self.usb_resume = QCheckBox("从上次的名字确认框继续")
        self.usb_resume.setToolTip("先复核主角名和 TID。已命中则停留，未命中则按 B 返回取名。")
        quick.addWidget(self.usb_resume)
        left.addWidget(self.quick_panel, 1)
        self.soft_panel = QWidget()
        soft = QVBoxLayout(self.soft_panel)
        soft.setContentsMargins(0, 0, 0, 0)
        soft.addWidget(label("每轮 SELECT 次数", "h"))
        self.usb_cases = QComboBox()
        for desc, cases in [
            ("基线  ·  0 次", "0"), ("0 → 1 → 1 → 0", "0,1,1,0"),
            ("0 → 2 → 2 → 0", "0,2,2,0"), ("0 → 3 → 3 → 0", "0,3,3,0"),
            ("一次  ·  第 180 / 181 帧", "1,1b,1b,1"),
            ("0 → 1 → 2 → 3 → 3 → 2 → 1 → 0", "0,1,2,3,3,2,1,0")]:
            self.usb_cases.addItem(desc, cases)
        soft.addWidget(self.usb_cases)
        soft.addWidget(label("计划 F1 2673，F2 587。首字 A 在第 90 帧，START 在第 130 帧。SELECT 从第 180 帧起，每隔 50 帧一次。", "small", True))
        soft.addStretch()
        soft.addWidget(label("仅适用已有存档的英文火红。停在主菜单或主角取名页。每轮会软复位，放弃未保存进度，重新选择新游戏。", "note", True))
        left.addWidget(self.soft_panel, 1)
        self.soft_panel.hide()
        self.find_panel = QWidget()
        find = QVBoxLayout(self.find_panel)
        find.setContentsMargins(0, 0, 0, 0)
        find.setSpacing(10)
        self.usb_lookup = button("查找实机参数", self.hardware_lookup)
        self.usb_preview=button("按帧预测",self.preview_selected)
        find.addLayout(line(self.usb_lookup,self.usb_preview))
        self.find_count = label("可离线查找，执行时才连接主机。", "small", True)
        find.addWidget(self.find_count)
        self.find_list = QComboBox()
        self.find_list.activated.connect(self.choose_hardware_id)
        find.addWidget(self.find_list)
        self.find_rounds = spin(1, 1000, 3)
        self.find_rounds.setSuffix(" 轮")
        find.addLayout(line(label("最多尝试"), None, self.find_rounds))
        self.find_probe = QCheckBox("允许测试未验证的方案")
        find.addWidget(self.find_probe)
        self.find_seed = QCheckBox("只跑目标曾出现的初始 seed")
        self.find_seed.setToolTip("限有 seed 记录的实测方案。未匹配时在取名前结束本轮，仍计入尝试上限。")
        find.addWidget(self.find_seed)
        find.addWidget(label("默认只重放实测命中的参数。探测值可能偏离较远，实际读数会加入下次反查。", "small", True))
        find.addStretch()
        find.addWidget(label("从主菜单、无旧档的操作说明或主角取名页开始。每轮软复位，丢弃未保存进度。命中后留在确认框。", "note", True))
        left.addWidget(self.find_panel, 1)
        self.cal_panel = QWidget()
        cal = QVBoxLayout(self.cal_panel)
        cal.setContentsMargins(0,0,0,0)
        cal.setSpacing(9)
        self.cal_mode = QComboBox()
        for caption,key in (("指定 F1、F2","fixed"),("扩充实机计时表","axes"),
                            ("验证未测组合","blind"),("初始 seed 对照","seed"),("结束键长按对照","hold"),
                            ("新游戏时点对照","frame0"),("USB 读取频率对照","load"),("整段脚本对照","sequence")):
            self.cal_mode.addItem(caption,key)
        cal.addWidget(self.cal_mode)
        self.cal_params = QWidget()
        params = QGridLayout(self.cal_params)
        params.setContentsMargins(0,0,0,0)
        self.cal_f1, self.cal_f2 = spin(1400,7200,2674), spin(180,7200,587)
        self.cal_select = QComboBox()
        self.cal_select.addItems(["无","180","180、230"])
        for i,(text,field) in enumerate((("F1",self.cal_f1),("F2",self.cal_f2),("SELECT 帧",self.cal_select))):
            params.addWidget(label(text),i,0)
            params.addWidget(field,i,1)
        params.setColumnStretch(1,1)
        cal.addWidget(self.cal_params)
        self.cal_rounds = spin(1,500,1)
        self.cal_rounds.setSuffix(" 轮")
        cal.addLayout(line(label("最多尝试"),None,self.cal_rounds))
        self.cal_show = button("预测 TID", self.preview_clock)
        cal.addWidget(self.cal_show)
        self.cal_hint = label("","small",True)
        cal.addWidget(self.cal_hint)
        cal.addStretch()
        cal.addWidget(label("离线预测不会按键。实测请选对存档类型，每轮软复位会丢弃未保存进度。读到上方目标即停。","note",True))
        left.addWidget(self.cal_panel,1)
        self.cal_panel.hide()
        self.cal_mode.currentIndexChanged.connect(self.clock_mode)
        self.cal_f1.valueChanged.connect(self.clear_clock)
        self.cal_f2.valueChanged.connect(self.clear_clock)
        self.cal_select.currentIndexChanged.connect(self.clear_clock)
        self.cold_panel=QWidget()
        cold=QVBoxLayout(self.cold_panel)
        cold.setContentsMargins(0,0,0,0)
        cold.setSpacing(7)
        self.cold_path=switch_cold.locate_table()
        self.cold_index=None
        self.cold_seed=QLineEdit("2CEE")
        self.cold_seed.setMaxLength(4)
        self.cold_seed.setFixedWidth(78)
        cold.addLayout(line(label("初始 seed"),None,self.cold_seed,button("查表",self.cold_preview)))
        self.cold_seed.returnPressed.connect(self.cold_preview)
        self.cold_seed.textEdited.connect(self.cold_new_seed)
        self.cold_action=QComboBox()
        self.cold_action.addItems(["命中 seed 后测一次 TID","按目标 TID 验证，命中即停","只验证 seed，停在主菜单","四组标定与交叉预测","按剧情和声音筛选目标 TID"])
        cold.addWidget(self.cold_action)
        self.cold_auto=QCheckBox("自动关闭游戏并重开  ·  用户 2")
        self.cold_auto.setChecked(switch_home.DEVICE.is_file())
        self.cold_auto.setEnabled(switch_home.DEVICE.is_file())
        cold.addWidget(self.cold_auto)
        self.cold_watch=QCheckBox("按键帧抽查  ·  加 6 次读取")
        self.cold_lock=QCheckBox("锁定校正")
        self.cold_lock.setToolTip("每轮都用相同校正，适合比较相同条件的结果。")
        self.cold_watch.setText("按键抽查 +6")
        cold.addLayout(line(self.cold_watch,None,self.cold_lock))
        self.cold_attempts=spin(1,12,3)
        self.cold_adjust=QDoubleSpinBox()
        self.cold_adjust.setRange(-8,8)
        self.cold_adjust.setDecimals(1)
        self.cold_adjust.setSingleStep(.5)
        self.cold_adjust.setValue(4)
        self.cold_adjust.setFixedWidth(76)
        self.cold_f1=spin(switch_sequence.MIN_F1,switch_sequence.MAX_F1,2673)
        self.cold_f2=spin(switch_sequence.MIN_F2,switch_sequence.MAX_F2,587)
        cold.addLayout(line(label("校正"),self.cold_adjust,None,label("轮数"),self.cold_attempts))
        cold.addLayout(line(label("F1"),self.cold_f1,None,label("F2"),self.cold_f2))
        cold.addLayout(line(button("按 TID 反查",self.cold_reverse),button("选时间表",self.choose_table)))
        self.cold_notice=label("","small",True)
        cold.addWidget(self.cold_notice)
        cold.addStretch()
        cold.addWidget(label("英文火红普通存档，MONO、HELP、A。重开会丢弃未保存进度。按键分段执行，停止可能需等约 10 秒。","note",True))
        left.addWidget(self.cold_panel,1)
        self.cold_auto.toggled.connect(self.cold_defaults)
        self.cold_action.currentIndexChanged.connect(self.cold_defaults)
        self.cold_f1.valueChanged.connect(self.cold_clear)
        self.cold_f2.valueChanged.connect(self.cold_clear)
        self.cold_watch.toggled.connect(self.cold_preview)
        self.cold_adjust.valueChanged.connect(self.cold_preview)
        self.cold_panel.hide()
        self.factor_panel=QWidget()
        experiment=QVBoxLayout(self.factor_panel)
        experiment.setContentsMargins(0,0,0,0)
        experiment.addWidget(label("本次只改变", "h"))
        self.factor_kind=QComboBox()
        for code,title in switch_factors.LABELS.items():
            self.factor_kind.addItem(title,code)
        experiment.addWidget(self.factor_kind)
        self.factor_info=label("","note",True)
        experiment.addWidget(self.factor_info)
        self.factor_limit=spin(4,12,7)
        experiment.addLayout(line(label("重开上限"),None,self.factor_limit))
        self.factor_resume=QCheckBox("继续上次中止的同项对照")
        self.factor_resume.setToolTip("保留已完成的轮次。重开上限需要与原批次一致。")
        experiment.addWidget(self.factor_resume)
        experiment.addWidget(label("四轮按 A、B、B、A 排列。偏行重试当前组，计入重开上限。前置条件有变化时保留结果，单独标注。","small",True))
        experiment.addLayout(line(button("上次记录",self.factor_history),button("选时间表",self.choose_table)))
        experiment.addLayout(line(button("预览计划",self.factor_preview),button("导出对照",self.export_factor)))
        experiment.addStretch()
        experiment.addWidget(label("英文火红普通存档，MONO / HELP。仅限已绑定的第二个用户。会关闭游戏，放弃未保存进度。按下停止后，已发送的脚本仍会执行完。","note",True))
        left.addWidget(self.factor_panel,1)
        self.factor_kind.currentIndexChanged.connect(self.factor_preview)
        self.factor_panel.hide()
        self.target_panel=QWidget()
        controls=QVBoxLayout(self.target_panel)
        controls.setContentsMargins(0,0,0,0)
        controls.setSpacing(8)
        self.target_platform=QComboBox()
        self.target_platform.addItems(["Switch 实机候选","mGBA 精确复验"])
        controls.addWidget(self.target_platform)
        self.target_search=button("搜索实机参数",self.search_console,True)
        self.target_csv=button("导出候选",lambda:self.export_console(False))
        self.target_rom=button("选择英文火红 1.1 ROM",self.choose_target_rom)
        self.target_rom_status=label("模拟器需要本地 ROM","small",True)
        registered_rom=self.paths.get("us")
        if registered_rom and Path(registered_rom).is_file():
            self.target_rom_status.setText("已登记")
        self.target_player=QLineEdit("A")
        self.target_player.setMaxLength(32)
        self.target_player.setPlaceholderText("1–7 个英文字母或数字")
        self.target_gender=QComboBox()
        for code,title in switch_name.GENDERS.items():self.target_gender.addItem(title+"主角",code)
        self.target_player.setMinimumWidth(74)
        controls.addLayout(line(label("名字","h"),self.target_player,self.target_gender))
        controls.addLayout(line(self.target_search,self.target_csv))
        controls.addLayout(line(self.target_rom,self.target_rom_status))
        self.target_info=label("","small",True)
        controls.addWidget(self.target_info)
        self.target_auto=QCheckBox("自动关闭并重开游戏")
        self.target_auto.setChecked(switch_home.DEVICE.is_file())
        self.target_strict=QCheckBox("取名前核对音乐节拍")
        self.target_strict.setChecked(True)
        self.target_count=spin(1,200,6)
        controls.addWidget(self.target_auto)
        controls.addWidget(self.target_strict)
        self.target_limit_label=label("重开上限")
        controls.addLayout(line(self.target_limit_label,None,self.target_count))
        self.target_easy=button("导出伊机控时序",lambda:self.export_console(True))
        controls.addWidget(self.target_easy)
        controls.addStretch()
        self.target_guide=label("","note",True)
        controls.addWidget(self.target_guide)
        left.addWidget(self.target_panel,1)
        self.target_panel.hide()
        self.target_rows=[]
        self.target_query=None
        self.target_query_player=None
        self.usb_tid.textEdited.connect(self.clear_console)
        self.target_player.textChanged.connect(self.clear_console)
        self.target_gender.currentIndexChanged.connect(self.clear_console)
        self.target_platform.currentIndexChanged.connect(self.platform_changed)
        self.target_player.returnPressed.connect(self.search_console)
        self.usb_tid.returnPressed.connect(self.search_console)
        self.target_auto.toggled.connect(self.console_options)
        self.find_rows = []
        self.find_target = None
        self.usb_tid.returnPressed.connect(lambda:self.cold_reverse() if self.usb_kind.currentIndex()==4 else None)
        self.usb_tid.textEdited.connect(self.cold_clear)
        self.usb_tid.returnPressed.connect(self.hardware_lookup)
        self.usb_tid.textEdited.connect(self.invalidate_hardware)
        self.usb_tid.textEdited.connect(self.clear_clock)
        self.usb_run = button("开始自动取名", lambda: self.start_usb("run"), True)
        self.usb_cancel = button("停止", self.cancel_usb)
        self.usb_cancel.setEnabled(False)
        left.addLayout(line(self.usb_run, self.usb_cancel))
        self.usb_check = button("只读检测", lambda: self.start_usb("test"))
        self.usb_watch = button("连续观测", lambda: self.start_usb("watch"))
        self.usb_folder = button("打开记录", self.open_usb_folder)
        self.usb_heading=label("主机连接","h")
        self.verified_routes=QComboBox()
        self.verified_routes.setMinimumWidth(182)
        self.verified_routes.setMaximumWidth(250)
        self.verified_routes.setToolTip("载入重开前已指定并在确认框核对过的方案。只搜索，不发按键。")
        self.verified_routes.activated.connect(self.load_verified)
        self.export_checks=button("导出实测",self.export_verified)
        right.addLayout(line(self.usb_heading, None, self.verified_routes,self.export_checks,self.usb_check,self.usb_watch,
                             self.usb_folder))
        self.usb_summary = label("等待连接    ·    先用「只读检测」检查游戏和帧计数", "note", True)
        right.addWidget(self.usb_summary)
        self.usb_table, self.usb_model = table(["轮次", "目标", "读到 TID", "SELECT", "计划等待", "发送间隔", "结果"])
        right.addWidget(self.usb_table, 2)
        right.addWidget(label("运行记录", "h"))
        self.usb_log = QPlainTextEdit()
        self.usb_log.setReadOnly(True)
        self.usb_log.setMaximumBlockCount(400)
        self.usb_log.setStyleSheet("background:#f5f8fa;border:1px solid #dce5e8;border-radius:6px;padding:6px;")
        self.usb_log.setPlainText("使用现有 USB 插件，先关闭 SeedFarmer 等占用连接的工具。\n只读检测和连续观测不会按键。自动取名在命中或达到轮数后停在确认框。")
        right.addWidget(self.usb_log, 1)
        self.usb_table.selectionModel().currentRowChanged.connect(self.console_selected)
        self.usb_fields = [self.verified_routes,self.export_checks,self.target_panel,self.factor_panel,self.cold_panel,self.usb_kind, self.usb_menu, self.usb_cases, self.find_panel, self.cal_panel, self.usb_lookup, self.find_probe, self.find_rounds, self.find_list,
                           self.usb_tid,self.target_player,self.target_search,self.usb_rounds,self.usb_wait,self.usb_step,
                           self.usb_select, self.usb_check, self.usb_watch, self.usb_resume, self.usb_run]
        self.usb_kind.currentIndexChanged.connect(self.usb_mode_changed)
        self.usb_menu.currentIndexChanged.connect(self.menu_changed)
        self.usb_tid.setText("11171")
        self.cold_action.setCurrentIndex(1)
        self.cold_adjust.setValue(3.5)
        self.cold_f2.setValue(588)
        self.usb_kind.setCurrentIndex(4)
        self.refresh_catalog()

    def local_mode(self):
        return self.usb_kind.currentIndex()==6 and self.target_platform.currentIndex()==1

    def refresh_verified(self):
        self.evidence=switch_verify.Ledger.load()
        self.verified_routes.clear()
        items=sorted(self.evidence.verified(),key=lambda pair:(not pair[1].confirmed,pair[0].estimate,
                                                               pair[0].player,pair[0].f1,pair[0].f2))
        n=len({c.estimate for c,_ in items})
        self.verified_routes.addItem(f"实机命中过的 {n} 个 TID")
        for c,stats in items:
            label=f"{c.estimate:05d}   {c.player} · {switch_name.GENDERS[c.gender]}   {stats.label}"
            self.verified_routes.addItem(label,c)

    def load_verified(self,index):
        if self.target_worker or self.usb_worker or self.local_mode():return
        route=self.verified_routes.itemData(index)
        if route is None:return
        self.target_run_pending=False
        self.usb_tid.setText(f"{route.estimate:05d}")
        self.target_player.setText(route.player)
        self.target_gender.setCurrentIndex(self.target_gender.findData(route.gender))
        self.pick_verified=route
        self.search_console()

    def export_verified(self):
        path=switch_usb.output_path("switch-real",".csv")
        try:
            rows=switch_verify.trials()
            switch_verify.export(path,rows)
            self.usb_summary.setText(f"已导出 {len(rows)} 轮实机记录，包含未命中、偏行和中止。")
            self.usb_log.appendPlainText(str(path))
        except (OSError,ValueError) as exc:self.usb_summary.setText(str(exc))

    def platform_changed(self,*args):
        local=self.local_mode()
        for w in (self.target_auto,self.target_strict,self.target_count,self.target_limit_label,
                  self.target_easy,self.usb_run,self.usb_check,self.verified_routes,self.export_checks):
            w.setVisible(not local)
        for w in (self.target_rom,self.target_rom_status):w.setVisible(local)
        self.target_search.setText("搜索并复验" if local else "搜索实机参数")
        self.target_csv.setText("导出按键" if local else "导出候选")
        self.usb_heading.setText("模拟器复验" if local else "实机参数")
        self.usb_log.clear()
        if not local:self.refresh_verified()
        self.usb_log.appendPlainText("英文火红 1.1 · 空白存档 · 从第 0 帧冷启动" if local else "英文火红 · 普通存档 · MONO / HELP · 按名字和性别筛选")
        self.target_run_pending=False
        self.clear_console()
        self.console_options()
        if self.tabs.currentIndex()==self.usb_index:self.update_header(self.usb_index)

    def console_options(self,*args):
        if self.local_mode():
            self.target_guide.setText("英文火红 1.1 · 内置 mGBA · 空白存档。复验成功后导出从启动到结束取名的逐键帧表。")
            return
        auto=self.target_auto.isChecked()
        self.target_count.setEnabled(auto)
        self.target_strict.setEnabled(auto)
        self.target_guide.setText(("从 CONTINUE 或本工具的名字确认框重开，会丢弃未保存进度。命中即停。"
                                   if switch_home.DEVICE.is_file() else "本机未绑定主机界面。请取消自动重开，使用手动启动。")
                                  if auto else "自行重开软件，在完整片头的前 15 秒内点击执行。只跑一轮。")
        if self.usb_kind.currentIndex()==6:
            self.usb_run.setText("重开并找号" if auto else "执行一轮")

    def choose_target_rom(self):
        path,_=QFileDialog.getOpenFileName(self,"选择英文火红 1.1 游戏文件","","GBA 游戏 (*.gba *.zip)")
        if not path:return
        try:
            from emulator import read_rom
            read_rom(path,"us")
            self.paths["us"]=path
            write_json(HOME/"games.json",self.paths)
            self.target_rom_status.setText("已校验")
            self.usb_summary.setText("英文火红 1.1 ROM 校验通过，可开始精确复验。")
        except Exception as exc:
            self.target_rom_status.setText("文件校验失败，请选择英文火红 1.1。")
            self.usb_summary.setText(str(exc))

    def clear_console(self,*args):
        if self.usb_kind.currentIndex()!=6 or self.usb_worker or self.target_worker:return
        self.target_rows=[]
        self.target_info.setToolTip("")
        self.target_query=None
        self.target_query_player=None
        self.target_query_gender=None
        self.local_result=None
        self.target_csv.setEnabled(False)
        self.target_easy.setEnabled(False)
        self.usb_model.headers=["目标 TID","依据","F1","F2","校正","指定命中","预计时间"]
        self.usb_model.set_rows([])
        player=self.target_player.text()
        minimum=switch_name.minimum(player) if player.isascii() and player.isalnum() and len(player)<=7 else None
        name_range=f" · F2 {minimum}–{switch_search.MAX_F2} 帧" if minimum is not None else ""
        self.target_info.setText(f"英文火红 · 普通存档 · MONO / HELP\n初始 seed 2CEE · 主角名 {player}{name_range}")
        if self.local_mode():
            self.usb_model.headers=["实测 TID","主角名","性别","F1","F2","SELECT","验证"]
            self.usb_model.set_rows([])
            self.target_info.setText("模拟器的 F1 从第 972 帧开始。\n复验只使用内存，不读取已有存档。")
        self.usb_summary.setText("输入目标 TID、名字并选择性别后按回车。搜索无需连接主机。")

    def search_console(self,*args):
        if self.usb_worker or self.target_worker or self.usb_kind.currentIndex()!=6:return
        self.clear_console()
        try:
            target=parse_id(self.usb_tid)
            player=switch_name.check(self.target_player.text())
            gender=self.target_gender.currentData()
            rom=self.paths.get("us")
            if self.local_mode() and (not rom or not Path(rom).is_file()):
                raise ValueError("请选择英文火红 1.1 的本地游戏文件。")
            if self.target_table is not None and self.target_table_player==(player,gender):
                table=self.target_table
            else:table=None
            self.target_search.setEnabled(False)
            self.target_player.setEnabled(False)
            self.usb_tid.setEnabled(False)
            self.set_usb_busy(True)
            self.usb_cancel.setEnabled(True)
            self.usb_summary.setText(f"正在搜索 {target:05d} · {player} · {switch_name.GENDERS[gender]}主角…")
            self.usb_log.appendPlainText(f"搜索 {player}    ·    {switch_name.GENDERS[gender]}主角    ·    目标 {target:05d}")
            job=TargetSearchWorker(target,player,rom,table,gender=gender,local=self.local_mode())
            self.target_worker=job
            job.status.connect(self.target_status)
            job.finished.connect(self.target_search_finished)
            job.start()
        except (ValueError,KeyError,OSError) as exc:
            self.set_usb_busy(False)
            self.usb_cancel.setEnabled(False)
            self.target_run_pending=False
            self.usb_summary.setText(str(exc))

    def target_status(self,message):
        if self.target_worker:
            self.usb_log.appendPlainText(message)
            self.usb_summary.setText(message)

    def target_search_finished(self):
        job,self.target_worker=self.target_worker,None
        result=job.result
        pick,self.pick_verified=self.pick_verified,None
        if self.closing:
            job.deleteLater()
            self.close()
            return
        self.set_usb_busy(False)
        self.usb_cancel.setEnabled(False)
        if job.error or job.stop.is_set():
            self.usb_summary.setText(job.error or "搜索已取消。")
            self.target_run_pending=False
            self.target_search.setFocus()
            job.deleteLater()
            return
        try:
            target=parse_id(self.usb_tid)
            player=switch_name.check(self.target_player.text())
            gender=self.target_gender.currentData()
            if (target,player,gender,self.local_mode())!=(job.target,job.player,job.gender,job.local):
                raise ValueError("搜索输入已改变，请重新搜索。")
            self.target_query=target
            self.target_query_player=player
            self.target_query_gender=gender
            self.usb_tid.setText(f"{target:05d}")
            if job.local:
                self.local_result=result
                first,plus,taps=switch_name.controls(player)
                self.usb_model.set_rows([(f"{target:05d}",player,switch_name.GENDERS[gender],str(result.f1),
                                         str(result.f2),str(len(taps)),"冷启动通过")],[0])
                self.target_info.setText(f"首字 {first}  ·  START {plus}  ·  SELECT × {len(taps)}\n进入取名 {972+result.f1} 帧，结束 {972+result.f1+result.f2} 帧")
                self.usb_summary.setText(f"mGBA 冷启动复验通过    ·    {player}    ·    {switch_name.GENDERS[gender]}主角    ·    TID {target:05d}    ·    已核对新档")
                self.target_csv.setEnabled(True)
                job.deleteLater()
                return
            rows,table=result
            if not rows:raise ValueError("当前时点范围没有可执行方案。")
            self.target_table=table
            self.target_table_player=(player,gender)
            self.target_rows=rows
            self.refresh_verified()
            stats=[self.evidence.status(r) for r in rows]
            summary=[(f"{r.estimate:05d}",v.label if v.same or v.planned else r.label,str(r.f1),str(r.f2),f"{r.adjust:+g}",
                      f"{v.exact}/{v.planned}" if v.planned else "—",f"{r.seconds//60}分{r.seconds%60:02d}秒")
                      for r,v in zip(rows,stats)]
            self.usb_model.set_rows(summary,[i for i,v in enumerate(stats) if v.exact])
            chosen=next((i for i,r in enumerate(rows) if pick and r.key==pick.key),0)
            if pick:
                for i in range(1,self.verified_routes.count()):
                    if self.verified_routes.itemData(i)==pick:
                        self.verified_routes.setCurrentIndex(i)
                        break
            self.usb_table.selectRow(chosen)
            self.usb_table.scrollTo(self.usb_model.index(chosen,0),QTableView.PositionAtTop)
            self.target_csv.setEnabled(True)
            self.target_easy.setEnabled(True)
            verified=sum(bool(v.exact) for v in stats)
            self.console_selected(self.usb_table.currentIndex())
            verdict=f"{verified} 组指定命中" if verified else "尚无指定命中，候选需实测"
            self.usb_summary.setText(f"{target:05d}    ·    {player}    ·    {switch_name.GENDERS[gender]}主角    ·    F2 {table.early}–{table.max_f2}    ·    {len(rows)} 组    ·    {verdict}")
        except (ValueError,KeyError,OSError) as exc:
            self.usb_summary.setText(str(exc))
            self.target_run_pending=False
        job.deleteLater()
        if self.target_run_pending:
            self.target_run_pending=False
            self.start_usb("run")

    def console_choice(self):
        player=switch_name.check(self.target_player.text())
        if (self.target_query!=parse_id(self.usb_tid) or self.target_query_player!=player
                or self.target_query_gender!=self.target_gender.currentData() or not self.target_rows):
            raise ValueError("请先搜索当前目标。")
        i=self.usb_table.currentIndex().row()
        return self.target_rows[i if 0<=i<len(self.target_rows) else 0]

    def console_selected(self,idx,*args):
        if self.usb_worker or self.usb_kind.currentIndex()!=6 or not 0<=idx.row()<len(self.target_rows):return
        r=self.target_rows[idx.row()]
        v=self.evidence.status(r)
        detail=f"读到 {v.same}/{v.observations} 次 · 指定命中 {v.exact}/{v.planned} 次" if v.observations else "这组参数尚未在实机完成取名。"
        if r.source=="layout":detail="其他名字的相同按键时点，待验证。"
        if r.source=="page":detail="从大小写变化推算，待实机验证。"
        if r.source=="paired":detail="用相同 F1 和 F2 余数下的实机差值推算，待验证。"
        first,plus,taps=switch_name.controls(r.player)
        self.target_info.setText(f"2CEE  ·  第 106 行  ·  {r.adjust:+g} 帧  ·  {'抽查' if r.watch else '低读'}\n首字 {first}   START {plus}   SELECT × {len(taps)}\n{detail}")
        self.target_info.setToolTip("相对进取名帧的 SELECT 时点  " + ("、".join(map(str,taps)) or "无"))

    def export_console(self,easy=False):
        try:
            if self.local_mode():
                r=self.local_result
                if not r or (r.player,r.gender,r.target)!=(self.target_player.text(),self.target_gender.currentData(),parse_id(self.usb_tid)):
                    raise ValueError("请先复验当前主角和目标。")
                path=switch_usb.output_path(f"mgba-{r.target:05d}",".csv")
                named_finder.export(path,r)
                self.usb_log.appendPlainText(str(path))
                self.usb_summary.setText(f"已导出 {path.name}，可点击「打开记录」查看。")
                return
            c=self.console_choice()
            path=switch_usb.output_path(f"{'easycon' if easy else 'candidates'}-{self.target_query:05d}",".csv")
            if easy:
                switch_easycon.export(path,switch_easycon.route(c.f1,c.f2,player=c.player,gender=c.gender))
                self.usb_log.appendPlainText("伊机控时序从说明末页开始，按所选名字和性别安排按键。实际手柄延迟和剧情进度需另行核对。")
            else:switch_search.export(path,self.target_rows)
            self.usb_log.appendPlainText(str(path))
            self.usb_summary.setText(f"已导出 {path.name}，可点击「打开记录」查看。")
        except (ValueError,OSError) as exc:self.usb_summary.setText(str(exc))

    def menu_changed(self, index):
        self.invalidate_hardware()
        self.find_probe.setChecked(False)
        self.find_seed.setChecked(False)
        self.usb_log.clear()
        self.refresh_catalog()
        f0=self.cal_mode.findData("frame0")
        allow=self.usb_menu.currentData()=="ordinary"
        self.cal_mode.model().item(f0).setEnabled(allow)
        if not allow and self.cal_mode.currentIndex()==f0:
            self.cal_mode.setCurrentIndex(0)
        if self.usb_kind.currentIndex()==3:
            self.preview_clock()

    def refresh_catalog(self, book=None):
        self.find_list.clear()
        self.find_list.addItem("从实机读到的 TID 中选择")
        try:
            if book is None:
                book = switch_finder.HardwareBook.load(menu=self.usb_menu.currentData())
            for tid, count in book.catalog():
                self.find_list.addItem(f"{tid:05d}    ·    读到 {count} 次",tid)
            self.find_count.setText(f"实机记录 {book.size} 轮    ·    {book.unique} 个不同 TID")
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.find_count.setText(f"实机记录读取失败。{exc}")

    def choose_hardware_id(self, index):
        tid = self.find_list.itemData(index)
        if tid is not None:
            self.usb_tid.setText(f"{tid:05d}")
            self.hardware_lookup()

    def invalidate_hardware(self, *args):
        self.find_target = None
        self.find_rows = []
        if self.usb_kind.currentIndex()==2:
            self.usb_model.headers = ["来源", "候选 TID", "起点", "F1", "F2", "首字 / +", "SELECT 帧","初始 seed"]
            self.usb_model.set_rows([])
            self.usb_summary.setText("输入目标 TID，点击「查找实机参数」。查询不会连接主机。")

    def hardware_lookup(self):
        if self.usb_kind.currentIndex()!=2 or self.usb_worker: return
        self.invalidate_hardware()
        try:
            target = parse_id(self.usb_tid)
            book = switch_finder.HardwareBook.load(menu=self.usb_menu.currentData())
            rows = book.search(target, 32)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            self.usb_summary.setText(str(exc))
            return
        self.usb_tid.setText(f"{target:05d}")
        self.find_target, self.find_rows = target, rows
        self.refresh_catalog(book)
        items = [(c.label, f"{c.estimate:05d}", str(c.route.base)+(f" (+{c.route.title_offset})" if c.route.menu_at==564 else ""),str(c.route.f1),str(c.route.f2),
                  f"{c.route.letter} / {c.route.plus}", c.route.steps,book.seed_text(c.route,c.estimate)) for c in rows]
        known = [i for i,c in enumerate(rows) if c.source==0]
        self.usb_model.set_rows(items, known)
        if rows:
            self.usb_table.selectRow(0)
            self.usb_table.scrollToTop()
        self.usb_summary.setText(f"目标 {target:05d}    ·    " +
            (f"{len(known)} 套实测方案    ·    选中一行后执行" if known else
             "还没有实测命中。下方为未验证的探测值。" if rows else "无可用的实机记录。"))
        self.usb_log.setPlainText("绿色行曾读到目标。分母只含起点、F1、F2 和取名按键帧相同的记录。\n"
            "实机预测使用其他实测时点，换页预测利用键盘周期。附近读数与目标相差最多 32。计时探测只按时钟估算。\n"
            "起点括号内是标题偏移。F1 从说明末页 A 起算，F2 从进取名 A 起算。\n"
            + ("无旧档直接进入操作说明，跳过主菜单按键。" if book.menu=="empty" else
               "普通存档默认在 540 帧向下，带括号的方案在 564 帧向下。"))

    def hardware_plan(self, target):
        if self.find_target!=target or not self.find_rows:
            self.hardware_lookup()
        if not self.find_rows:
            raise ValueError("没有可执行的方案。")
        index = self.usb_table.currentIndex().row()
        first = self.find_rows[max(0,index)]
        if first.source and not self.find_probe.isChecked():
            raise ValueError("所选参数尚无实测命中。要采样请勾选「允许测试未验证的方案」。")
        return dict(target=target, rounds=self.find_rounds.value(),first=first,allow=self.find_probe.isChecked(),
                    menu=self.usb_menu.currentData(),seed_filter=self.find_seed.isChecked())

    def preview_selected(self):
        i=self.usb_table.currentIndex().row()
        selected=self.find_rows[i].route if 0<=i<len(self.find_rows) else None
        if selected:
            if (selected.base,selected.letter,selected.plus,selected.menu_at)!=(1081,90,130,540) or (
                    selected.taps not in ((),(180,),(180,230))):
                self.usb_summary.setText("此行使用特殊时点。可在左上角切换到「预测与标定」查看标准路线。")
                return
            self.cal_mode.setCurrentIndex(0)
            self.cal_f1.setValue(selected.f1)
            self.cal_f2.setValue(selected.f2)
            self.cal_select.setCurrentIndex(len(selected.taps))
        self.usb_kind.setCurrentIndex(3)

    def cold_defaults(self,*args):
        auto=self.cold_auto.isChecked()
        grid=self.cold_action.currentIndex()==3
        self.cold_lock.setEnabled(not grid)
        self.cold_attempts.setMinimum(4 if grid else 1)
        if grid:
            self.cold_lock.setChecked(True)
            if self.cold_attempts.value()==4:self.cold_attempts.setValue(8)
        self.cold_attempts.setEnabled(auto)
        self.cold_f1.setEnabled(self.cold_action.currentIndex()!=2)
        self.cold_f2.setEnabled(self.cold_action.currentIndex()!=2)
        self.cold_watch.setEnabled(self.cold_action.currentIndex()!=2)
        self.cold_notice.setText(("请停在 CONTINUE 或主角名字确认框。已是目标时保留确认框。"
                                  if self.cold_action.currentIndex()==1 else "从 CONTINUE 或主角名字确认框重开。此模式忽略目标 TID。") if auto else
                                 "手动关闭并重开游戏。进入片头 15 秒内点击开始，无需按键。只跑一轮。")
        if grid:
            self.cold_notice.setText("四组标定需自动重开，按总次数限制。锁定校正，忽略目标 TID。")
        if self.cold_action.currentIndex()==4:
            self.cold_notice.setText("需自动重开。取名前先核对剧情次数和声音计数，不符则跳过。")
        if self.usb_kind.currentIndex()==4:
            self.usb_run.setText("重开并验证" if auto else "开始验证")

    def choose_table(self):
        path,_=QFileDialog.getOpenFileName(self,"选择 Ten Lines 英文火红 Switch 表","","fr_eng_nx.bin (fr_eng_nx.bin)")
        if path:
            self.cold_path=Path(path)
            if self.usb_kind.currentIndex()==5:self.factor_preview()
            else:self.cold_preview()

    def cold_new_seed(self,*args):
        self.cold_index=None
        self.cold_clear()

    def cold_clear(self,*args):
        if self.usb_kind.currentIndex()!=4 or self.usb_worker:return
        self.usb_model.headers=["初始 seed","表行","表内 ms","计划 F1","计划 F2","实测 TID","当时校正","次数"]
        self.usb_model.set_rows([])
        self.usb_summary.setText("输入十六进制初始 seed 查表，或输入五位目标 TID 查冷启动实测。")
        self.usb_log.clear()

    def cold_reverse(self):
        try:
            target=parse_id(self.usb_tid)
            watch=self.cold_watch.isChecked()
            point,method=switch_cold.lookup(switch_cold.history(watch=watch,with_adjust=True).values(),target)
            if not point:raise ValueError(f"当前没有 {target:05d} 的历史或交叉候选。可切换按键抽查或先测一次 TID。")
            seed,index,a,b,_,adjust=point
            self.usb_tid.setText(f"{target:05d}")
            self.cold_seed.setText(f"{seed:04X}")
            self.cold_index=index
            self.cold_f1.setValue(a)
            self.cold_f2.setValue(b)
            if adjust is not None:self.cold_adjust.setValue(adjust)
            if self.cold_action.currentIndex()!=4 or method=="cross":self.cold_action.setCurrentIndex(1)
            self.cold_preview()
            if method=="cross":
                self.cold_lock.setChecked(True)
                self.usb_summary.setText(f"交叉预测 {target:05d}   ·   尚无此组合的实测结果   ·   已锁定校正")
        except (ValueError,OSError) as exc:
            self.cold_clear()
            self.usb_summary.setText(str(exc))

    def cold_preview(self):
        if self.usb_worker or self.usb_kind.currentIndex()!=4:return
        self.cold_clear()
        try:
            from collections import Counter
            seed=switch_cold.seed_number(self.cold_seed.text())
            if not self.cold_path:raise ValueError("点「选时间表」选择 Ten Lines 的 fr_eng_nx.bin。")
            refs=switch_cold.find_seed(self.cold_path,seed)
            self.cold_seed.setText(f"{seed:04X}")
            a,b=self.cold_f1.value(),self.cold_f2.value()
            watch=self.cold_watch.isChecked()
            records=switch_cold.history(watch=watch,with_adjust=True).values()
            style="按键抽查" if watch else "取名静默"
            rows=[]
            for ref in refs:
                c=Counter((v,j) for s,i,x,y,v,j in records
                          if (s,i,x,y)==(seed,ref.index,a,b))
                for (value,j),n in (c.most_common() or [((None,None),0)]):
                    rows.append((f"{seed:04X}",str(ref.index),str(ref.ms),str(a),str(b),
                                 "—" if value is None else f"{value:05d}","—" if j is None else f"{j:+g}",str(n)))
            self.usb_model.set_rows(rows,[i for i,r in enumerate(rows) if r[5]==self.usb_tid.text()])
            self.usb_summary.setText(f"低频冷启动   ·   {style}   ·   seed {seed:04X}    ·    {len(refs)} 个表内时点    ·    实测 {sum(int(r[-1]) for r in rows)} 次")
            try:
                row=switch_cold.choose_row(refs,self.cold_index)
                adj=self.cold_adjust.value()
                prior=switch_cold.forecast(records,row,a,b,adj)
                explanation=f"第 {row.index} 行    ·    校正 {adj:+g}    ·    "+switch_cold.describe_forecast(prior)
                if self.usb_tid.text().isascii() and self.usb_tid.text().isdigit():
                    phase=switch_cold.switch_phase
                    keys=phase.target_signatures(phase.history().values(),seed,row.index,a,b,watch,int(self.usb_tid.text()))
                    if keys:
                        text="、".join(f"剧情 A × {key[0]} / BGM {key[1]}" for key in sorted(keys)[:3])
                        explanation+=f"\n目标 {self.usb_tid.text()} 的取名前记录    ·    {text}"
            except switch_usb.StopTest as exc:
                explanation=str(exc)
            self.usb_log.setPlainText(explanation+"\n"
                "每组按校正和读取方式分开统计。单次记录仅供复验，校正与结果的因果关系未确定。\n"
                "Ten Lines  /  MONO · HELP · A。按标题闪烁计数定位，表内毫秒仅供核对。\n"
                "F1、F2 为计划值。首字 90、START 130、不按 SELECT。seed 不符跳过取名。")
        except (ValueError,OSError,TypeError) as exc:
            self.usb_summary.setText(str(exc))

    def factor_preview(self,*_):
        if self.usb_worker or self.usb_kind.currentIndex()!=5:return
        key=self.factor_kind.currentData()
        unit=switch_factor_report.UNITS[key]
        cases=switch_factors.design(key)
        a,b=[getattr(arm,key) for _,arm in cases[:2]]
        self.factor_info.setText(f"A 组   {a} {unit}     /     B 组   {b} {unit}\n初始 seed 2CEE   ·   校正 +3.5\n标题第 106 行，保留完整片头。")
        self.usb_run.setText("重开并对照")
        self.usb_model.headers=["顺序","组别","F1","F2","SELECT","按住 ms","提前 ms","取名读取"]
        self.usb_model.set_rows([(str(i),k,str(v.entry),str(v.exit),str(v.select),str(v.hold),str(v.lead),str(v.reads))
                                 for i,(k,v) in enumerate(cases,1)],[1,2])
        self.usb_summary.setText(f"{self.factor_kind.currentText()}    ·    A B B A    ·    仅预览，尚未连接")
        self.usb_log.setPlainText("每轮都核对新游戏和说明末页的按键。按键帧推算与直接读数在导出表中区分。\n"
            "首字和 START 计划在第 90、130 帧。SELECT 对照组在第 180 帧按一次。\n"
            "对比第 1、2 轮和第 4、3 轮。比较前先核对剧情、音乐、前置按键帧和游戏进度。\n"
            "实测结果独立保存，不参与普通 TID 预测。")

    def factor_history(self):
        if self.usb_worker:return
        try:
            for file in sorted(switch_usb.DATA.glob("factor-*.jsonl"),reverse=True):
                data=switch_factor_report.analyze(file)
                if not data or data[0]["单项"]!=self.factor_kind.currentText():continue
                self.usb_model.headers=["重开","组别","设置","实机 seed","剧情 A","BGM 基准","TID","状态"]
                keys=["轮次","组别","设置","实机seed","剧情A次数","节拍基准","实测TID","状态"]
                self.usb_model.set_rows([tuple("—" if d[k] in (None,"") else str(d[k]) for k in keys) for d in data])
                checks=switch_factor_report.pairs(data)
                valid=sum(d["状态"]=="完成" for d in data)
                self.usb_summary.setText(f"{self.factor_kind.currentText()}   ·   完成 {valid}/4    ·   前置观测一致 {sum(p['前置观测一致'] for p in checks)}/{len(checks)} 对")
                notes=[file.name]
                for p in checks:
                    diffs="、".join(v for v in (p["同时变化"],p["未捕获"]) if v)
                    outcome=f"前置观测一致，差 {p['原始差B减A']:+d}" if not diffs else f"变化或缺测  {diffs}"
                    notes.append(f"{p['顺序']}   ·   A {p['A实测TID']}    B {p['B实测TID']}    ·    {outcome}")
                self.usb_log.setPlainText("\n".join(notes))
                return
            self.usb_summary.setText("本机还没有该单项的实验记录。")
        except (OSError,ValueError,KeyError,TypeError) as exc:self.usb_summary.setText(str(exc))

    def export_factor(self):
        dest=QFileDialog.getExistingDirectory(self,"选择对照表导出目录")
        if not dest:return
        try:
            results,pairs=switch_factor_report.export(switch_usb.DATA,Path(dest))
            self.usb_summary.setText(f"已导出 {len(results)} 轮记录和 {len(pairs)} 对结果。")
        except (OSError,ValueError,KeyError,TypeError) as exc:self.usb_summary.setText(str(exc))

    def usb_mode_changed(self, index):
        self.target_panel.setVisible(index==6)
        for widget in [self.usb_tid,*self.target_labels]:widget.setVisible(index!=5)
        self.factor_panel.setVisible(index==5)
        self.cold_panel.setVisible(index==4)
        self.usb_watch.setVisible(index not in (4,5,6))
        for button in (self.verified_routes,self.export_checks):button.setVisible(index==6 and not self.local_mode())
        self.usb_menu.setVisible(index in (2,3))
        self.quick_panel.setVisible(index == 0)
        self.soft_panel.setVisible(index == 1)
        self.find_panel.setVisible(index == 2)
        self.cal_panel.setVisible(index == 3)
        self.invalidate_hardware()
        self.usb_run.setVisible(not self.local_mode())
        self.usb_check.setVisible(not self.local_mode())
        self.usb_heading.setText("主机连接")
        if self.tabs.currentIndex()==self.usb_index:self.update_header(self.usb_index)
        if index==6:
            self.platform_changed()
            if not self.local_mode():self.usb_log.appendPlainText("选中一行作为首轮参数。偏行自动重试，推算未命中后换一组。绿色表示重开前指定目标且实机命中。")
            if not self.local_mode():self.search_console()
            return
        if index==5:
            self.factor_preview()
            return
        if index==4:
            self.cold_defaults()
            self.cold_preview()
            return
        if index==3:
            self.clock_mode()
            return
        if index==2:
            self.usb_run.setText("执行反查方案")
            return
        self.usb_run.setText("开始软复位对照" if index else "开始自动取名")
        self.usb_model.headers = (["轮次", "TID", "起点", "F1", "F2", "首字 / +", "SELECT 帧", "关键帧"] if index
                                  else ["轮次", "目标", "读到 TID", "SELECT", "计划等待", "发送间隔", "结果"])
        self.usb_model.set_rows([])
        self.usb_summary.setText("从头重跑    ·    记录游戏收到按键的帧，偏帧样本单独标记" if index else
                                 "快速试号    ·    按 B 返回重试，不能单独判断 SELECT 的影响")

    def clear_clock(self,*args):
        if self.usb_kind.currentIndex()!=3 or self.usb_worker:return
        self.usb_model.headers=["来源","TID","F1","F2","SELECT","次数","与目标差"]
        self.usb_model.set_rows([])
        self.usb_summary.setText("按游戏收到的帧计算    ·    起点 1081    ·    首字 A 90    ·    START 130")

    def clock_mode(self,*args):
        mode=self.cal_mode.currentData()
        self.cal_params.setVisible(mode=="fixed")
        self.cal_rounds.setMaximum(12 if mode=="sequence" else 500)
        self.usb_run.setText("上机实测" if mode=="fixed" else "执行标定")
        self.cal_show.setText("预测 TID" if mode=="fixed" else "预览第一轮")
        self.cal_hint.setText(dict(fixed="填写两个间隔，查看预测与实机历史。可手动改上方目标。",
                                   axes="交替采集进入取名与结束时点。每六轮尝试验证一个新组合。",
                                   blind="在已有计时表内选择整组未实测的组合。每轮按键前写入预测值。",
                                   seed="改变标题按键时点，记录主菜单 seed 和进入取名前的状态。",
                                   sequence="建议 4 轮，观测、静默、静默、观测。脚本下发后约 10 秒内无法中断本段按键。仅支持 2.42。",
                                   load="固定按键，交替使用常规和低频读取。建议跑 8 轮。仅比较 START 之后的读取量。",
                                   frame0="只改变菜单上新游戏 A 的发送帧。六轮依次取 600、598、602、600、596、604。独立记录。",
                                   hold="普通按与长按 210 毫秒交替对照。长按记录单独统计。")[mode])
        self.clear_clock()
        self.preview_clock()

    def calibration_route(self):
        return switch_finder.Route(1081,self.cal_f1.value(),self.cal_f2.value(),
                                   (180,230)[:self.cal_select.currentIndex()])

    def preview_clock(self):
        if self.usb_worker:return
        self.clear_clock()
        try:
            target=parse_id(self.usb_tid)
            book=switch_finder.HardwareBook.load(menu=self.usb_menu.currentData())
            mode=self.cal_mode.currentData()
            r=(self.calibration_route() if mode=="fixed" else switch_finder.Route(1081,2673,587)
               if mode=="sequence" else switch_calibrate.recommend(book,[],mode,0).route)
            predicted=book.forward(r)
            counts=book.records.get(r,{})
            def entry(kind,tid,n):
                return (kind,f"{tid:05d}",str(r.f1),str(r.f2),r.steps,str(n),str(switch_finder.diff(tid,target)))
            items=[]
            if predicted:
                items.append(entry("换页预测" if predicted.transfer else "实机预测",predicted.value,"—"))
            items.extend(entry("已有实测",v,n) for v,n in sorted(counts.items()))
            self.usb_model.set_rows(items,[i for i,item in enumerate(items) if item[0]=="已有实测" and int(item[1])==target])
            result=f"预测 {predicted.value:05d}" if predicted else "缺少交叉点，暂无预测"
            self.usb_summary.setText(f"F1 {r.f1}    ·    F2 {r.f2}    ·    {result}    ·    实测 {sum(counts.values())} 次")
            table=book.timing
            self.usb_log.setPlainText(f"英文火红软复位    ·    {len(table.by_x)} 个开始时点，{len(table.by_y)} 个结束时点。\n"
                "使用其他帧的实机读数估算。模型只覆盖已标定的时点，游戏实际读数可能有偏差。\n"
                + (("使用同一时点的其他键盘布局" if predicted.transfer else f"交叉组合 {predicted.paths} 组")
                   + f"，周期修正 {predicted.correction}。" if predicted else
                   "可选「扩充实机计时表」采集更多时点，或直接上机实测所填帧数。"))
            if len(book.records)<=160:
                errors=[abs(d) for _,_,_,d in table.validation(book.records)]
                if errors:
                    self.usb_log.appendPlainText(f"逐个移除实测时点再预测，共核对 {len(errors)} 条。"
                        f"绝对误差中位数 {median(errors):g}，最大 {max(errors)}，完全一致 {errors.count(0)} 条。")
            seeds=book.seed_observations(r)
            for seed,observations in sorted(seeds.items())[:12]:
                self.usb_log.appendPlainText(f"初始 seed {seed:04X}    ·    "+ "、".join(
                    f"{tid:05d} × {n}" for tid,n in sorted(observations.items())))
            if mode=="sequence":
                self.usb_log.appendPlainText("取名段由主机自行执行。首字、START 和结束 A 在 1500、2166、9783 毫秒。静默轮只核对最终 TID，实收帧未知。")
            elif mode!="fixed":
                self.usb_log.appendPlainText("第一轮  ·  "+switch_calibrate.recommend(book,[],mode,0).describe())
        except (ValueError,KeyError,OSError,switch_usb.StopTest) as exc:
            self.usb_summary.setText(str(exc))
            self.usb_log.clear()

    def update_header(self, index):
        usb = index == self.usb_index
        for w in (self.game, self.game_caption, self.file_button):
            w.setVisible(not usb)
        self.usb_caption.setVisible(usb)
        self.engine_name.setText("USB  /  Switch" if usb else "GBA  /  mGBA")
        if usb and self.local_mode():
            self.usb_caption.setText("英文火红 1.1     ·     从启动复验")
            self.engine_name.setText("GBA  /  mGBA")
            self.notify("逐键复验使用内置 mGBA，模拟器帧数和 Switch 分开。")
        elif usb:
            self.usb_caption.setText("Switch  /  USB-Botbase     ·     USB 自动识别")
            self.notify("建议使用低频冷启动。连续观测和软复位测帧会频繁读取，可能影响声音。")
        elif not self.worker:
            self.notify("正在使用 mGBA 计时表。")

    def open_usb_folder(self):
        try:
            switch_usb.DATA.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(switch_usb.DATA)))
        except OSError as exc:
            self.notify(str(exc))

    def start_usb(self, mode):
        if self.usb_worker or self.worker or self.target_worker or self.local_mode():
            return
        plan = None
        if mode == "run":
            try:
                needs_tid=self.usb_kind.currentIndex()!=5 and (self.usb_kind.currentIndex()!=4 or self.cold_action.currentIndex() in (1,4))
                target = parse_id(self.usb_tid) if needs_tid else None
                if self.usb_kind.currentIndex()==6:
                    player=switch_name.check(self.target_player.text())
                    if (not self.target_rows or self.target_query!=target or
                            self.target_query_player!=player or self.target_query_gender!=self.target_gender.currentData()):
                        self.target_run_pending=True
                        self.search_console()
                        return
                    first=self.console_choice()
                    auto=self.target_auto.isChecked()
                    if auto and not switch_home.DEVICE.is_file():
                        raise ValueError("本机尚未绑定 HOME。可取消自动重开，手动在片头开始。")
                    mode="target"
                    plan=dict(target=target,player=player,gender=self.target_gender.currentData(),table=self.target_table,auto=auto,first=first,
                              strict=auto and self.target_strict.isChecked(),
                              attempts=self.target_count.value() if auto else 1)
                    self.target_rows=[]
                    self.target_csv.setEnabled(False)
                    self.target_easy.setEnabled(False)
                    self.usb_model.headers=["轮次","实机 seed","F1","F2","目标 TID","实测 TID","结果"]
                elif self.usb_kind.currentIndex()==5:
                    if not switch_home.DEVICE.is_file():raise ValueError("单项对照需要已绑定的第二个用户。")
                    if not self.cold_path:raise ValueError("请先选择 Ten Lines 的 fr_eng_nx.bin。")
                    mode="factor"
                    plan=dict(factor=self.factor_kind.currentData(),attempts=self.factor_limit.value(),
                              path=self.cold_path,resume=self.factor_resume.isChecked())
                    self.usb_model.headers=["重开","组别","设置","实机 seed","剧情 A","BGM 基准","TID","状态"]
                elif self.usb_kind.currentIndex()==4:
                    auto=self.cold_auto.isChecked()
                    action=self.cold_action.currentIndex()
                    if not self.cold_path:raise ValueError("请先选择 Ten Lines 的 fr_eng_nx.bin。")
                    seed=switch_cold.seed_number(self.cold_seed.text())
                    row=switch_cold.choose_row(switch_cold.find_seed(self.cold_path,seed),self.cold_index)
                    if action==3:
                        if not auto:raise ValueError("四组标定需要已绑定的自动重开。")
                        switch_cold.rectangle(self.cold_f1.value(),self.cold_f2.value())
                    mode="cold"
                    plan=dict(seed=seed,index=row.index,auto=auto,path=self.cold_path,grid=action==3,name=action!=2,target=target,match_phase=action==4,
                              f1=self.cold_f1.value(),f2=self.cold_f2.value(),adjust=self.cold_adjust.value(),watch=self.cold_watch.isChecked(),
                              attempts=self.cold_attempts.value() if auto else 1,locked=self.cold_lock.isChecked())
                    self.usb_model.headers=["轮次","目标seed","实机seed","表行","校正","重开前","取名前","实测TID","读取次数"]
                elif self.usb_kind.currentIndex()==3:
                    mode="calibrate"
                    method=self.cal_mode.currentData()
                    plan=dict(mode=method,rounds=self.cal_rounds.value(),target=target,menu=self.usb_menu.currentData(),
                              fixed=self.calibration_route() if method=="fixed" else None)
                    if method=="sequence":
                        mode="sequence"
                        plan=dict(arms=("sqqs"*3)[:self.cal_rounds.value()],menu=self.usb_menu.currentData(),target=target)
                    self.usb_model.headers={
                        "sequence":["轮次","方式","段内读取","实机 TID","初始 seed","F1","F2"],
                        "load":["轮次","模式","等待读取","取名读取","实机 TID","初始 seed","关键帧"],
                        "frame0":["轮次","发送帧","实收帧","起点","实机 TID","初始 seed","关键帧"],
                    }.get(method,["轮次","预测 TID","实机 TID","F1","F2","初始 seed","误差"])
                elif self.usb_kind.currentIndex()==2:
                    mode = "find"
                    plan = self.hardware_plan(target)
                    self.find_rows = []
                    self.usb_model.headers = ["轮次","候选 TID","实机 TID","F1","F2","SELECT 帧","结果"]
                elif self.usb_kind.currentIndex():
                    mode = "soft"
                    plan = (self.usb_cases.currentData().split(","), target)
                else:
                    plan = switch_usb.Plan(target, self.usb_rounds.value(), self.usb_wait.value(),
                                           self.usb_step.value(), self.usb_select.value(), self.usb_resume.isChecked())
            except (ValueError,OSError,switch_usb.StopTest) as exc:
                self.usb_summary.setText(str(exc))
                self.notify(str(exc))
                return
            if target is not None:self.usb_tid.setText(f"{target:05d}")
            self.usb_model.set_rows([])
        self.usb_log.clear()
        self.usb_summary.setText("正在连接 Switch USB…")
        self.set_usb_busy(True)
        self.usb_worker = UsbWorker(mode, plan)
        self.usb_worker.status.connect(self.usb_status)
        self.usb_worker.measured.connect(self.usb_record)
        self.usb_worker.finished.connect(self.usb_finished)
        self.usb_worker.start()

    def set_usb_busy(self, active):
        for w in self.usb_fields:
            w.setEnabled(not active)
        for i in range(self.usb_index):
            self.tabs.setTabEnabled(i, not active)
        self.usb_cancel.setEnabled(active)
        if not active and self.usb_kind.currentIndex()==6:self.console_options()

    def cancel_usb(self):
        if self.usb_worker:
            self.usb_worker.stop.set()
            self.usb_cancel.setEnabled(False)
            self.notify("正在停止 USB 测试并释放连接…")
        elif self.target_worker:
            self.target_worker.stop.set()
            self.usb_cancel.setEnabled(False)
            self.notify("正在停止搜索…")

    def usb_status(self, message):
        self.usb_log.appendPlainText(message)
        if self.usb_worker and self.usb_worker.mode == "watch" and message.startswith("VBlank "):
            self.usb_summary.setText(message)
        self.notify(message)

    def usb_record(self, r):
        if isinstance(r,dict) and r.get("mode")=="target_switch":
            state=switch_target.score(r)
            observed=r.get("tid") or r.get("current_tid") or "—"
            row=(str(r["round"]),f"{r['seed']:04X}" if r.get("seed") is not None else "—",
                 str(r["planned_f1"]),str(r["planned_f2"]),f"{r['target']:05d}",observed,state)
            self.usb_model.set_rows(self.usb_model.items+[row],[len(self.usb_model.items)] if state in ("命中","已是目标") else [])
            self.usb_table.scrollToBottom()
            self.usb_summary.setText(f"第 {r['round']} 轮    ·    {state}    ·    实机 {observed}    ·    读取 {r['reads']} 次")
            return
        if isinstance(r,dict) and r.get("mode")=="switch_factor":
            state="中止" if r.get("error") else "完成" if r.get("tid") else "偏行"
            row=(str(r["round"]),r["arm"],switch_factor_report.value(r["factor"],r["settings"]),
                 f"{r['seed']:04X}" if r.get("seed") is not None else "—",str(r.get("story_presses","—")),
                 str((r.get("signature") or ["—"])[0]),r.get("tid","—"),state)
            self.usb_model.set_rows(self.usb_model.items+[row])
            self.usb_table.scrollToBottom()
            self.usb_summary.setText(f"第 {r['round']} 次重开   ·   {r['arm']} 组   ·   {state}   ·   TID {row[-2]}")
            return
        if isinstance(r,dict) and r.get("mode")=="cold_switch":
            tid=r.get("tid","—")
            row=(str(r["round"]),f"{r['target_seed']:04X}",f"{r['seed']:04X}",str(r["index"]),f"{r['adjust']:+g}",r.get("estimate") or "—",r.get("phase_estimate") or "—",tid,str(r["reads"]))
            rows=self.usb_model.items+[row]
            ok=(r.get("target") is None or tid==self.usb_tid.text()) and r.get("seed_hit")
            self.usb_model.set_rows(rows,[len(rows)-1] if ok else [])
            self.usb_table.scrollToBottom()
            self.usb_summary.setText(f"第 {r['round']} 轮    ·    实机 seed {r['seed']:04X}    ·    "+
                ("seed 未匹配，跳过取名" if not r.get("seed_hit") else "剧情或声音不符，跳过取名" if r.get("skipped_phase") else "已命中 seed" if tid=="—" else
                 f"实机 TID {tid}"+("    ·    命中目标" if ok and r.get("target") is not None else "")))
            return
        if isinstance(r,dict) and r.get("skipped_seed"):
            row=(str(r["round"]),r["target"],"—","—","—","—",f"跳过 {r['initial_seed']:04X}")
            self.usb_model.set_rows(self.usb_model.items[-199:]+[row])
            self.usb_table.scrollToBottom()
            self.usb_summary.setText(f"第 {r['round']} 轮    ·    初始 seed {r['initial_seed']:04X} 未匹配，跳过取名")
            return
        if isinstance(r,dict) and r.get("mode")=="keyboard_script":
            actual=r.get("actual")
            row=(str(r["round"]),"静默" if r["quiet"] else "观测",str(r["reads"]),r["tid"],
                 f"{r['initial_seed']:04X}",str(actual[0]) if actual else "—",str(actual[-1]) if actual else "—")
            rows=self.usb_model.items+[row]
            goal=r["tid"]==self.usb_tid.text()
            self.usb_model.set_rows(rows,[len(rows)-1] if goal else [])
            self.usb_summary.setText(f"第 {r['round']} 轮    ·    实机 {r['tid']}    ·    "+
                ("已命中，保留确认框" if goal else "实收帧未观测" if not actual else "关键帧匹配" if r["matched"] else "偏帧"))
            return
        if isinstance(r,dict) and "prediction_error" in r:
            predicted=r.get("estimate")
            diff=r.get("prediction_error")
            result=str(diff) if diff is not None else ("偏帧" if not r["matched"] else "—")
            rows=self.usb_model.items[-199:]+[(str(r["round"]),"—" if predicted is None else f"{predicted:05d}",
                r["tid"],str(r["f1"]),str(r["f2"]),f"{r['seed_menu'][1]:04X}",result)]
            if r.get("case") in ("load","frame0"):
                info=(("低频" if r["quiet"] else "常规",r["idle_reads"],r["name_reads"])
                      if r["case"]=="load" else (r["planned_f0"],r["actual_f0"],r["base"]))
                rows[-1]=(str(r["round"]),*map(str,info),r["tid"],f"{r['seed_menu'][1]:04X}",
                          "匹配" if r["matched"] else "偏帧")
            goal=r["tid"]==self.usb_tid.text()
            self.usb_model.set_rows(rows,[len(rows)-1] if goal else [])
            self.usb_table.scrollToBottom()
            self.usb_summary.setText(f'第 {r["round"]} 轮    ·    实机 {r["tid"]}    ·    '+
                ("已命中，保留确认框" if goal else "实测已记录"))
            return
        if isinstance(r,dict) and "hit" in r:
            def compare(field):
                a,b=r.get("requested_"+field,r[field]),r[field]
                if field=="select":
                    a,b=(" ".join(map(str,v)) or "无" for v in (a,b))
                return str(b) if a==b else f"{a}→{b}"
            rows = self.usb_model.items[-199:] + [(str(r["round"]),r["estimate"],r["tid"],compare("f1"),
                   compare("f2"),compare("select"),("命中" if r["hit"] else "未命中")+
                   ("" if r["matched"] else " · 偏帧"))]
            self.usb_model.set_rows(rows,[len(rows)-1] if r["hit"] else [])
            self.usb_table.scrollToBottom()
            self.usb_summary.setText(f'目标 {r["target"]}    ·    实机 {r["tid"]}    ·    ' +
                                     ("已命中，保留确认框" if r["hit"] else "本轮未命中，实测已记录"))
            return
        if isinstance(r, dict):
            rows = self.usb_model.items + [(str(r["round"]), r["tid"], str(r["base"]), str(r["f1"]), str(r["f2"]),
                    f'{r["letter"]} / {r["start"]}', " ".join(map(str,r["select"])) or "无",
                    "匹配" if r["matched"] else "偏帧")]
            self.usb_model.set_rows(rows, [i for i,v in enumerate(rows) if v[-1]=="匹配"])
            self.usb_table.scrollToBottom()
            self.usb_summary.setText(f'软复位    ·    第 {r["round"]} 轮    ·    TID  {r["tid"]}    ·    ' +
                                    ("命中目标" if r["tid"]==self.usb_tid.text() else
                                     (f'关键帧匹配，其他按键与参考相差 {r["other_diffs"]} 处' if r["matched"] else "有偏帧，记录已保留")))
            return
        rows = self.usb_model.items[-199:] + [
            (str(r.attempt), r.target, r.observed, str(r.select_requested), str(r.wait_requested),
             str(r.wait_observed), "命中" if r.hit else "未命中")]
        self.usb_model.set_rows(rows, [len(rows)-1] if r.hit else [])
        self.usb_table.scrollToBottom()
        self.usb_summary.setText(f"{r.game}    ·    第 {r.attempt} 轮    ·    TID  {r.observed}"
                                 + ("    ·    目标命中" if r.hit else ""))

    def usb_finished(self):
        job, self.usb_worker = self.usb_worker, None
        self.set_usb_busy(False)
        if job.mode in ("soft","find","calibrate"):
            self.refresh_catalog()
        if job.error:
            self.usb_summary.setText("已停止    ·    请查看运行记录")
            self.usb_status(job.error)
        elif job.mode=="target":
            self.refresh_verified()
            self.usb_summary.setText(f"已命中 {self.usb_tid.text()}，停在名字确认框。" if job.result
                                     else f"已达上限，未命中 {self.usb_tid.text()}。可重新搜索后继续。")
        elif job.mode=="factor":
            self.factor_resume.setChecked(False)
            self.factor_history()
        elif job.mode == "test":
            self.usb_summary.setText(f"USB 已连接    ·    {job.result.stage}    ·    VBlank  {job.result.vb}")
            if getattr(job.result, "verified", False):
                self.usb_summary.setText(self.usb_summary.text() + f"    ·    TID  {job.result.word:05d}")
        elif job.mode in ("run","soft","find","calibrate","sequence","cold") and job.result and not self.usb_model.items:
            self.usb_summary.setText(f"当前 TID  {self.usb_tid.text()}    ·    目标已命中，保留确认框")
        job.deleteLater()
        if self.closing:
            self.close()

    def build_tid(self):
        left, right = self.page("TID 反查")
        left.addLayout(line(label("目标 TID", "h"), None, label("00000 – 65535", "small")))
        self.tid = QLineEdit("00000")
        self.tid.setObjectName("big")
        self.tid.returnPressed.connect(self.search)
        self.tid.textEdited.connect(self.invalidate)
        left.addWidget(self.tid)
        self.radius = spin(0, 128, 8)
        self.limit = spin(1, 5000, 128)
        self.radius.setPrefix("± ")
        self.limit.setSuffix(" 组")
        self.limit.setToolTip("单轮自动验证的上限。再次运行会略过已验证的帧。")
        self.ranges = [spin(0, 9999, 0) for _ in range(4)]
        for w in (*self.ranges, self.radius):
            w.valueChanged.connect(self.invalidate)
        self.reset_button = button("重置", self.reset_ranges)
        grid = QGridLayout()
        grid.setVerticalSpacing(9)
        for j, text in enumerate(("F1", "F2")):
            grid.addWidget(label(text), j, 0)
            grid.addWidget(self.ranges[2*j], j, 1)
            grid.addWidget(label("至", "small"), j, 2)
            grid.addWidget(self.ranges[2*j+1], j, 3)
        left.addLayout(line(label("搜索范围", "h"), None, self.reset_button))
        left.addLayout(grid)
        left.addLayout(line(label("候选容差"), None, self.radius))
        left.addLayout(line(label("每轮验证"), None, self.limit))
        self.query = button("查找候选", self.search)
        self.auto = button("自动验证", self.automatic, True)
        self.abort = button("停止验证", self.cancel)
        self.abort.hide()
        left.addLayout(line(self.query, self.auto, self.abort))
        left.addStretch()
        left.addWidget(label("容差只影响候选范围。只有模拟器读到目标号码，才标记为命中。", "small", True))
        self.summary = label("", "h")
        self.only = QCheckBox("仅看命中")
        self.only.toggled.connect(self.redraw)
        self.export_tid = button("导出 CSV", self.export)
        right.addLayout(line(self.summary, None, self.only, self.export_tid))
        self.results, self.model = table(["验证状态", "F1", "F2", "预测 TID", "实测 TID", "距目标", "区间秒数"])
        self.results.selectionModel().selectionChanged.connect(self.detail)
        self.results.doubleClicked.connect(lambda *_: self.recheck())
        right.addWidget(self.results, 1)
        self.info = label("", "note", True)
        right.addWidget(self.info)
        self.copy_plan = button("复制方案", self.copy)
        self.replay_button = button("冷启动复验", self.recheck, True)
        self.to_near = button("查看邻帧", self.open_near)
        right.addLayout(line(self.to_near, None, self.copy_plan, self.replay_button))

    def build_near(self):
        left, right = self.page("邻帧校准")
        left.addWidget(label("中心帧", "h"))
        self.center1 = spin(0, 9999, 0)
        self.center2 = spin(0, 9999, 0)
        self.distance = spin(0, 8, 2)
        self.distance.setPrefix("± ")
        self.observed = QLineEdit()
        self.observed.setPlaceholderText("可选，用于反查偏移")
        left.addLayout(line(label("F1"), self.center1, label("F2"), self.center2))
        left.addLayout(line(label("邻帧半径"), None, self.distance))
        left.addWidget(label("实际读到的 TID", "h"))
        left.addWidget(self.observed)
        self.observed.returnPressed.connect(self.near_search)
        self.near_query = button("查看邻帧", self.near_search)
        self.scan = button("逐帧实测", self.scan_near, True)
        self.stop_near = button("停止实测", self.cancel)
        self.stop_near.hide()
        left.addLayout(line(self.near_query, self.scan, self.stop_near))
        left.addStretch()
        left.addWidget(label("填入观察值后，优先显示实测相符的帧。偏移量是相对中心帧的差值，未验证的结果仅供参考。", "small", True))
        self.near_title = label("附近的 TID", "h")
        self.export_near = button("导出 CSV", lambda: self.export(True))
        right.addLayout(line(self.near_title, None, self.export_near))
        self.near_table, self.near_model = table(["状态", "F1", "F2", "Δ F1", "Δ F2", "预测 TID", "实测 TID"])
        self.near_table.doubleClicked.connect(lambda *_: self.use_near())
        right.addWidget(self.near_table, 1)
        self.near_hint = label("", "note", True)
        right.addWidget(self.near_hint)
        self.apply_near = button("按这组帧反查", self.use_near)
        right.addLayout(line(label("双击一行可带入反查页。", "small"), None, self.apply_near))
        for w in (self.center1, self.center2, self.distance):
            w.valueChanged.connect(self.near_search)
        self.observed.textEdited.connect(self.near_search)

    def build_guide(self):
        left, right = self.page("操作时间轴")
        left.addWidget(label("当前方案", "h"))
        self.guide_values = label("", "output", True)
        left.addWidget(self.guide_values)
        self.guide_status = label("", "note")
        left.addWidget(self.guide_status)
        left.addWidget(label("F1、F2 是区间长度。帧号从 0 开始，按键均持续 1 帧。每帧约 16.74 毫秒。", "small", True))
        left.addWidget(button("复制帧序列", self.copy))
        left.addStretch()
        left.addWidget(label("适用条件为 mGBA、内置 BIOS、空白存档和默认设置。尚未做 Switch 实机标定。", "note", True))
        right.addWidget(label("从冷启动到生成 TID", "h"))
        self.timeline, self.time_model = table(["起点帧", "操作", "画面或作用"])
        header = self.timeline.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        self.timeline.setColumnWidth(0, 100)
        right.addWidget(self.timeline, 1)
        right.addWidget(label("TID 取自退出主角取名页时的 Timer1。进出两端的时钟偏差分别建表，光标、音频与按键时序会留下误差。", "small", True))

    def notify(self, message):
        self.message.setText(message)

    def change_game(self):
        self.profile = Profile.load(self.game.currentData())
        self.reset_ranges()
        p = self.profile
        self.center1.setRange(p.first, p.last)
        self.center2.setRange(MIN_F2, p.max_f2)
        self.center1.setValue(p.first)
        self.center2.setValue(MIN_F2)
        self.observed.clear()
        self.refresh_file()
        self.invalidate()
        if self.search() and self.selected():
            self.center1.setValue(self.selected().f1)
            self.center2.setValue(self.selected().f2)
        self.near_search()

    def invalidate(self, *_):
        if self.worker:
            return
        self.all_rows = []
        self.redraw()
        self.summary.setText("等待搜索")
        self.notify("输入 TID 后点击“查找候选”或“自动验证”。")

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择当前版本的游戏文件", "", "GBA 游戏 (*.gba *.zip)")
        if path:
            from emulator import read_rom
            try:
                k = self.profile.key
                read_rom(path, k)
                self.paths[k] = path
                write_json(HOME / "games.json", self.paths)
                self.refresh_file()
                self.notify("文件校验通过。模拟器只在内存中运行，不读取已有存档。")
            except Exception as exc:
                self.notify(str(exc))

    def refresh_file(self):
        path = self.paths.get(self.profile.key, "")
        found = bool(path and Path(path).is_file())
        self.file_button.setText("更换游戏文件" if found else "选择游戏文件")
        self.file_button.setToolTip(path if found else "搜索无需游戏文件，模拟器验证需要对应版本。")
        return path if found else None

    def reset_ranges(self):
        p = self.profile
        for i, w in enumerate(self.ranges):
            a, b = (p.first, p.last) if i < 2 else (MIN_F2, p.max_f2)
            w.setRange(a, b)
            w.setValue(b if i % 2 else a)
        self.ranges[-1].setToolTip(f"可用帧同时满足 F1 + F2 ≤ {p.first + p.max_f2}。")

    def search(self):
        if self.worker:
            return False
        try:
            target = parse_id(self.tid)
            a, b, c, d = (w.value() for w in self.ranges)
            rows = self.profile.search(target, self.radius.value(), (a, b), (c, d))
        except ValueError as exc:
            self.notify(str(exc))
            return False
        self.target = target
        self.tid.setText(f"{target:05d}")
        self.only.blockSignals(True)
        self.only.setChecked(False)
        self.only.blockSignals(False)
        self.all_rows = rows
        self.redraw()
        p = self.profile
        if not rows:
            self.notify(f"未找到候选。可增大容差或放宽范围，计时表覆盖 F1 + F2 ≤ {p.first+p.max_f2}。")
        elif any(r.actual == target for r in rows):
            self.notify("已找到模拟器实测命中。可复制方案，或在“操作时间轴”中查看按键帧。")
        else:
            self.notify("尚无实测命中。点击“自动验证”让 mGBA 逐组检查候选。")
        return True

    def redraw(self):
        hits = [r for r in self.all_rows if r.actual == self.target]
        self.rows = hits if self.only.isChecked() else self.all_rows
        self.summary.setText(f"{self.target:05d}    ·    {len(hits)} 组命中    /    {len(self.all_rows):,} 组候选")
        self.model.set_rows([
            ("复验命中" if r.cold and r.actual == self.target else ("已命中" if r.actual == self.target else r.label),
             str(r.f1), str(r.f2), f"{r.predicted:05d}",
             "—" if r.actual is None else f"{r.actual:05d}", f"{delta(r.value, self.target):+d}",
             f"{(r.f1+r.f2)/FPS:.2f}") for r in self.rows],
            [i for i, r in enumerate(self.rows) if r.actual == self.target])
        if self.rows:
            self.results.selectRow(0)
            self.results.scrollToTop()
        self.detail()

    def selected(self):
        i = self.results.currentIndex().row()
        return self.rows[i] if 0 <= i < len(self.rows) else None

    def detail(self, *_):
        r = self.selected()
        self.copy_plan.setEnabled(bool(r))
        self.to_near.setEnabled(bool(r) and self.worker is None)
        self.replay_button.setEnabled(bool(r) and self.worker is None)
        if not r:
            self.info.setText("没有可显示的结果。可取消“仅看命中”或修改搜索条件。")
            self.guide_values.setText("—")
            self.guide_status.setText("请先选择结果")
            self.time_model.set_rows([])
            return
        status = "冷启动已复验" if r.cold else ("取名后已实测" if r.actual is not None else "尚未验证")
        self.info.setText(f"{status}    ·    {'实测' if r.actual is not None else '预测'} TID  {r.value:05d}"
                          f"    ·    F1  {r.f1/FPS:.3f} 秒    /    F2  {r.f2/FPS:.3f} 秒")
        self.guide_values.setText(f"F1   {r.f1:>7}\nF2   {r.f2:>7}\n\nTID    {r.value:05d}")
        self.guide_status.setText(status)
        self.time_model.set_rows(self.route(r))

    def route(self, r):
        us = self.profile.key == "us"
        f1 = 972 + r.f1
        f2 = f1 + r.f2
        return [
            ("0", "全新启动", "空白存档，默认设置"),
            ("180", "每 60 帧按 A，共 13 次", "跳过片头，进入新游戏"),
            ("972", f"每 10 帧按 A，共 {216 if us else 158} 次", "皮卡丘说明末页，F1 开始"),
            (str(f1), "A", "进入主角取名，F2 开始"),
            (str(f1 + 90), "A", "输入 A" if us else "输入 あ"),
            (str(f1 + 130), "START", "光标移至结束"),
            (str(f2), "A", "确认主角名字"),
            (str(f2 + 25), "读取 TID", "确认取名计时结束"),
        ]

    def copy(self):
        r = self.selected()
        if r is None:
            self.notify("请先在 TID 页选择方案。")
            return
        lines = [GAMES[self.profile.key][0], self.info.text(),
                 f"F1={r.f1}  F2={r.f2}  ·  mGBA 空白存档，每次按键 1 帧"]
        lines.extend("  ".join(items) for items in self.route(r))
        QApplication.clipboard().setText("\n".join(lines))
        self.notify("已复制完整方案和按键时间轴。")

    def automatic(self):
        if not self.search():
            return
        if any(r.actual == self.target for r in self.all_rows):
            if self.all_rows[0].cold:
                self.notify("已有通过冷启动复验的命中。可复制方案或更换搜索范围。")
            else:
                self.recheck()
            return
        plan = self.profile.plan(self.all_rows, self.target)[:self.limit.value()]
        if plan:
            self.run_job(plan)
        else:
            self.notify("范围内没有剩余候选。请更换帧范围或增大容差。")

    def recheck(self):
        r = self.selected()
        if r and not self.worker:
            self.run_job([r], 'cold')

    def run_job(self, plan, mode='auto'):
        if self.worker:
            return
        path = self.refresh_file()
        if not path:
            self.choose_file()
            path = self.refresh_file()
        if not path:
            self.notify("冷启动和自动验证需要版本对应的 .gba 或 .zip，请先选择游戏文件。")
            return
        self.worker = Worker(self.profile, path, self.target, plan, mode)
        self.worker.status.connect(self.notify)
        self.worker.observation.connect(self.record)
        self.worker.finished.connect(self.finish_job)
        self.failure = None
        self.busy(True)
        self.worker.start()

    def busy(self, active):
        self.tabs.setTabEnabled(self.usb_index, not active)
        for w in [self.tid, self.game, self.file_button, self.only, self.query, self.limit,
                  self.radius, self.replay_button, self.export_tid, self.reset_button, self.to_near,
                  self.near_query, self.apply_near, self.center1, self.center2, self.distance,
                  self.export_near, self.observed, *self.ranges]:
            w.setEnabled(not active)
        self.stop_near.setVisible(active)
        self.stop_near.setEnabled(active)
        self.scan.setVisible(not active)
        self.auto.setVisible(not active)
        self.abort.setVisible(active)
        self.abort.setEnabled(active)

    def cancel(self):
        if self.worker:
            self.worker.stop.set()
            if self.tabs.currentIndex() == 2:
                self.tabs.setCurrentIndex(0)
            self.abort.setEnabled(False)
            self.stop_near.setEnabled(False)
            self.notify("正在结束当前模拟并释放核心…")

    def record(self, a, b, t):
        try:
            self.profile.remember(a, b, t)
        except ValueError as exc:
            self.failure = str(exc)
            self.cancel()

    def finish_job(self):
        job, self.worker = self.worker, None
        self.busy(False)
        message = "本轮没有命中。可继续验证剩余候选，已测帧会自动跳过。"
        if job.mode == "near":
            message = f"邻帧实测完成，共验证 {job.complete} 组。"
        if job.stop.is_set():
            message = "已停止，完成的观测已保留。"
        try:
            if job.result:
                a, b, t = job.result
                self.profile.remember(a, b, t, cold=True)
                text = f"F1 {a}    F2 {b}    ·    新档 TID {t:05d}    ·    冷启动已复验"
                message = ("命中目标    ·    " if self.target == t else "未命中    ·    ") + text
            self.profile.save()
        except (ValueError, OSError) as exc:
            self.failure = str(exc)
        self.search()
        self.near_search()
        if job.result:
            pos = next((i for i, r in enumerate(self.rows) if r.pair == job.result[:2]), None)
            if pos is not None:
                self.results.selectRow(pos)
        self.notify(self.failure or job.error or message)
        job.deleteLater()

    def closeEvent(self, event):
        if self.target_worker:
            self.closing=True
            self.target_worker.stop.set()
            self.usb_summary.setText("正在停止离线计时表生成…")
            event.ignore()
            return
        if self.usb_worker:
            self.closing = True
            self.cancel_usb()
            event.ignore()
            return
        if self.worker:
            self.cancel()
            self.worker.finished.connect(self.close)
            event.ignore()
        else:
            event.accept()

    def open_near(self):
        r = self.selected()
        if r:
            self.center1.setValue(r.f1)
            self.center2.setValue(r.f2)
            self.observed.clear()
            self.near_search()
            self.tabs.setCurrentIndex(1)

    def near_search(self):
        if self.worker:
            return False
        a, b = self.center1.value(), self.center2.value()
        try:
            value = parse_id(self.observed) if self.observed.text() else None
            rows = neighbors(self.profile, a, b, self.distance.value())
        except ValueError as exc:
            self.near_model.set_rows([])
            self.near_rows = []
            self.near_hint.setText(str(exc))
            return False
        def key(r):
            dist = abs(r.f1 - a) + abs(r.f2 - b)
            if value is None:
                return (dist, r.f1, r.f2)
            return (r.actual != value, abs(delta(r.value, value)), dist)
        self.near_rows = sorted(rows, key=key)
        self.near_center = a, b
        self.near_value = value
        actual = sum(r.actual is not None for r in rows)
        self.near_title.setText(f"F1 {a}   /   F2 {b}    ·    已测 {actual} / {len(rows)}")
        def hit(r):
            return r.pair == (a, b) if value is None else r.actual == value
        self.near_model.set_rows([
            (r.label, str(r.f1), str(r.f2), f"{r.f1-a:+d}", f"{r.f2-b:+d}", f"{r.predicted:05d}",
             "—" if r.actual is None else f"{r.actual:05d}") for r in self.near_rows],
            [i for i, r in enumerate(self.near_rows) if hit(r)])
        self.near_table.selectRow(0)
        self.near_table.scrollToTop()
        text = "高亮行是中心帧。逐帧实测会跳过已有记录。"
        if value is not None:
            matches = [r for r in self.near_rows if r.actual == value]
            if matches:
                best = matches[0]
                text = f"{value:05d} 有 {len(matches)} 组实测相符，最近偏移为 F1 {best.f1-a:+d}、F2 {best.f2-b:+d}。"
            else:
                text = f"尚无实测结果与 {value:05d} 相符。"
        self.near_hint.setText(text)
        return True

    def scan_near(self):
        if self.near_search():
            plan = [r for r in self.near_rows if r.actual is None]
            if plan:
                self.run_job(plan, "near")
            else:
                self.notify("此范围已有完整实测。")

    def use_near(self):
        i = self.near_table.currentIndex().row()
        if i < 0 or self.worker:
            return
        r = self.near_rows[i]
        self.tid.setText(f"{r.value:05d}")
        for w, n in zip(self.ranges, (r.f1, r.f1, r.f2, r.f2)):
            w.setValue(n)
        self.tabs.setCurrentIndex(0)
        self.search()

    def export(self, near=False):
        model = self.near_model if near else self.model
        if not model.items:
            self.notify("当前没有可导出的结果。")
            return
        k = self.profile.key
        name = f"{k}-near.csv" if near else f"{k}-TID-{self.target:05d}.csv"
        dest, _ = QFileDialog.getSaveFileName(self, "保存当前结果", name, "CSV (*.csv)")
        if dest:
            try:
                with open(dest, "w", newline="", encoding="utf-8-sig") as file:
                    writer = csv.writer(file)
                    if near:
                        extra = ["中心 F1", "中心 F2", "观察 TID"]
                        values = [*self.near_center, "" if self.near_value is None else f"{self.near_value:05d}"]
                    else:
                        extra, values = ["目标 TID"], [f"{self.target:05d}"]
                    writer.writerow(["游戏", *extra, *model.headers, "8 帧修正（周期）"])
                    items = self.near_rows if near else self.rows
                    for row, result in zip(model.items, items, strict=True):
                        writer.writerow([GAMES[k][0], *values, *row, result.adjustment])
                self.notify(f"已导出 {len(model.items):,} 行到 {dest}")
            except OSError as exc:
                self.notify(str(exc))


def run_window(app, window):
    window.target_player.setText("Axen")
    window.target_gender.setCurrentIndex(0)
    window.usb_tid.setText("00107")
    window.usb_kind.setCurrentIndex(6)
    if "--self-test" in sys.argv and window.target_worker:
        window.target_worker.wait()
        app.processEvents()
        if window.target_worker:return 12
    if "--classic" not in sys.argv:
        window.tabs.setCurrentIndex(window.usb_index)
    if "--self-test" in sys.argv:
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        app.processEvents()
        window.tabs.setCurrentIndex(window.usb_index)
        if not window.usb_check.isVisible() or window.usb_worker is not None:
            return 4
        if not window.target_rows or window.console_choice().estimate!=107:return 19
        wanted={("Axen","male",107),("Red","male",172),("May","female",725),
                ("Fire1","male",24709),("Rose","female",10098),
                ("Leaf","female",27320),("Leap","female",27320)}
        for i in range(1,window.verified_routes.count()):
            item=window.verified_routes.itemData(i)
            actor=item.player,item.gender,item.estimate
            if actor not in wanted:continue
            window.load_verified(i)
            if not window.target_worker:return 20
            window.target_worker.wait()
            app.processEvents()
            if window.target_worker or not window.target_rows:return 21
            picked=window.console_choice()
            if (picked.key!=item.key or picked.estimate!=item.estimate or
                    not window.evidence.status(picked).exact or window.usb_worker):return 22
            wanted.remove(actor)
        if wanted:return 23
        window.target_player.setText("Leaf")
        window.target_gender.setCurrentIndex(1)
        window.usb_tid.setText("27320")
        window.target_search.click()
        if not window.target_worker:return 13
        window.target_worker.wait()
        app.processEvents()
        if window.target_worker or not window.target_rows:return 14
        c=window.console_choice()
        if (c.player,c.gender,c.f1,c.f2,c.estimate)!=("Leaf","female",2673,900,27320) or not c.hits:return 15
        window.target_gender.setCurrentIndex(0)
        if window.target_rows or window.target_csv.isEnabled():return 16
        rom=window.paths.get("us")
        if rom and Path(rom).is_file():
            if named_finder.cold_replay(rom,"Leaf","female",3242,834)!=0:return 17
            if named_finder.cold_replay(rom,"Leaf","male",2293,786)!=0:return 18
        window.target_player.setText("A")
        window.usb_tid.setText("11171")
        window.usb_kind.setCurrentIndex(5)
        if len(window.usb_model.items)!=4 or window.usb_worker is not None or window.usb_watch.isVisible():
            return 10
        window.usb_kind.setCurrentIndex(4)
        if window.cold_path:
            window.usb_kind.setCurrentIndex(4)
            window.usb_tid.setText("58797")
            window.cold_reverse()
            if (window.cold_seed.text()!="2CEE" or window.cold_action.currentIndex()!=1 or
                    not any(row[5]=="58797" for row in window.usb_model.items) or window.usb_worker):
                return 9
        window.usb_kind.setCurrentIndex(2)
        window.usb_tid.setText("56818")
        window.usb_lookup.click()
        if (not window.find_rows or window.find_rows[0].source or window.find_rows[0].estimate!=56818
                or window.find_list.findData(56818)<0 or window.usb_worker is not None):
            return 5
        window.usb_menu.setCurrentIndex(1)
        window.usb_tid.setText("02424")
        window.usb_lookup.click()
        if (not window.find_rows or window.find_rows[0].source or window.find_list.findData(2424)<0
                or window.usb_worker is not None):
            return 6
        window.usb_preview.click()
        if window.calibration_route()!=switch_finder.Route(1081,2673,587):
            return 7
        window.cal_mode.setCurrentIndex(window.cal_mode.findData("sequence"))
        if "静默" not in window.usb_log.toPlainText() or window.usb_worker is not None:
            return 8
        window.tabs.setCurrentIndex(0)
        for i in range(window.game.count()):
            window.game.setCurrentIndex(i)
            row = window.selected()
            if not row or row.actual != 0 or not row.cold:
                return 2
            path = window.refresh_file()
            if path and replay(window.profile, path, *row.pair) != 0:
                return 3
        window.close()
        return 0
    window.show()
    return app.exec()


def main():
    if "--usb-check" in sys.argv:
        log = switch_usb.output_path("usb-check", ".txt")
        with log.open("x", encoding="utf-8") as stream:
            try:
                switch_usb.work("test", report=lambda s: print(s, file=stream, flush=True))
                return 0
            except Exception as exc:
                print(str(exc), file=stream)
                return 2
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = Window()
    try:
        return run_window(app, window)
    finally:
        # Release the widget tree (including the models) while Qt's event
        # dispatcher still exists. Do not defer QObject teardown to Python exit.
        if shiboken6.isValid(window):
            shiboken6.delete(window)
        del window
        gc.collect()
        app.shutdown()


if __name__ == "__main__":
    sys.exit(main())
