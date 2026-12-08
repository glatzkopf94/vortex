"""Resolve a saved ingest input to its private receiver, using the Core database."""
import json
import os
import re
import select
import socket
from pathlib import Path
from uid_motion import MESSAGES

SOCKET='/run/vortex-reolink/motion.sock'


def source_for(channel):
    path=Path(os.environ.get('CORE_DB_DIR','/core/config'))
    if path.is_dir(): path=path/'db.json'
    data=json.loads(path.read_text())
    key='restreamer-ui:ingest:'+channel
    processes=data.get('process',{})
    proc=(processes.get(key,{}) if isinstance(processes,dict) else
          next((p for p in processes if p.get('id')==key),{}))
    inputs=proc.get('config',proc).get('input',[])
    for item in inputs[:1]:  # Vortex's primary ingest input carries the channel video.
        m=re.fullmatch(r'rtsp://reolink:(\d{1,5})/([0-9a-f]{32})/(?:main|sub)/?',item.get('address',''))
        if m:return (m[2],int(m[1]))
    return None


def connect(source,op):
    sock=socket.socket(socket.AF_UNIX)
    try:
        sock.settimeout(3)
        sock.connect(SOCKET)
        sock.sendall((json.dumps([op,*source])+'\n').encode())
        return sock
    except OSError:
        sock.close()
        raise ValueError('UID-Zuordnung: privater Kameraempfänger nicht erreichbar') from None


def details(source):
    with connect(source,'info') as sock, sock.makefile('rb') as f:
        obj=json.loads(f.readline(2048))
        if obj.get('error'):raise ValueError('Gespeicherte UID-Quelle im Empfänger nicht gefunden')
        return obj


class LinkedCamera:
    def __init__(self,source):
        self.source=source
        self.sock=None
        self.status='Anmeldung mit den Zugangsdaten des Kanals läuft'

    def subscribe(self):
        self.close()
        self.sock=connect(self.source,'listen')
        self.buf=b''

    def sync(self):pass

    def pull(self):
        if not select.select([self.sock],[],[],1)[0]:return []
        data=self.sock.recv(8192)
        if not data:raise ValueError('Verbindung zum UID-Empfänger beendet')
        lines=(self.buf+data).split(b'\n')
        self.buf=lines.pop()
        events=[]
        for line in lines:
            if line==b'READY':self.status='UID verbunden · Bewegungsereignisse abonniert'
            elif line.startswith(b'ERROR '):
                raise ValueError(MESSAGES.get(line[6:].decode(),'UID-Quelle im Empfänger nicht verfügbar'))
            elif line.startswith((b'START ',b'STOP ')):
                state,stamp=line.split()
                events.append((float(stamp),state==b'START'))
        return events

    def close(self):
        if self.sock:self.sock.close()
        self.sock=None
