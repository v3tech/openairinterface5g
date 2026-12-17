"""Instrument-panel styling shared by the live and replay views."""
from matplotlib import font_manager, rcParams, patheffects
from matplotlib.colors import LinearSegmentedColormap
from PyQt5 import QtWidgets as Q

PAPER = "#ffffff"
BLUE = "#1856a3"
ORANGE = "#b84b15"
GOLD = "#ffb541"
TEXT = "#202b36"
MUTED = "#465566"
HEAT = LinearSegmentedColormap.from_list("echo", ["#182536", "#254b7b", "#2384a0", "#72c9b0", "#ffe16c"])

SHEET = """
QWidget {color:#202b36;font-family:"Noto Sans CJK SC",sans-serif;font-size:13px;}
QMainWindow, QWidget#workbench {background:#ffffff;}
QFrame#header {background:#f1f3f5; border-bottom:1px solid #c9cfd5;}
QLabel#heading {font-size:18px;font-weight:600;color:#15202b;}
QLabel#mode {color:#394958;font-size:12px;}
QLabel#diagnostics {color:#35495d;font-size:13px;background:#f3f6fa;border-top:1px solid #d7dee4;padding:5px 15px;}
QFrame#metrics {background:#fff;border-bottom:1px solid #d8dce2;}
QLabel#caption {color:#576778;font-size:12px;}
QLabel#reading {color:#1e2e3e;font-family:"DejaVu Sans Mono";font-size:15px;font-weight:500;}
QLabel#section {color:#224570;font-weight:600;font-size:13px;}
QLabel#value {color:#1b2634;font-size:13px;}
QFrame#toolbar, QGroupBox {background:#f1f3f5;border-top:1px solid #c9cfd5;}
QGroupBox {margin-top:10px;padding:8px;}
QGroupBox::title {subcontrol-origin:margin;left:10px;padding:0 5px;}
QSpinBox,QDoubleSpinBox,QComboBox {background:white;border:1px solid #aab4bf;border-radius:2px;padding:3px 6px;}
QComboBox QAbstractItemView {background:white;color:#1c2e3d;selection-background-color:#e0ebfa;selection-color:#102d56;}
QSpinBox:focus,QDoubleSpinBox:focus,QComboBox:focus {border-color:#205396;}
QPushButton {background:white;border:1px solid #a4afbb;border-radius:3px;padding:5px 12px;}
QPushButton:hover {background:#e6edf6;}
QPushButton:checked {background:#dbe7fa;color:#173d79;}
QPushButton#tab {background:transparent;border:0;border-bottom:3px solid transparent;border-radius:0;padding:10px 12px 8px;color:#3b4a58;}
QPushButton#tab:hover {background:#e2e8ef;}
QPushButton#tab:checked {color:#154c92;border-bottom-color:#1d5da9;font-weight:bold;background:#fff;}
QPushButton#tab:disabled {color:#8a96a2;}
QPushButton#save {background:#235794;border-color:#235794;color:white;}
QPushButton#save:hover {background:#1b4678;}
QPushButton#privacy {background:transparent;border:0;color:#1d5799;font-size:12px;padding:0 2px;}
QCheckBox {spacing:5px;}
QToolTip {color:#1e3042;background:white;border:1px solid #b2bdca;padding:5px;}
"""

def cross_outline():
    return [patheffects.withStroke(linewidth=5.4, foreground="#070d1b", capstyle="projecting")]


def track_cross(axis):
    """A single animated artist keeps the halo and the fix in the same blit."""
    line, = axis.plot([], [], "+", color="#ff3978", ms=16, mew=2.8, animated=True,
                      path_effects=cross_outline())
    return line


def label(text, name):
    item = Q.QLabel(text)
    item.setObjectName(name)
    return item


def metric_row(layout):
    strip = Q.QFrame()
    strip.setObjectName("metrics")
    row = Q.QHBoxLayout(strip)
    row.setContentsMargins(8, 0, 8, 0)
    row.setSpacing(0)
    layout.addWidget(strip)
    values = []
    for i, title in enumerate(("下行载频", "IQ 采样率", "有效 TX 窗", "起始样点时间戳")):
        cell = Q.QWidget()
        box = Q.QHBoxLayout(cell)
        box.setContentsMargins(9, 7, 10, 7)
        box.setSpacing(12)
        box.addWidget(label(title, "caption"))
        value = label("—", "reading")
        box.addWidget(value)
        box.addStretch()
        row.addWidget(cell, 1)
        values.append(value)
    return values


def plot_defaults():
    fonts = {f.name for f in font_manager.fontManager.ttflist}
    families = [name for name in ("Noto Sans CJK SC", "Noto Sans CJK JP", "Droid Sans Fallback") if name in fonts]
    rcParams.update({
        "font.family": families + ["DejaVu Sans"], "axes.unicode_minus": False,
        "axes.facecolor": PAPER, "figure.facecolor": PAPER, "axes.edgecolor": "#94a1af",
        "text.color": TEXT, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
        "axes.titlecolor": TEXT, "axes.titleweight": 500, "axes.titlesize": 11, "axes.titlelocation": "left",
        "axes.labelsize": 9, "xtick.labelsize": 8, "ytick.labelsize": 8,
        "legend.facecolor": PAPER, "legend.edgecolor": "#94a1af", "legend.fontsize": 8,
        "grid.color": "#d9e0e7", "grid.linewidth": .6, "axes.axisbelow": True, "axes.spines.top": False, "axes.spines.right": False,
    })
