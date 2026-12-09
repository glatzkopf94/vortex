"""Match the first H.264 picture in a finished DVR segment with receiver evidence."""
import collections
import json
import os
from pathlib import Path
import re
import statistics
import tempfile
import time
from datetime import datetime

ROOT = Path(os.environ.get("CORE_STORAGE_DISK_DIR", "/core/data"))
RING = Path("/run/vortex-reolink/frame-clock")

def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        try:
            out.write(data)
            out.flush()
            os.fchmod(out.fileno(), 0o644)
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)

def rows(text, channel):
    pdt = None
    gap = False
    for line in text.splitlines():
        if line.startswith("#EXT-X-PROGRAM-DATE-TIME:"):
            pdt = datetime.fromisoformat(line[25:].replace("Z","+00:00")).timestamp()
        elif line == "#EXT-X-GAP":
            gap = True
        elif line and not line.startswith("#"):
            m = re.search(r"/(\d{8})/(\d{10})-([0-9a-f]{12})-(\d+)\.ts$",line)
            if m and pdt is not None and not gap:
                parts = Path(line).parts
                if channel in parts:
                    tail = parts[parts.index(channel):]
                    if ".." not in tail:
                        yield m[3], ROOT.joinpath(*tail), pdt
            pdt = None
            gap = False

def first_video(path):
    # Reassemble the first video PES, checking continuity on its PID. Ignore
    # trailing data in case the TS muxer packed padding after a bounded PES.
    with path.open("rb") as f:
        data = f.read(3*1024*1024)
    pid = counter = None
    parts = []
    complete = False
    for i in range(0,len(data)-187,188):
        pkt = data[i:i+188]
        if pkt[0] != 0x47:
            return
        stream = (pkt[1]&31)*256 + pkt[2]
        mode = pkt[3]>>4 & 3
        if mode not in (1,3):
            continue
        off = 4 if mode == 1 else 5+pkt[4]
        payload = pkt[off:]
        first = bool(pkt[1]&64)
        if pid is None:
            if not (first and len(payload)>=9 and payload[:3]==b'\0\0\1' and 224<=payload[3]<=239):
                continue
            pid = stream
        if stream != pid:
            continue
        if first and parts:
            complete = True
            break
        if pkt[1]&128 or (counter is not None and pkt[3]&15 != (counter+1)%16):
            return
        counter = pkt[3]&15
        parts.append(payload)
    if not parts:
        return
    pes = b''.join(parts)
    size = int.from_bytes(pes[4:6],"big")
    if size and len(pes) >= 6+size:
        pes = pes[:6+size]
    elif not complete and len(data)==3*1024*1024:
        return
    for nal in re.split(b'\x00\x00\x01',pes[9+pes[8]:])[1:]:
        nal = nal.rstrip(b'\0')
        if not nal or nal[0]&31 not in (1,5):
            continue
        if nal[0]&31 != 5 or len(nal)<128:
            return
        h=14695981039346656037
        for b in len(nal).to_bytes(8,'little')+nal[:64]+nal[-64:]:
            h=((h^b)*1099511628211)&0xffffffffffffffff
        return h

def sample(path, pdt, camera_id):
    h = first_video(path)
    if h is None:
        return
    slot = RING / camera_id / f"{h%1024:03x}"
    try:
        key, value = slot.read_text().split()
        camera = int(value)
    except (OSError,ValueError):
        return
    # Segment name contains server time at segment creation. Suppress stale,
    # zone-shifted or otherwise implausible camera clocks.
    if key == f"{h:016x}" and abs(camera-int(path.name[:10])) <= 120 and abs(camera-pdt)<=120:
        return camera + 0.5 - pdt

def calibrate(samples):
    if len(samples) >= 3 and max(samples)-min(samples) <= 1.25:
        return round(statistics.median(samples),3)

def sources():
    db = Path(os.environ.get("CORE_DB_DIR", "/core/config"))
    data = json.loads((db / "db.json" if db.is_dir() else db).read_text())
    processes = data.get("process", {})
    if isinstance(processes, list):
        processes = {p["id"]: p for p in processes}
    for key, process in processes.items():
        match = re.fullmatch(r"restreamer-ui:ingest:([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})", key)
        if not match:
            continue
        config = process.get("config", process)
        inputs = config.get("input") or []
        if inputs:
            uid = re.fullmatch(r"rtsp://reolink:\d+/([0-9a-f]{32})/(?:main|sub)/?", inputs[0].get("address", ""))
            if uid:
                yield match[1], uid[1]


class ChannelClock:
    def __init__(self, channel, camera):
        self.channel = channel
        self.camera = camera
        self.previous = None
        self.evidence = collections.deque(maxlen=3)
        self.public = ROOT / (channel + "-clock.json")
        try:
            self.offsets = json.loads(self.public.read_text())
            if not isinstance(self.offsets, dict):
                self.offsets = {}
        except (OSError,ValueError):
            self.offsets = {}

    def update(self):
        for suffix in ("_output_0.m3u8", ".m3u8"):
            index = ROOT / (self.channel + suffix)
            if not index.is_file():
                continue
            segments = list(rows(index.read_text(), self.channel))
            if segments:
                break
        else:
            return
        runs = {run for run, _, _ in segments}
        self.offsets = {k:v for k,v in self.offsets.items() if k in runs}
        run, path, pdt = segments[-1]
        if self.previous != (run,path):
            delta = sample(path,pdt,self.camera)
            if delta is not None:
                if not self.previous or self.previous[0] != run:
                    self.evidence.clear()
                self.previous = (run,path)
                self.evidence.append(delta)
                estimate = calibrate(self.evidence)
                if estimate is not None and (run not in self.offsets or abs(self.offsets[run]-estimate)>1.25):
                    self.offsets[run] = estimate
        encoded = json.dumps(self.offsets,sort_keys=True).encode()
        if not self.public.exists() or self.public.read_bytes() != encoded:
            atomic(self.public,encoded)


def main():
    clocks = {}
    while True:
        try:
            active = set(sources())
        except (ValueError,OSError,KeyError):
            time.sleep(8)
            continue
        for key in clocks.keys() - active:
            del clocks[key]
        for key in active:
            try:
                if key not in clocks:
                    clocks[key] = ChannelClock(*key)
                clocks[key].update()
            except (OSError,ValueError):
                continue
        time.sleep(8)


if __name__ == "__main__":
    main()
