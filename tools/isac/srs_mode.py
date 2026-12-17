"""Independent UL sensing. Native axes remain valid without a centerline assumption."""
import time
import numpy as np
from heatmap import denoise, FLOOR, TOP
from srs import SPAN, project
from activity import band_score
from theme import BLUE, ORANGE, GOLD, HEAT


def setup(view, ul, key):
    clean = key[1]
    a, b, c = view.axes
    for axis in view.axes:
        axis.clear()
    r, f = ul.excess, ul.doppler
    dr, df = r[1]-r[0], f[1]-f[0]
    low, high = (FLOOR, TOP) if clean else (-72, -22)
    heat = a.imshow(ul.level, cmap=HEAT, origin="lower", aspect="auto",
                    interpolation="bilinear" if clean else "nearest",
                    vmin=low, vmax=high, animated=True,
                    extent=[-dr/2, r[-1]+dr/2, f[0]-df/2, f[-1]+df/2])
    a.set(title="上行 SRS · 超额路程–多普勒热图    ＋ A    × B", xlabel="相对直达路径的超额路程 (m)",
          ylabel="多普勒 (Hz，路程增大为正)", xlim=(0, 50))
    if view.colorbar is None:
        view.colorbar = view.canvas.figure.colorbar(heat, ax=a, orientation="horizontal",
                                                   pad=.09, aspect=55, shrink=.75)
    view.colorbar.update_normal(heat)
    view.colorbar.set_ticks(np.arange(low, high+1, 10))
    view.colorbar.set_label("降噪后相对功率 (dB)" if clean else "相对参考路径功率 (dB)")
    marks, = a.plot([], [], "o", mec=GOLD, mfc="none", animated=True)
    view.setup_tracks(a)
    lines = []
    for axis, x, title, xlabel, color in (
            (b, r, "超额路程剖面 · 各多普勒取峰值", "超额路程 (m)", BLUE),
            (c, f, "多普勒剖面 · 各路程取峰值", "多普勒 (Hz)", ORANGE)):
        axis.grid(True)
        axis.set(title=title, xlabel=xlabel, ylabel="相对功率 (dB)", ylim=(-95, 0),
                 xlim=(0, 50) if axis is b else (f[0], f[-1]))
        lines.append(axis.plot(x, np.zeros_like(x), color=color, animated=True)[0])
    view.artists = heat, marks, *lines
    view.fast_plot = key
    view.canvas.draw()


def update_srs(view):
    frozen = getattr(view, "_frozen", False)
    if frozen:
        u, ul = view.sounding, view.ul_result
    else:
        start = view.ul_reader.latest_start() if view.ul_reader else view.ul_replay.start
        u, ul = view.fetch_ul(start)
        if view.stamp != u.start:
            view.stamp, view.changed = u.start, time.monotonic()
        elif view.ul_reader and time.monotonic() - view.changed > 1:
            raise ValueError("上行时戳停滞")
        view.sounding, view.ul_result = u, ul
    fc, baseline, angle = view.ul_fc, view.baseline, view.angle
    source = "双板实时" if view.ul_reader else ("软件注入回放" if view.simulated else "信道回放")
    view.info.setText(f"SRS {source} · 400 ms · 多普勒格距 {ul.doppler[1]-ul.doppler[0]:g} Hz · 静态抑制")
    values = (f"{fc/1e9:.5f} GHz", f"{ul.period/2:g} ms", f"{ul.valid} / {SPAN//ul.period}", str(u.start))
    for widget, value in zip(view.readings, values):
        widget.setText(value)
    qa, qb = ul.coherence
    text = (f"UE {baseline:g} m / {angle:+g}°   |   校正相干度 A {qa:.3f}  B {qb:.3f}"
            f"   |   上行峰 {len(ul.peaks)}")
    if ul.peaks:
        path, hz, _ = max(ul.peaks, key=lambda p: p[2])
        text += f"   ·   最强峰超额路程 {path:.1f} m  {hz:+.1f} Hz"
    estimates = view.tracker.uplink(u, fc, ul, view.target_count.currentIndex()+1)
    if view.ul_reader:
        score = band_score(ul.level, ul.doppler, ul.excess)
        moving = view.tracker.activity.update(u.start, ("srs", u.rnti, fc, u.period), score)
        view.show_activity(moving)
        if not estimates and not moving:
            text += "   |   中线轨迹未确认"
    view.ul_info.setText(text)
    clean = view.clean.isChecked()
    key = ("srs", clean, ul.period, ul.level.shape)
    if view.fast_plot != key:
        setup(view, ul, key)
    heat, marks, path_line, hz_line = view.artists
    heat.set_data(denoise(ul.level, uplink=True).clip(FLOOR, TOP) if clean else ul.level)
    marks.set_visible(view.candidates.isChecked())
    marks.set_data([p[0] for p in ul.peaks], [p[1] for p in ul.peaks])
    path_line.set_ydata(ul.level.max(axis=0))
    hz_line.set_ydata(ul.level.max(axis=1))
    view.display_tracks(estimates, lambda d,v: project(d,v,fc,baseline,angle))
    view.paint_indoor()
