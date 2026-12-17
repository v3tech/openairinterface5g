"""One writer per sliding window. Publish only complete, timestamped snapshots."""
from concurrent.futures import ThreadPoolExecutor, Future
import time
from indoor import HOP, CPI_BLOCKS
from dual import branch, combine


class Stream:
    def __init__(self, one, two):
        self.readers = [reader for reader in (one, two) if reader]
        self.io = ThreadPoolExecutor(max_workers=len(self.readers), thread_name_prefix="iq")
        self.dsp = ThreadPoolExecutor(max_workers=len(self.readers)+1, thread_name_prefix="rd")
        self.reading = self.running = self.pending = self.last = None
        self.key = None
        self.next_check = 0

    def close(self):
        self.io.shutdown(wait=False)
        self.dsp.shutdown(wait=False)

    def reset(self):
        self.key = self.last = self.pending = None
        if self.reading:
            self.reading = (None, *self.reading[1:])
        self.running = None
        self.next_check = 0

    @staticmethod
    def read(reader, delay, index):
        try:
            blocks = tuple(reader.update(delay, index))
            if len(blocks)!=CPI_BLOCKS or any(int(b.frame[2][0]) != (index-CPI_BLOCKS+1+j)*HOP
                                               for j,b in enumerate(blocks)):
                raise ValueError('采集时戳不连续')
            return blocks
        except Exception:
            reader.blocks.clear()
            raise

    def poll(self, key, fetch):
        delay, off, motion, clean, mode, joint = key
        if self.key != key:
            self.reset()
            self.key = key
        now = time.monotonic()
        psd = result = None
        if self.reading and all(f.done() for f in self.reading[2]):
            tag, index, reads = self.reading
            self.reading = None
            if tag == key:
                one = reads[0].result()
                two = None
                error = None
                if len(reads)>1:
                    try:
                        two = reads[1].result()
                    except (OSError, ValueError) as exc:
                        if mode == 2:
                            raise
                        error = exc
                _, x, y = one[-1].spectrum
                if two and mode != 1:
                    _, x2, y2 = two[-1].spectrum
                    if mode == 2:
                        x,y = x2,y2
                    else:
                        y = combine(y,y2,.5)
                psd = index, x, y
                self.pending = one,two,error
        if self.reading is None and now >= self.next_check:
            self.next_check = now+.005
            index = self.readers[0].rings.latest()
            if len(self.readers)>1:
                other = self.readers[1].rings.latest()
                if 0 <= index-other <= 1:
                    index = other
            if index != self.last:
                self.changed = now
                self.last = index
                self.reading = key,index,[self.io.submit(self.read,r,d,index)
                                          for r,d in zip(self.readers,(delay,off))]
            elif now-self.changed>1:
                raise ValueError('采集停滞')
        if self.running and all(f is None or f.done() for f in self.running[2:]):
            result,self.running = self.running,None
        # Coalesce only the pending analysis, never queue stale CPIs or skip validation.
        if self.pending and not self.running:
            one,two,error = self.pending
            self.pending = None
            first = self.dsp.submit(branch,one,motion,clean)
            second = None
            if two:
                second = self.dsp.submit(self.analyze_second,two,motion,clean,off)
            elif error:
                second = Future()
                second.set_exception(error)
            ul = self.dsp.submit(fetch,int(one[0].frame[2][0])) if joint else None
            self.running = one,two,first,second,ul
        return psd,result

    @staticmethod
    def analyze_second(blocks,motion,clean,off):
        return branch(blocks,motion,clean),off+blocks[-1].check.get('lag',0)
