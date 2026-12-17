"""OAI ISAC desktop viewer."""
import argparse
import sys
import time
from pathlib import Path
import numpy as np
from PyQt5 import QtCore, QtWidgets as Q
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from concurrent.futures import ThreadPoolExecutor
from tracker import Tracker
from track_bubbles import Readouts
from harmonics import attenuate
from mimo import tx_fields
from dual import branch, fuse
from live_stream import Stream
from phone_panel import PhonePanel
from srs_mode import update_srs
from srs import SRS, SPAN, spectrum, load_sounding
from theme import BLUE, ORANGE, GOLD, HEAT, SHEET, cross_outline, label, metric_row, plot_defaults, track_cross
from capture import CPI_ROWS, save
from heatmap import denoise, FLOOR, TOP, DL_FLOOR, DL_TOP
from indoor import HOP, CPI_BLOCKS, SlidingCPI, doppler, replay_blocks
from processing import C, CaptureRings, analyze, echo, fixture, motion_candidates, snapshot
MAX_RANGE_M = 350
LIVE_RANGE_M = 50
MAX_SPEED_MPS = 40

def number(low, high, val):
    field = Q.QDoubleSpinBox()
    field.setRange(low, high)
    field.setValue(val)
    return field

class Viewer(Q.QMainWindow):

    def __init__(self, args):
        super().__init__()
        plot_defaults()
        self.setStyleSheet(SHEET)
        self.args = args
        self.frame = None
        self.sliding = None
        self.long_replay = None
        self.second = self.long_second = self.rx_mode = None
        self.port_ok = False
        self.delay2 = getattr(args, 'rx2_delay', None) or args.reference_delay
        self.fast_plot = None
        self.ul_reader = self.sounding = self.ul_replay = None
        self.ul_result = None
        self.simulated = False
        self.readouts = None
        self.baseline = getattr(args, 'ue_distance', 4.)
        self.angle = getattr(args, 'ue_angle', 15.)
        unavailable = {}
        if args.rings:
            if all((args.rings / name).is_file() for name in ("srs.iq", "ul.iq")):
                try:
                    self.ul_reader = SRS(args.rings)
                    self.ul_fc = self.ul_reader.fc
                except (OSError, ValueError) as exc:
                    unavailable["srs"] = str(exc)
            try:
                rings = CaptureRings(args.rings)
                self.sliding = SlidingCPI(rings, args.reference_delay if args.check_slots else None)
            except (OSError, ValueError) as exc:
                if not self.ul_reader:
                    raise
                unavailable["echo"] = str(exc)
            if self.sliding and (args.rings / "rx2.iq").exists():
                try:
                    self.second = SlidingCPI(CaptureRings(args.rings, "rx2"), self.delay2 if args.check_slots else None)
                except (OSError, ValueError) as exc:
                    print(f"RX2 不可用，保留 RX1 · {exc}", file=sys.stderr)
        if args.snapshot:
            with np.load(args.snapshot, allow_pickle=False) as z:
                if "srs_a" in z:
                    self.ul_replay = load_sounding(z)
                    self.ul_fc = float(z["fc"])
                    if not np.isfinite(self.ul_fc) or self.ul_fc <= 0:
                        raise ValueError("SRS 载频无效")
                    self.baseline = float(z.get("ue_distance", self.baseline))
                    self.angle = float(z.get("ue_angle", self.angle))
                self.simulated = bool(z.get("simulated", False))
                if "rx" in z and len(z["stamps"]) == CPI_ROWS:
                    self.long_replay = snapshot(args.snapshot)
                    if "rx2" in z:
                        self.long_second = snapshot(args.snapshot, rx_name="rx2")
                        self.delay2 = int(z["rx2_delay"])
                    if not args.reference_delay:
                        args.reference_delay = int(z.get("reference_delay", 0))
        self.has_echo = self.sliding is not None or self.long_replay is not None
        self.has_srs = self.ul_reader is not None or self.ul_replay is not None
        self.indoor = self.has_echo or self.has_srs
        available = {"echo": self.has_echo or not self.indoor, "srs": self.has_srs,
                     "fusion": self.has_echo and self.has_srs}
        initial = getattr(args, "mode", None) or ("fusion" if available["fusion"] else
                                                  "srs" if self.has_srs else "echo")
        if not available[initial]:
            raise ValueError(f"输入缺少 {initial} 模式所需数据")
        self.mode = None
        self.dual = self.second is not None or self.long_second is not None
        if self.has_srs or self.dual:
            self.worker = ThreadPoolExecutor(max_workers=2)
        self.begin = time.monotonic()
        self.stamp = None
        self.changed = self.begin
        self.cached = fixture(args.fixture) if args.fixture else None
        self.equalize_reference = args.fixture is not None
        self.setWindowTitle("OAI 通感一体化 · 双目标软件注入" if args.fixture else "OAI 通感一体化 · IQX7400")
        host = Q.QWidget()
        self.setCentralWidget(host)
        layout = Q.QVBoxLayout(host)
        host.setObjectName("workbench")
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        header = Q.QFrame()
        header.setObjectName("header")
        top = Q.QHBoxLayout(header)
        top.setContentsMargins(16, 0, 16, 0)
        header.setMinimumHeight(45)
        top.setSpacing(6)
        top.addWidget(label("通感测量", "heading"))
        top.addWidget(label("YunSDR IQX7400  /  OAI", "caption"))
        self.mode_group = Q.QButtonGroup(self)
        self.mode_buttons = {}
        if self.indoor:
            top.addSpacing(12)
            for key, title, tip in (
                ("echo", "仅回波", "仅处理下行 TX 参考和接收回波，可选择回波接收通道"),
                ("srs", "仅 SRS", "仅处理手机上行 SRS，双板同时接收，无需下行回波"),
                ("fusion", "回波 + SRS 融合", "回波主轨迹与同窗 SRS 交叉验证，上行缺失时显示仅下行状态"),
            ):
                button = Q.QPushButton(title)
                button.setCheckable(True)
                button.setEnabled(available[key])
                button.setToolTip(tip if available[key] else unavailable.get(key, "当前输入缺少该模式所需数据"))
                button.setObjectName("tab")
                self.mode_group.addButton(button)
                self.mode_buttons[key] = button
                button.clicked.connect(lambda checked, mode=key: self.set_mode(mode))
                top.addWidget(button)
        self.info = label("等待输入", "mode")
        self.info.setSizePolicy(Q.QSizePolicy.Ignored, Q.QSizePolicy.Preferred)
        self.info.setToolTip("时戳校验通过后更新。零点为直达峰样点，Δv 为速度格距。")
        self.info.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        top.addWidget(self.info, 1)
        layout.addWidget(header)
        self.readings = metric_row(layout)
        if args.rings:
            self.phone = PhonePanel(args.rings / "ue.json")
            layout.addWidget(self.phone)
        if self.dual:
            self.rx_mode = Q.QComboBox()
            self.rx_mode.addItems(["回波双收融合", "回波 RX1", "回波 RX2"])
            self.rx_mode.currentIndexChanged.connect(self.refresh_paused)
            self.rx_mode.setToolTip("默认 50 ms 刷新时，双收频谱显示两路等权功率平均。感知融合独立加权。")
            top.insertWidget(top.count()-1, self.rx_mode)
        if self.indoor:
            self.ul_info = label("等待上行探测", "diagnostics")
            strip = Q.QHBoxLayout()
            strip.setSpacing(0)
            self.ul_info.setSizePolicy(Q.QSizePolicy.Ignored, Q.QSizePolicy.Preferred)
            self.activity_tag = label("", "diagnostics")
            self.activity_tag.setToolTip("SRS 频带能量与持续性检测。融合模式还要求下行峰支持。此项不提供位置或人数。")
            self.activity_tag.setStyleSheet("font-weight:600;color:#904909;background:#fff1cf;padding:3px 9px")
            self.activity_tag.hide()
            strip.addWidget(self.activity_tag)
            strip.addWidget(self.ul_info, 1)
            self.track_labels = [label("", "diagnostics") for _ in range(2)]
            for tag, color in zip(self.track_labels, ("#a01048","#006d79")):
                tag.setStyleSheet("font-weight:600;color:"+color)
                strip.addWidget(tag)
            layout.addLayout(strip)
            self.target_count = Q.QComboBox()
            self.target_count.addItems(["单目标", "双目标"])
            self.target_count.setCurrentIndex(getattr(args, "targets", 2)-1)
            self.target_count.currentIndexChanged.connect(self.refresh_paused)
            self.target_count.setToolTip("同时跟踪的目标上限。缺少本窗观测时不显示预测位置。")
            if args.rings:
                top.insertWidget(top.count()-1, self.target_count)
        self.group = Q.QGroupBox("数字回环场景")
        inputs = Q.QGridLayout(self.group)
        for j, title in enumerate(["启用", "起始距离 (m)", "结束距离 (m)", "速度 (m/s)", "相对 RCS (dB)"]):
            inputs.addWidget(Q.QLabel(title), 0, j)
        self.controls = []
        scene = ([(2.4, 5.2, 1.8, -39), (9.8, 6.4, -2.2, -25)] if args.near_pair
                 else [(50, 350, 15, 0), (250, 50, -10, -10)])
        for i, (r, end, v, gain) in enumerate(scene):
            enabled = Q.QCheckBox(str(i + 1))
            enabled.setChecked(True)
            row = [enabled, number(1, 350, r), number(1, 350, end), number(-40, 40, v), number(-40, 20, gain)]
            self.controls.append(row)
            for j, field in enumerate(row):
                inputs.addWidget(field, i + 1, j)
        self.group.setVisible(not self.indoor)
        layout.addWidget(self.group)
        bar = Q.QFrame()
        bar.setObjectName("toolbar")
        toolbar = Q.QHBoxLayout(bar)
        toolbar.setContentsMargins(10, 6, 10, 6)
        pause = Q.QPushButton("暂停显示")
        pause.setCheckable(True)
        pause.toggled.connect(self.pause)
        pause.toggled.connect(lambda on: pause.setText("继续显示" if on else "暂停显示"))
        toolbar.addWidget(pause)
        toolbar.addWidget(Q.QLabel("刷新间隔 (ms)"))
        interval = Q.QSpinBox()
        interval.setRange(50, 10000)
        interval.setValue(50 if self.sliding or self.ul_reader else 300)
        toolbar.addWidget(interval)
        self.delay_label = Q.QLabel("零点微调 (样点)" if args.check_slots else "参考时延 (样点)")
        toolbar.addWidget(self.delay_label)
        self.offset = Q.QSpinBox()
        self.offset.setRange(-3000, 3000)
        self.offset.setValue(0 if args.check_slots else args.reference_delay)
        toolbar.addWidget(self.offset)
        self.raw_rd = Q.QCheckBox("始终显示速度谱")
        self.raw_rd.setChecked(True)
        self.raw_rd.setToolTip("调度旁瓣过高时仍显示未经消歧的多普勒谱")
        toolbar.addWidget(self.raw_rd)
        self.motion = Q.QCheckBox("静态抑制")
        self.motion.setChecked(bool(args.rings or self.indoor))
        self.motion.setToolTip("直达峰逐窗幅相补偿，零距离为参考盲区。取消勾选可查看原始谱。")
        toolbar.addWidget(self.motion)
        self.zoom = Q.QCheckBox("低速 ±5 m/s")
        self.zoom.setChecked(self.indoor)
        self.zoom.setVisible(self.indoor)
        toolbar.addWidget(self.zoom)
        self.clean = Q.QCheckBox("热图降噪")
        self.clean.setChecked(self.indoor)
        self.clean.setVisible(self.indoor)
        self.clean.setToolTip("抑制距离杂波和多普勒横纹。取消勾选可对照原谱。检测、轨迹与 IQ 保存不变。")
        self.clean.toggled.connect(self.refresh_paused)
        toolbar.addWidget(self.clean)
        self.candidates = Q.QCheckBox("显示候选峰")
        self.candidates.setChecked(bool(args.snapshot))
        self.candidates.setVisible(self.indoor)
        self.candidates.setToolTip("显示未经轨迹确认的候选峰和上下行配对。＋ A、× B 为已确认轨迹。")
        self.candidates.toggled.connect(self.refresh_paused)
        toolbar.addWidget(self.candidates)
        self.record_button = record = Q.QPushButton("保存当前 TX/RX IQ…")
        record.clicked.connect(self.record)
        record.setObjectName("save")
        toolbar.addStretch()
        toolbar.addWidget(record)
        fig = Figure(figsize=(12, 4.5), constrained_layout=True)
        self.canvas = FigureCanvasQTAgg(fig)
        layout.addWidget(self.canvas, 1)
        self.canvas.mpl_connect("draw_event", self.cache_background)
        layout.addWidget(bar)
        self.timer = QtCore.QTimer(self)
        self.timer.setTimerType(QtCore.Qt.PreciseTimer)
        # The background reader owns its window. Paused controls use the last published blocks.
        readers = [SlidingCPI(r.rings, r.reference) if r else None for r in (self.sliding, self.second)]
        self.stream = Stream(*readers) if self.sliding else None
        self.interval = interval
        self.psd = None
        self.timer.setInterval(interval.value())
        self.timer.timeout.connect(self.update_plot)
        interval.valueChanged.connect(self.sync_timer)
        self.set_mode(initial)
        self.timer.start()

    @property
    def joint(self):
        return self.mode == "fusion"

    @property
    def srs_only(self):
        return self.mode == "srs"

    def setup_tracks(self, axis):
        self.readouts = Readouts(axis)
        self.primary = track_cross(axis)
        self.secondary, = axis.plot([], [], "x", color="#4ff5ff", ms=14, mew=2.7,
                                    animated=True, path_effects=cross_outline())

    def clear_tracks(self):
        self.tracker = Tracker(self.baseline, self.angle)
        if self.readouts:
            self.readouts.clear()
        if self.indoor:
            self.activity_tag.hide()
            for tag in self.track_labels:
                tag.clear()
                tag.hide()
        if getattr(self, 'primary', None) is not None:
            for marker in (self.primary, self.secondary):
                marker.set_data([], [])

    def show_activity(self, moving):
        self.activity_tag.setText("运动迹象 · 暂未定位")
        self.activity_tag.setVisible(moving)

    def display_tracks(self, estimates, convert=None):
        if self.readouts:
            self.readouts.update(estimates if convert is None else {})
        if estimates:
            self.activity_tag.hide()
        for i,marker in enumerate((self.primary, self.secondary)):
            est = estimates.get(i)
            tag = self.track_labels[i]
            if not est:
                marker.set_data([], [])
                tag.hide()
                continue
            d,v = est.distance, est.speed
            x,y = convert(d,v) if convert else (d,v)
            marker.set_data([x],[y])
            src = "中线" if convert else "联合" if est.joint else "回波"
            tag.setText(f"{('＋ A','× B')[i]}  {src}   {d:.2f} m    {v:+.2f} m/s")
            tag.show()

    def sync_timer(self):
        if self.stream:
            self.stream.reset()
            self.psd = None
        self.async_live = bool(self.stream and not self.srs_only and self.interval.value() == 50)
        self.timer.setInterval(5 if self.async_live else self.interval.value())

    def set_mode(self, mode):
        if mode == self.mode:
            return
        if self.indoor:
            if not self.mode_buttons[mode].isEnabled():
                return
            self.mode_buttons[mode].setChecked(True)
        paused = self.mode is not None and not self.timer.isActive()
        self.mode = mode
        self.sync_timer()
        self.clear_tracks()
        self.waiting = self.port_ok = False
        self.frame = self.sounding = self.ul_result = self.stamp = None
        for reader in (self.sliding, self.second):
            if reader:
                reader.blocks.clear()
        self.info.setStyleSheet("")
        self.info.setText("已暂停 · 请继续显示" if paused else "等待输入")
        if self.indoor:
            self.ul_info.setText("等待下行回波" if mode == "echo" else "等待上行探测")
        if self.rx_mode:
            self.rx_mode.setVisible(not self.srs_only)
        for field in (self.offset, self.delay_label, self.motion, self.raw_rd):
            field.setVisible(not self.srs_only)
        self.zoom.setVisible(self.indoor and not self.srs_only)
        self.record_button.setText("保存 SRS 信道…" if self.srs_only else "保存当前 TX/RX IQ…")
        titles = (("上行载频", "SRS 周期", "有效 SRS", "起始样点时间戳") if self.srs_only else
                  ("下行载频", "IQ 采样率", "有效 TX 窗", "起始样点时间戳"))
        for value, title in zip(self.readings, titles):
            value.parentWidget().findChild(Q.QLabel, "caption").setText(title)
            value.setText("—")
        self.fast_plot = self.background = None
        self.artists = ()
        self.primary = self.ul_axis = None
        if hasattr(self, "ul_bar"):
            del self.ul_bar
        fig = self.canvas.figure
        fig.clear()
        if self.joint:
            grid = fig.add_gridspec(2, 2, height_ratios=(1.9, 1))
            self.axes = (fig.add_subplot(grid[0, 0]), fig.add_subplot(grid[1, 0]), fig.add_subplot(grid[1, 1]))
            self.ul_axis = fig.add_subplot(grid[0, 1])
        else:
            grid = fig.add_gridspec(2, 2, width_ratios=(1.26, 1))
            self.axes = (fig.add_subplot(grid[:, 0]), fig.add_subplot(grid[0, 1]), fig.add_subplot(grid[1, 1]))
        self.colorbar = None
        if paused:
            self.canvas.draw_idle()
        else:
            self.update_plot()

    def closeEvent(self, event):
        self.timer.stop()
        if self.stream:
            self.stream.close()
        if self.has_srs or self.dual:
            self.worker.shutdown(wait=False)
        super().closeEvent(event)

    def refresh_paused(self):
        if self.timer.isActive() or not self.indoor or (self.sounding is None if self.srs_only else self.frame is None):
            return
        # Re-render the current CPI, never advance the live ring while paused.
        self._frozen = True
        try:
            self.update_plot()
        finally:
            self._frozen = False

    def pause(self, on):
        if on:
            self.timer.stop()
            self.sync_timer()
            self.paused_at = time.monotonic()
        else:
            self.begin += time.monotonic() - self.paused_at
            self.timer.start()

    @staticmethod
    def snapshot_blocks(reader):
        tx, rx, times, fs, fc = zip(*(b.frame for b in reader.blocks))
        return np.concatenate(tx), np.concatenate(rx), np.concatenate(times), fs[0], fc[0]


    def record(self):
        if self.srs_only:
            if self.sounding is None:
                return
            path, _ = Q.QFileDialog.getSaveFileName(self, "保存双板 SRS 信道", "", "NPZ (*.npz)")
            if path:
                try:
                    save(Path(path), fc=self.ul_fc, ue_distance=self.baseline, ue_angle=self.angle,
                         simulated=self.simulated, **{"srs_"+k: v for k,v in vars(self.sounding).items()})
                except OSError as exc:
                    Q.QMessageBox.warning(self, "保存失败", str(exc))
            return
        if self.frame is None:
            return
        frame = self.snapshot_blocks(self.sliding) if self.sliding else self.long_replay or self.frame
        delay = self.current_delay
        extra = {}
        if self.joint and self.sounding is not None:
            extra = {'srs_'+k: v for k, v in vars(self.sounding).items()}
            extra.update(ue_distance=self.baseline, ue_angle=self.angle, simulated=self.simulated)
        if self.dual and self.port_ok:
            other = self.snapshot_blocks(self.second) if self.second else self.long_second
            if not np.array_equal(frame[2], other[2]):
                Q.QMessageBox.warning(self, "保存失败", "双路时间戳不一致")
                return
            extra.update(rx2=other[1], rx2_delay=self.current_delay2)
        path, _ = Q.QFileDialog.getSaveFileName(self, "保存同步 IQ", "", "NPZ (*.npz)")
        if path:
            tx, rx, stamps, fs, fc = frame
            try:
                save(Path(path), **tx_fields(tx), rx=rx, stamps=stamps, fs=fs, fc=fc, source=self.source, reference_delay=delay,
                     equalize_reference=self.equalize_reference, **extra)
            except OSError as exc:
                Q.QMessageBox.warning(self, "保存失败", str(exc))

    def fetch_ul(self, stamp):
        u = self.ul_reader.read(stamp) if self.ul_reader is not None else self.ul_replay
        if stamp != u.start:
            raise ValueError("SRS 与下行采集窗不一致")
        return u, spectrum(u)

    def update_indoor(self, delay):
        motion = self.motion.isChecked()
        frozen = getattr(self, '_frozen', False)
        fast = self.async_live and not frozen
        if fast:
            mode = self.rx_mode.currentIndex() if self.dual else 1
            off = delay if self.args.check_slots else delay+self.delay2-self.args.reference_delay
            key = delay,off,motion,self.clean.isChecked(),mode,self.joint
            psd, ready = self.stream.poll(key, self.fetch_ul)
            if self.stream.key != getattr(self, 'psd_key', None):
                self.psd_key, self.psd = key,None
            if psd is not None:
                self.psd = psd
                if ready is None and self.fast_plot and not self.waiting:
                    self.paint_spectrum()
            if ready is None:
                return False
            blocks,other,primary_job,job,future = ready
            first = primary_job.result()
            for reader,window,d in ((self.sliding,blocks,delay),(self.second,other,off)):
                if reader:
                    reader.blocks.clear()
                    reader.blocks.extend(window or ())
                    reader.offset = d
            self.source = "双板实采"
        elif self.sliding and frozen:
            blocks = self.sliding.blocks
            delay = self.sliding.offset
        elif self.sliding:
            last = self.sliding.rings.latest()
            if self.second:
                latest2 = self.second.rings.latest()
                if 0 <= last - latest2 <= 1:
                    last = latest2
            if self.joint and not frozen:
                future = self.worker.submit(self.fetch_ul, (last - CPI_BLOCKS + 1) * HOP)
            if self.second:
                second_update = self.worker.submit(self.second.update, delay if self.args.check_slots else
                                                   delay+self.delay2-self.args.reference_delay, last)
            try:
                blocks = self.sliding.update(delay, last)
            except Exception:
                if self.second:
                    second_update.exception()
                raise
            self.source = "双板实采"
        else:
            if self.frame is None or self.current_delay != delay:
                self.replay = replay_blocks(self.long_replay, delay)
            blocks = self.replay
            self.source = "实采 + 软件注入" if self.simulated else "同步 IQ 回放"
        stamp = int(blocks[0].frame[2][0])
        if self.joint and not self.sliding:
            future = self.worker.submit(self.fetch_ul, stamp)
        clean = self.clean.isChecked()
        mode = self.rx_mode.currentIndex() if self.dual else 1
        self.port_ok = False
        note = ""
        if self.dual and not fast:
            def process_second():
                if self.second:
                    off = delay if self.args.check_slots else delay+self.delay2-self.args.reference_delay
                    other = self.second.blocks if frozen else second_update.result()
                else:
                    off = delay+self.delay2-self.args.reference_delay
                    if getattr(self, "off2", None) != off:
                        self.replay2 = replay_blocks(self.long_second, off)
                        self.off2 = off
                    other = self.replay2
                if len(other) != CPI_BLOCKS or int(other[0].frame[2][0]) != stamp:
                    raise ValueError("RX2 时间戳不一致")
                return branch(other, motion, clean), off+other[-1].check.get("lag", 0)
            job = self.worker.submit(process_second)
        try:
            if not fast:
                first = branch(blocks, motion, clean)
        except Exception:
            if self.dual:
                job.exception()
            raise
        data, diag = first
        branches = None
        if self.dual:
            try:
                second, self.current_delay2 = job.result()
                if first[1]['stamp'] != second[1]['stamp']:
                    raise ValueError("双路时间戳不一致")
                self.port_ok = True
                if mode == 0:
                    data, diag, note = fuse(first, second)
                    note = "双收" + note
                    if "优选" not in note:
                        branches = (first[0][-1], second[0][-1])
                elif mode == 2:
                    data, diag = second
                    note = "RX2"
                else:
                    note = "RX1"
                note += f"  零点 {delay+blocks[-1].check.get('lag',0)}/{self.current_delay2}"
            except (ValueError, OSError) as exc:
                if mode == 2:
                    raise
                note = "仅 RX1 · "+str(exc)
            self.source = ("回放 · " if self.long_second else "")+note
        plot, history, alias, peaks = data
        aligned = diag["aligned"]
        self.frame = blocks[-1].frame
        check = self.second.blocks[-1].check if mode == 2 and self.second else blocks[-1].check
        self.current_delay = delay + blocks[-1].check.get("lag", 0)
        stamp = int(blocks[0].frame[2][0])
        if self.stamp != stamp:
            self.stamp, self.changed = stamp, time.monotonic()
        stale = self.sliding and not frozen and time.monotonic() - self.changed > 1
        r, v, rd, profile, f, sx, sy = plot
        info = f"{self.source}   /   400 ms   /   Δv {v[1]-v[0]:.3f} m/s"
        if stale:
            info += " · 采集停滞"
            peaks = []
        elif check:
            info += f"   /   同槽 {check['median']:.3f} / 邻槽 {check['adjacent']:.3f}"
        if alias >= -3:
            info += " · 速度有歧义"
        if motion:
            info += "   /   幅相补偿" if aligned else " · 静态拟合"
        self.info.setText(("双发参考   /   " if self.frame[0].ndim == 3 else "") + info)
        active = sum(len(b.active) for b in blocks) - diag["rejected"]
        values = (f"{self.frame[4]/1e9:.5f} GHz", f"{self.frame[3]/1e6:g} MS/s", f"{active} / {CPI_ROWS}", str(stamp))
        for widget, value in zip(self.readings, values):
            widget.setText(value)
        limit = 5 if self.zoom.isChecked() else MAX_SPEED_MPS
        show_history = alias >= -3 and not self.raw_rd.isChecked()
        if show_history:
            image, bottom, top = history, -.125, 399.875
            peaks = []
        else:
            visible = abs(v) <= limit + (v[1]-v[0])/2
            image = rd[visible]
            bottom, top = v[visible][0] - (v[1]-v[0])/2, v[visible][-1] + (v[1]-v[0])/2
            if motion:
                image = np.ma.masked_where(np.broadcast_to((v[visible] == 0)[:, None], image.shape), image)
        ul = None
        text = ""
        pairs = {}
        if self.joint:
            if not frozen:
                self.sounding = None
            try:
                if stale:
                    raise ValueError("采集停滞")
                if frozen and self.sliding:
                    ul = self.ul_result
                    if ul is None or self.sounding is None or self.sounding.start != stamp:
                        ul = None
                        raise ValueError("当前帧无同步 SRS")
                else:
                    self.sounding, ul = future.result()
            except (OSError, ValueError) as exc:
                text = f"上行暂停 · {exc}   |   仅下行"
            self.ul_result = ul
        estimates = {}
        if stale or not motion or alias >= -3:
            self.clear_tracks()
            peaks = []
        else:
            fc = self.frame[4]
            band = abs(v) < 5.25
            maps = None
            if branches and aligned and self.frame[0].ndim == 3:
                maps = tuple(item['raw_rd'][band,:16] for item in (diag, first[1], second[1]))
            ident = self.tracker.source.key(stamp, self.sounding.rnti if ul else None)
            group = ident, fc, self.offset.value(), self.rx_mode.currentIndex() if self.dual else 0, self.port_ok
            estimates, pairs = self.tracker.echo(stamp, fc, peaks, branches, ul, (r[:16], v[band]),
                                                  maps, self.target_count.currentIndex()+1, group)
            peaks = self.tracker.candidates
            self.show_activity(self.tracker.activity.active)
        if ul:
            qa, qb = ul.coherence
            text = (f"SRS  {ul.period/2:g} ms   ·   配对 {ul.valid}/{SPAN//ul.period}   ·   校正相干度 A {qa:.3f}  B {qb:.3f}"
                    f"   |   UE {self.baseline:g} m / {self.angle:+g}°   ·   中线假设   |   下行峰 {len(peaks)}   上行峰 {len(ul.peaks)}   联合 {len(pairs)}")
            if ul.peaks and not pairs:
                path, freq, _ = max(ul.peaks, key=lambda p: p[2])
                text += f"   |   SRS 超额路程 {path:.1f} m  {freq:+.1f} Hz"
        if estimates:
            text = text.split("   |   SRS 超额")[0]
        elif self.sliding and motion and not self.tracker.activity.active:
            text += "   |   轨迹未确认" if peaks else "   |   无确认目标"
        if self.joint:
            self.ul_info.setText(text)
        else:
            status = "采集停滞" if stale else "下行回波独立感知"
            self.ul_info.setText(f"{status}   ·   下行峰 {len(peaks)}" + text)
        if clean and motion and not show_history:
            # A masked row would bleed into the two adjacent low-speed bins
            # during bilinear display interpolation. Render zero Doppler at the floor.
            low, high = (DL_FLOOR, DL_TOP) if aligned else (FLOOR, TOP)
            image = denoise(image, compensated=aligned).filled(low).clip(low, high)
            image = attenuate(image,v[visible],diag.get("harmonics"),low)
        style = (limit, motion, show_history, bool(self.current_delay), clean, aligned)
        period = self.fast_plot[6] if self.fast_plot and self.fast_plot[:6] == style else 0
        key = (*style, ul.period if ul else period)
        if self.fast_plot != key:
            self.setup_indoor(key, r, image, bottom, top, f)
        heat, markers, curve, txline, rxline = self.artists[:5]
        show_candidates = self.candidates.isChecked()
        markers.set_visible(show_candidates)
        if not show_candidates:
            pairs = {i:j for i,j in pairs.items() if i in {est.index for est in estimates.values()}}
        if ul:
            umap, umarks, dl_joint, ul_joint = self.artists[5:]
            for artist in self.artists[5:]:
                artist.set_visible(True)
            umarks.set_visible(show_candidates)
            umap.set_data(denoise(ul.level, uplink=True).clip(FLOOR, TOP) if clean else ul.level)
            umarks.set_data([p[0] for p in ul.peaks], [p[1] for p in ul.peaks])
            dl_joint.set_data([peaks[i][0] for i in pairs], [peaks[i][1] for i in pairs])
            ul_joint.set_data([ul.peaks[j][0] for j in pairs.values()], [ul.peaks[j][1] for j in pairs.values()])
        elif self.joint:
            for artist in self.artists[5:]:
                artist.set_visible(False)
        self.display_tracks(estimates)
        heat.set_data(image)
        markers.set_data([p[0] for p in peaks], [p[1] for p in peaks])
        curve.set_ydata(profile)
        if fast and self.psd is not None:
            _,sx,sy = self.psd
        txline.set_ydata(sx)
        rxline.set_ydata(sy)
        self.paint_indoor()

    def paint_spectrum(self):
        _,x,y = self.psd
        tx,rx = self.artists[3:5]
        box = tx.axes.bbox
        self.canvas.restore_region(self.background,bbox=box)
        for artist,values in ((tx,x),(rx,y)):
            artist.set_ydata(values)
            artist.axes.draw_artist(artist)
        self.canvas.blit(box)

    def setup_indoor(self, key, r, image, bottom, top, f):
        limit, motion, history, relative, clean, aligned, period = key
        low, high = (DL_FLOOR, DL_TOP) if aligned else (FLOOR, TOP)
        clean_dl = clean and motion and not history
        a, b, c = self.axes
        for axis in self.axes:
            axis.clear()
        heat = a.imshow(image, cmap=HEAT, origin="lower", aspect="auto", interpolation="bilinear" if clean_dl else "nearest",
                        vmin=low if clean_dl else (-90 if motion else -45), vmax=high if clean_dl else 0, animated=True,
                        extent=[-r[1]/2, r[-1]+r[1]/2, bottom, top])
        if self.colorbar is None:
            self.colorbar = self.canvas.figure.colorbar(heat, ax=a, orientation="horizontal", pad=.09, aspect=55, shrink=.75)
            self.colorbar.set_label("相对峰值功率 (dB)")
        self.colorbar.ax.set_visible(True)
        self.colorbar.update_normal(heat)
        self.colorbar.set_ticks(np.arange(low, high+1, 10) if clean_dl else np.arange(heat.norm.vmin, 1, 15))
        self.colorbar.set_label("降噪后相对功率 (dB)" if clean_dl else "相对峰值功率 (dB)")
        markers, = a.plot([], [], "o", mec=GOLD, mfc="none", animated=True)
        curve, = b.plot(r, np.zeros_like(r), color=BLUE, lw=1.2, animated=True)
        txline, = c.plot(f, np.zeros_like(f), color=BLUE, lw=1.1, label="双发合成参考" if self.frame[0].ndim == 3 else "TX 发射", animated=True)
        rxline, = c.plot(f, np.zeros_like(f), color=ORANGE, lw=1.1, label="RX 感知", animated=True)
        distance = "相对参考路径距离 (m)" if relative else "未校准等效距离 (m)"
        title = "距离–时间热图" if history else "距离–速度热图"
        a.set(title=title + ("    ＋ A    × B" if aligned else (" · 静态抑制" if motion else "")), xlabel=distance, xlim=(0, LIVE_RANGE_M),
              ylabel="观测窗内时间 (ms)" if history else "径向速度 (m/s，远离为正)",
              ylim=(bottom, top) if history else (-limit, limit))
        b.set(title="静态扣除后的距离剖面" if motion else "距离功率剖面", xlabel=distance, xlim=(0, LIVE_RANGE_M),
              ylabel="相对功率 (dB)", ylim=(-90 if aligned else -75, 2))
        c.set(title="收发频谱（最近 50 ms）", xlabel=f"相对 {self.frame[4]/1e6:.2f} MHz 的频偏 (MHz)",
              ylabel="数字 PSD (dBFS/Hz)", xlim=(f[0], -f[0]), ylim=(-180, -80))
        b.grid(True)
        c.grid(True)
        c.legend(loc="lower center", ncol=2)
        self.artists = (heat, markers, curve, txline, rxline)
        if self.joint:
            u = self.ul_axis
            u.clear()
            u.set(title="上行 SRS    ○ 候选    ◇ 联合", xlabel="相对参考路径的超额路程 (m)",
                  ylabel="路径增长频率 (Hz)", xlim=(0, LIVE_RANGE_M))
            if period:
                ul = self.ul_result
                dr, df = ul.excess[1], ul.doppler[1]-ul.doppler[0]
                limits = [-dr/2, ul.excess[-1]+dr/2, ul.doppler[0]-df/2, ul.doppler[-1]+df/2]
                umap = u.imshow(ul.level, cmap=HEAT, aspect='auto', origin='lower',
                                interpolation='bilinear' if clean else 'nearest', vmin=FLOOR if clean else -72,
                                vmax=TOP if clean else -22, extent=limits, animated=True)
                if not hasattr(self, "ul_bar"):
                    self.ul_bar = self.canvas.figure.colorbar(umap, ax=u, orientation="horizontal", pad=.09, aspect=55, shrink=.75)
                    self.ul_bar.set_label("相对参考路径功率 (dB)")
                    self.ul_bar.set_ticks([-72,-62,-52,-42,-32,-22])
                self.ul_bar.ax.set_visible(True)
                self.ul_bar.update_normal(umap)
                self.ul_bar.set_ticks(np.arange(FLOOR, TOP+1, 10) if clean else [-72,-62,-52,-42,-32,-22])
                self.ul_bar.set_label("降噪后相对功率 (dB)" if clean else "相对参考路径功率 (dB)")
                umarks, = u.plot([], [], "o", mec=GOLD, mfc="none", animated=True)
                dl_joint, = a.plot([], [], "D", mec="#60ff96", mfc="none", ms=12, mew=2, animated=True)
                ul_joint, = u.plot([], [], "D", mec="#60ff96", mfc="none", ms=12, mew=2, animated=True)
                self.artists += (umap, umarks, dl_joint, ul_joint)
            elif hasattr(self, "ul_bar"):
                self.ul_bar.ax.set_visible(False)
        self.setup_tracks(a)
        self.fast_plot = key
        self.canvas.draw()

    def cache_background(self, event):
        if self.fast_plot:
            self.background = self.canvas.copy_from_bbox(self.canvas.figure.bbox)
            for artist in (*self.artists, self.primary, self.secondary):
                artist.axes.draw_artist(artist)
            self.readouts.draw()

    def paint_indoor(self):
        self.canvas.restore_region(self.background)
        for artist in (*self.artists, self.primary, self.secondary):
            artist.axes.draw_artist(artist)
        self.readouts.draw()
        self.canvas.blit(self.canvas.figure.bbox)

    def update_plot(self):
        alignment = ""
        delay = self.offset.value()
        try:
            if self.indoor:
                if self.srs_only:
                    update_srs(self)
                else:
                    if self.update_indoor(delay) is False:
                        return
                self.last_good_time = time.monotonic()
                if getattr(self, "waiting", False):
                    self.info.setStyleSheet("")
                self.waiting = False
                return
            if self.args.snapshot:
                frame, self.equalize_reference = snapshot(self.args.snapshot, with_filter=True)
                self.source = "同步 IQ 回放" if frame[1] is not None else "OAI RFsim TX + 数字回环"
            else:
                frame = self.cached
                self.source = "OAI PDSCH 窗口重放 + 数字回环"
            tx, rx, stamps, fs, fc = frame
            self.group.setVisible(rx is None)
            truth = []
            simulated = rx is None
            if simulated:
                elapsed = time.monotonic() - self.begin
                if self.args.fixture:
                    stamps = stamps + round(elapsed * fs)
                for enabled, start, end, vel, rcs in self.controls:
                    if enabled.isChecked():
                        a, b, v = start.value(), end.value(), vel.value()
                        if v * (b-a) < 0 or (a == b and v != 0):
                            raise ValueError("速度方向须与起止距离一致；静止目标请设速度为 0")
                        r = a if not v else a + np.sign(v) * (abs(v) * elapsed % abs(b - a))
                        truth.append((r, v, rcs.value()))
                rx = echo(tx, stamps, fs, fc, truth)
            plot, history, alias_db = analyze(tx, rx, stamps, fs, fc, delay,
                                               diagnostics=True, max_range_m=MAX_RANGE_M,
                                               equalize_reference=self.equalize_reference, suppress_static=self.motion.isChecked())
        except (OSError, ValueError, EOFError) as exc:
            if self.async_live:
                self.stream.reset()
                self.stream.key = getattr(self, "psd_key", None)
                self.stream.next_check = time.monotonic()+.12
                self.psd = None
            if self.args.rings and self.fast_plot and hasattr(self, "last_good_time"):
                self.waiting = True
                self.clear_tracks()
                self.frame = self.sounding = self.ul_result = None
                age = time.monotonic()-self.last_good_time
                self.info.setStyleSheet("color:#8c3609; background:#ffedda; padding:4px")
                self.info.setText(f"感知暂停 · 上次有效帧 {age:.1f} 秒前 · {exc}")
                if self.srs_only:
                    self.ul_info.setText("图表保留上一帧，非实时测量。等待有效 SRS，校验通过后自动恢复。")
                else:
                    self.ul_info.setText("图表保留上一帧，非实时测量。等待手机接入及有效下行时隙，校验通过后自动恢复。")
                for artist in (*self.artists[1:2], *self.artists[6:], self.primary):
                    artist.set_visible(False)
                self.paint_indoor()
                self.primary.set_visible(True)
                return
            self.fast_plot = None
            self.clear_tracks()
            if self.mode == "echo" and self.indoor:
                self.ul_info.setText("等待有效下行回波")
            if self.srs_only:
                self.ul_info.setText("等待手机接入及双板同步 SRS")
            if self.joint:
                self.ul_axis.clear()
                self.ul_info.setText("等待同步采集")
                if hasattr(self, "ul_bar"):
                    self.ul_bar.ax.set_visible(False)
            self.info.setText("等待有效输入 · " + str(exc))
            self.frame = None
            for widget in self.readings:
                widget.setText("—")
            for axis in self.axes:
                axis.clear()
            if self.colorbar is not None:
                self.colorbar.ax.set_visible(False)
            self.canvas.draw_idle()
            return
        self.current_delay = delay
        self.frame = tx, rx, stamps, fs, fc
        if self.stamp != int(stamps[0]):
            self.stamp, self.changed = int(stamps[0]), time.monotonic()
        age = time.monotonic() - self.changed
        stale = f" · 数据已停止更新 {age:.0f} s" if self.args.rings and age > 1 else ""
        active = np.count_nonzero(np.any(tx, axis=1))
        ambiguous = alias_db >= -3
        use_history = ambiguous and not self.raw_rd.isChecked()
        warning = f" · 速度有歧义（调度旁瓣 {alias_db:.1f} dB）" if ambiguous else ""
        detail = ""
        if self.args.fixture:
            detail = "  ·  注入距离 " + " / ".join(f"{d:.2f} m" for d, _, _ in truth) if truth else "  ·  无注入目标"
        self.info.setText(self.source + detail + (stale or alignment) + warning)
        values = (f"{fc/1e9:.5f} GHz", f"{fs/1e6:g} MS/s", f"{active} / {len(stamps)}", str(self.stamp))
        for widget, value in zip(self.readings, values):
            widget.setText(value)
        r, v, rd, profile, f, sx, sy = plot
        a, b, c = self.axes
        for axis in self.axes:
            axis.clear()
        dr, dv = r[1] - r[0], v[1] - v[0]
        distance_label = "相对参考路径距离 (m)" if delay else (
            "距离 (m)" if simulated else "未校准等效距离 (m)")
        if use_history:
            dt = (stamps[1]-stamps[0]) * 1e3/fs
            image = history
            bottom, top = -dt/2, (len(stamps)-0.5)*dt
            title, ylabel = "距离–时间热图（仅有效发射窗）", "观测窗内时间 (ms)"
        else:
            image = rd
            bottom, top = v[0]-dv/2, v[-1]+dv/2
            title, ylabel = "距离–速度热图", "径向速度 (m/s，远离为正)"
        if self.motion.isChecked():
            title += " · 静态抑制"
            if not use_history:
                image = np.ma.array(rd, mask=np.broadcast_to((v == 0)[:, None], rd.shape))
                if ambiguous:
                    title += "（暂缓判动）"
                if not stale and not ambiguous:
                    peaks = motion_candidates(r, v, rd, alias_db, 10 if self.args.rings else MAX_RANGE_M)
                    if peaks:
                        xx, yy = zip(*peaks)
                        a.scatter(xx, yy, marker="o", s=45, facecolors="none", edgecolors=GOLD, label="运动候选")
                        a.legend(loc="upper right")
        floor = -75 if self.args.check_slots and self.motion.isChecked() else -45
        heat = a.imshow(image, cmap=HEAT, origin="lower", aspect="auto", interpolation="nearest", vmin=floor, vmax=0,
                        extent=[r[0]-dr/2, r[-1]+dr/2, bottom, top])
        if self.colorbar is None:
            self.colorbar = self.canvas.figure.colorbar(heat, ax=a, orientation="horizontal", pad=.09, aspect=55,
                                                        ticks=[-45, -30, -15, 0], shrink=.75)
            self.colorbar.set_label("相对峰值功率 (dB)")
        self.colorbar.update_normal(heat)
        self.colorbar.set_ticks(np.arange(floor, 1, 15))
        self.colorbar.ax.set_visible(True)
        if truth and not use_history:
            a.plot([t[0] - self.offset.value()*C/(2*fs) for t in truth], [t[1] for t in truth],
                   '+', color=GOLD, ms=14, mew=2.6, path_effects=cross_outline(), label='场景设定')
            a.legend(loc="upper right")
        a.set(title=title, xlabel=distance_label, ylabel=ylabel)
        if not use_history:
            a.set_ylim(-MAX_SPEED_MPS, MAX_SPEED_MPS)
        display_range = LIVE_RANGE_M if self.args.rings else MAX_RANGE_M
        a.set_xlim(0, display_range)
        b.set_xlim(0, display_range)
        b.grid(True)
        b.fill_between(r, -75, profile, color=BLUE, alpha=.10)
        b.plot(r, profile, color=BLUE, linewidth=1.2)
        b.set(title="静态扣除后的距离剖面" if self.motion.isChecked() else "距离功率剖面（非相干积累）", xlabel=distance_label, ylabel="相对功率 (dB)", ylim=(-75, 2))
        c.grid(True)
        c.plot(f, sx, label="TX 发射", color=BLUE, linewidth=1.1)
        c.plot(f, sy, label="RX 感知", color=ORANGE, linewidth=1.1, alpha=.9)
        c.set(title="收发频谱（有效 TX 窗）", xlabel=f"相对 {fc/1e6:.2f} MHz 的频偏 (MHz)",
              ylabel="数字 PSD (dBFS/Hz)", xlim=(-fs/2e6, fs/2e6))
        c.legend(loc="lower center", ncol=2)
        self.canvas.draw_idle()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fixture", type=Path)
    group.add_argument("--rings", type=Path)
    group.add_argument("--snapshot", type=Path)
    parser.add_argument("--targets", type=int, choices=(1,2), default=2)
    parser.add_argument("--mode", choices=("echo", "srs", "fusion"), help="initial sensing source")
    parser.add_argument("--rx2-delay", type=int, help="second reference tap (defaults to RX1)")
    parser.add_argument("--reference-delay", type=int, default=0, metavar="SAMPLES",
                        help="fixed reference-path delay in samples for this acquisition")
    parser.add_argument("--check-slots", action="store_true",
                        help="validate w47 n78 7D+mixed+2U timestamps and direct path against --reference-delay")
    parser.add_argument("--near-pair", action="store_true",
                        help="start the fixture replay with two moving reflectors inside 10 m")
    parser.add_argument("--ue-distance", type=float, default=4., help="fixed UE distance (m)")
    parser.add_argument("--ue-angle", type=float, default=15., help="UE bearing in degrees, right positive")
    parser.add_argument("--validate", action="store_true")
    args = parser.parse_args()
    if not (0 < args.ue_distance < 1000 and -180 <= args.ue_angle <= 180):
        parser.error("invalid UE position")
    if args.check_slots and (not args.rings or args.reference_delay <= 0):
        parser.error("--check-slots requires --rings and a measured positive --reference-delay")
    if args.near_pair and args.fixture is None:
        parser.error("--near-pair requires --fixture")
    if args.validate:
        raise SystemExit(0)
    app = Q.QApplication(sys.argv[:1])
    try:
        window = Viewer(args)
    except ValueError as exc:
        parser.error(str(exc))
    window.resize(1580, 960) if args.rings else window.resize(1380, 850)
    window.show()
    sys.exit(app.exec_())
