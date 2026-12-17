"""Read the box's displayed AI win probability, with duplicate-frame confirmation."""

import re
import time
import hashlib

import cv2


_PERCENT = re.compile(r"(?<!\d)(\d{1,3})\s*[%％]")


def parse_ai_winrate(evidence, min_confidence=0.90):
    for line in evidence.lines:
        text = line.text.strip()
        if line.confidence < min_confidence or not text.upper().startswith("AI"):
            continue
        matches = _PERCENT.findall(text)
        if len(matches) == 1 and int(matches[0]) <= 100:
            return int(matches[0])
    return None


class BoxWinrateMonitor:
    def __init__(self, capture, backend, *, interval=.75, clock=time.monotonic):
        self.capture = capture
        self.backend = backend
        self.interval = interval
        self.clock = clock
        self.next_read_at = 0.0
        self.last_value = None
        self.consecutive = 0
        self.last_hash = None
        self.invalid_retry_at = 0.0
        self.ocr_calls = 0
        self.cache_hits = 0
        self.last_capture_ms = 0.0
        self.last_ocr_ms = 0.0
        self.banner_region = None
        self.banner_shape = None
        self.last_lines = ()

    def reset(self):
        self.next_read_at = 0.0
        self.last_value = None
        self.consecutive = 0
        self.last_hash = None
        self.invalid_retry_at = 0.0
        self.banner_region = None
        self.banner_shape = None

    def _audit(self,value,reason):
        self.last_diagnostic=reason
        try:
            import os
            from src.card_catalog import data_root
            from src.component_packet_store import PacketPublisher
            geometry=getattr(self.capture,'winrate_geometry',None)
            PacketPublisher(data_root()/'runtime/winrate-latest.json').publish(dict(
                at=time.time(),worker_pid=os.getpid(),value=value,reason=reason,
                lines=list(getattr(self,'last_lines',())),region=getattr(self,'banner_region',None),
                frame_shape=getattr(self,'banner_shape',None),size=geometry.size if geometry else None,
                dpi=geometry.dpi if geometry else None,ocr_calls=self.ocr_calls,cache_hits=self.cache_hits))
        except OSError:pass

    def _learn_region(self,evidence,shape,offset=0):
        for line in evidence.lines:
            if parse_ai_winrate(type('Evidence',(),{'lines':[line]})()) is None:continue
            box=getattr(line,'box',None)
            if not box:return
            xs,ys=zip(*box);h,w=shape
            region=(max(0,offset+int(min(xs)/3)-4),max(0,int(min(ys)/3)-4),min(w,offset+int(max(xs)/3)+5),min(h,int(max(ys)/3)+5))
            if region[2]>region[0] and region[3]>region[1]:self.banner_region=region;self.last_hash=None
            return

    def sample(self):
        now = self.clock()
        if now < self.next_read_at:
            return None
        self.next_read_at = now + self.interval
        started = time.perf_counter()
        pixels = self.capture.capture_winrate()
        self.last_pixels = pixels
        self.last_capture_ms = (time.perf_counter()-started)*1000
        if pixels is None or pixels.size == 0:
            self.last_value = None
            self.consecutive = 0
            self._audit(None,'empty_capture')
            return None
        shape=pixels.shape[:2]
        if shape!=getattr(self,'banner_shape',None):
            self.banner_shape=shape;self.banner_region=None;self.last_hash=None
        region=getattr(self,'banner_region',None)
        if region is not None:
            left,top,right,bottom=region;pixels=pixels[top:bottom,left:right]
        digest = hashlib.blake2s(pixels.tobytes(),digest_size=16).digest()
        if digest == self.last_hash and (self.last_value is not None or now < self.invalid_retry_at):
            self.cache_hits += 1
            self._audit(self.last_value,'cached_label' if self.last_value is not None else 'percentage_not_found')
            return self.last_value
        self.last_hash = digest
        self.invalid_retry_at = now + 3.0
        started = time.perf_counter()
        # Full-width panoramas get shrunk by OCR detectors until the header is
        # unreadable. Search overlapping tiles, then retain the exact label ROI.
        tile_width=max(192,min(512,pixels.shape[0]*6))
        starts=(0,) if region is not None else range(0,pixels.shape[1],max(1,tile_width-pixels.shape[0]*2))
        value=None;lines=[]
        for offset in starts:
            tile=pixels if region is not None else pixels[:,offset:offset+tile_width]
            enlarged=cv2.resize(tile,None,fx=3,fy=3,interpolation=cv2.INTER_CUBIC)
            self.ocr_calls += 1
            evidence=self.backend.recognize(enlarged,"winrate","winrate_banner")
            lines.extend(line.text for line in evidence.lines)
            value=parse_ai_winrate(evidence)
            if value is not None:break
        self.last_ocr_ms = (time.perf_counter()-started)*1000
        self.last_lines=tuple(lines)
        if value is None:
            self.last_value = None
            self.consecutive = 0
            if region is not None:self.banner_region=None;self.last_hash=None
            self._audit(None,'percentage_not_found')
            return None
        if region is None:self._learn_region(evidence,shape,offset)
        self.consecutive = self.consecutive + 1 if value == self.last_value else 1
        self.last_value = value
        self._audit(value,'recognized')
        # The threshold controller confirms two low readings, which may differ.
        return value
