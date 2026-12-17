"""Display the most recent UE counters without subprocesses on Qt's thread."""
import json
import time
from PyQt5 import QtCore, QtWidgets as Q
from theme import label


class PhonePanel(Q.QFrame):
    def __init__(self, path):
        super().__init__()
        self.path = path
        self.setObjectName("metric")
        row = Q.QHBoxLayout(self)
        row.setSpacing(17)
        row.setContentsMargins(16, 6, 16, 8)
        self.cells = []
        for i, title in enumerate(("终端与会话", "终端测量", "下行链路", "上行链路")):
            grid = Q.QGridLayout()
            grid.setVerticalSpacing(1)
            grid.setHorizontalSpacing(12)
            row.addLayout(grid, 1)
            heading = label(title, "section")
            grid.addWidget(heading, 0, 0, 1, 2)
            if not i:
                self.reveal = Q.QPushButton("显示 IMSI")
                self.reveal.setCheckable(True)
                self.reveal.setObjectName("privacy")
                self.reveal.clicked.connect(self.refresh)
                grid.addWidget(self.reveal, 0, 1, QtCore.Qt.AlignRight)
            for j in range(4):
                key, value = label("", "caption"), label("", "value")
                value.setTextFormat(QtCore.Qt.PlainText)
                value.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                grid.addWidget(key, j+1, 0)
                grid.addWidget(value, j+1, 1)
                self.cells.append((key, value))
            if i < 3:
                rule = Q.QFrame()
                rule.setFixedWidth(1)
                rule.setStyleSheet("background:#dae0e5")
                row.addWidget(rule)
        self.setToolTip("IMSI 由 AMF 注册记录与基站 RRC 匹配，移动网 IP 来自核心网 SMF 会话。无法确认时显示 —。\n"
                        "SSB 显示最近一次 RRC 报告。MAC 为 OAI goodput，BLER 为块错误率，错误数为累计值。\n"
                        "启用空闲填充时，SDU 为实际交给 MAC 的数据，调度速率含填充。PRB 和 MCS 为最近一次新传。— 表示无新数据。")
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        self.refresh()

    def refresh(self):
        try:
            d = json.loads(self.path.read_text())
            if not 0 <= time.time()-d["time"] < 5:
                d = {}
        except (OSError, ValueError, KeyError, TypeError):
            d = {}
        def v(key, suffix=""):
            return d[key]+suffix if key in d else "—"
        def bler(key):
            return f"{100*float(d[key]):.2f}%" if key in d else "—"
        show = self.reveal.isChecked()
        self.reveal.setText("隐藏 IMSI" if show else "显示 IMSI")
        imsi = v("imsi")
        if not show and len(imsi) >= 4:
            imsi = "•"*(len(imsi)-4)+imsi[-4:]
        rows = [
            ("无线状态", d.get("status", "统计离线")), ("IMSI", imsi),
            ("移动网 IP", v("ip") if d.get("ip_source") == "SMF" and "imsi" in d else "—"),
            ("RNTI", v("rnti")),
            ("CQI / RI / PMI", f"{v('cqi')} / {v('ri')} / {v('pmi')}"),
            ("SS-RSRP / RSRQ", v("ss"," dBm")+" / "+v("rsrq"," dB")),
            ("SS-SINR / PH", v("sinr"," dB")+" / "+v("ph"," dB")),
            ("平均 RSRP", v("rsrp"," dBm")),
            ("MAC 有效吞吐", v("dl"," Mbps")),
            ("MCS / BLER", v("dlmcs")+" / "+bler("dlbler")),
            ("累计错块", v("dlerr")),
            ("最近分配 PRB", v("prbs")),
            ("MAC 有效吞吐", v("ul"," Mbps")),
            ("MCS / BLER", v("ulmcs")+" / "+bler("ulbler")),
            ("累计错块", v("ulerr")),
            ("SNR / RSSI", v("snr"," dB")+" / "+v("rssi"," dB"))]
        if "idle" in d:
            rows[8] = ("SDU / 调度速率", v("dl")+" / "+v("grant"," Mbps"))
            rows[9] = ("MCS / BLER", v("dlmcs")+" / "+bler("dlbler"))
            rows[10] = ("PRB / 累计错块", v("prbs")+" / "+v("dlerr"))
            rows[11] = ("空闲填充累计", f"{int(d['idle']):,} 次" if str(d["idle"]).isdigit() else "—")
        for (key, value), (title, text) in zip(self.cells, rows):
            key.setText(title)
            value.setText(text)
