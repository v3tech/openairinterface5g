'''Radio-time tracking shared by the desktop and offline regression.'''
import numpy as np

from activity import Activity, Source, band_score
from radial import Radial, paired_lines
from srs import C, associate
from track_labels import TrackLabels
from tracking import Tracks


class Tracker:
    def __init__(self, baseline, angle):
        self.geometry = baseline, angle
        self.activity = Activity()
        self.source = Source()
        self.tracks = Tracks()
        self.radial = Radial()
        self.labels = TrackLabels()

    def echo(self, stamp, fc, peaks, branches, ul, axes, maps, limit, key, score=None):
        if maps is not None:
            peaks = paired_lines(peaks, *axes, maps[0])
        self.candidates = peaks  # GUI pair indices refer to this filtered list.
        pairs = associate(peaks, ul, fc, *self.geometry) if ul else {}
        if ul:
            if score is None:
                score = band_score(ul.level, ul.doppler, ul.excess)
            ul.moving = self.activity.update(stamp, (key, ul.period), score, peaks)
        else:
            self.activity.reset()
        tracks = self.tracks.update(stamp, peaks, ul, pairs, fc, *self.geometry, key, branches, limit)
        if maps is not None:
            tracks = self.radial.update(stamp, (key, limit), tracks, peaks, branches, *axes, maps)
        else:
            self.radial.reset()
        return self.labels.assign_echo(stamp, tracks, (key, limit)), pairs

    def uplink(self, sounding, fc, ul, limit):
        key = ('srs', sounding.rnti, fc, *self.geometry, ul.period)
        peaks = centerline(ul.peaks, fc, *self.geometry)
        tracks = self.tracks.update(sounding.start, peaks, None, {}, fc, *self.geometry, key, limit=limit)
        return self.labels.assign(sounding.start, tracks, (key, limit))

def centerline(peaks, fc, baseline, angle):
    """Invert excess path and its derivative only where radial motion is observable."""
    projected = baseline * np.cos(np.deg2rad(angle))
    out = []
    for path, hz, _ in sorted(peaks, key=lambda p: -p[2]):
        if path < 3 or fc <= 0:
            continue
        distance = path * (path + 2*baseline) / (2*(path + baseline - projected))
        leg = path + baseline - distance
        slope = 1 + (distance - projected) / max(leg, 1e-6)
        if slope >= 1:
            speed = hz * C / (fc * slope)
            if abs(speed) <= 5:
                out.append((float(distance), float(speed)))
    return out
