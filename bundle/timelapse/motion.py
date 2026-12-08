import os
import re
from uid_motion import UIDCamera
import sqlite3
import threading
import time
from urllib.parse import urlsplit
from onvif_motion import Camera


class Motion:
    def __init__(self, root):
        path = root/'motion.sqlite'
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.RLock()
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS config(id TEXT PRIMARY KEY, enabled INTEGER, url TEXT, user TEXT, password TEXT);
        CREATE TABLE IF NOT EXISTS intervals(channel TEXT,start REAL,end REAL,PRIMARY KEY(channel,start));
        UPDATE intervals SET end=min(start+120,max(start,strftime('%s','now')*1.0)) WHERE end IS NULL;
        """)
        self.jobs = {}
        self.status = {}
        for cid,url,user,pwd in self.db.execute('SELECT id,url,user,password FROM config WHERE enabled').fetchall():
            self.launch(cid,url,user,pwd)

    def settings(self,cid):
        with self.lock:
            row = self.db.execute('SELECT enabled,url,user FROM config WHERE id=?',(cid,)).fetchone() or (0,'','')
            uid = row[1].startswith('uid:')
            return dict(enabled=bool(row[0]), mode='uid' if uid else 'onvif',
                        uid=row[1][4:] if uid else '', url='' if uid else row[1],
                        user=row[2],status=self.status.get(cid,''))

    def configure(self,cid,req):
        with self.lock, self.db:
            url,user = req['url'].strip(),req['user'].strip()
            uid_mode = req.get('mode','onvif')=='uid'
            if uid_mode:
                url='uid:'+req.get('uid','').strip()
            old = self.db.execute('SELECT url,user,password FROM config WHERE id=?',(cid,)).fetchone()
            password = req.get('password') or (old[2] if old and old[:2]==(url,user) else '')
            enabled = req['enabled'] is True
            if enabled and uid_mode:
                if not re.fullmatch(r'[A-Za-z0-9-]{4,128}',url[4:]) or not user or not password:
                    raise ValueError('Kamera-UID, Benutzername und Passwort erforderlich')
                if any(c in user+password for c in ('\n','\r','\x00')):
                    raise ValueError('Ungültiges Zeichen in den Zugangsdaten')
            elif enabled:
                dest = urlsplit(url)
                if dest.scheme not in ('http','https') or not dest.hostname or dest.username or dest.fragment or not dest.path or not user or not password:
                    raise ValueError('ONVIF-Geräte-URL, Benutzer und Passwort erforderlich')
            if cid in self.jobs:
                self.jobs.pop(cid).set()
            self.close_interval(cid,time.time())
            self.db.execute('INSERT OR REPLACE INTO config VALUES(?,?,?,?,?)',(cid,enabled,url,user,password))
            self.status[cid]=''
            if enabled:
                self.launch(cid,url,user,password)
            return self.settings(cid)

    def close_interval(self,cid,ts):
        self.db.execute('UPDATE intervals SET end=min(start+120,max(start,?)) WHERE channel=? AND end IS NULL',(ts,cid))

    def launch(self,cid,url,user,pwd):
        stop = self.jobs[cid] = threading.Event()
        cam=UIDCamera(url[4:],user,pwd) if url.startswith('uid:') else Camera(url,user,pwd)
        self.status[cid]='Suche per Reolink UID' if isinstance(cam,UIDCamera) else 'ONVIF-Verbindung wird aufgebaut'
        threading.Thread(target=self.worker,args=(cid,cam,stop),daemon=True).start()

    def worker(self,cid,cam,stop):
        previous = None
        last_ts = 0
        while not stop.is_set():
            try:
                cam.subscribe()
                next_sync = 0
                sync_supported = True
                while not stop.is_set():
                    if time.monotonic() >= next_sync:
                        next_sync = time.monotonic()+15
                        try:
                            cam.sync()
                            sync_supported = True
                        except ValueError:
                            sync_supported = False
                    events = list(cam.pull())
                    with self.lock, self.db:
                        if stop.is_set():
                            return
                        self.status[cid]=cam.status if hasattr(cam,'status') and sync_supported else ('ONVIF verbunden' if sync_supported else 'ONVIF verbunden · Kamera beantwortet nur Ereignismeldungen')
                        now=time.time()
                        for ts,active in events:
                            if abs(ts-now)>300:
                                ts=now
                            if ts<last_ts:
                                continue
                            last_ts=ts
                            if active and not previous:
                                self.db.execute('INSERT OR IGNORE INTO intervals VALUES(?,?,NULL)',(cid,ts))
                            elif not active:
                                self.close_interval(cid,ts)
                            previous=active
                        self.db.execute('UPDATE intervals SET end=start+120 WHERE channel=? AND end IS NULL AND start+120<=?',(cid,now))
                        self.db.execute('DELETE FROM intervals WHERE channel=? AND end<?',(cid,now-7*86400))
                    stop.wait(.15)
            except Exception as exc:
                with self.lock:
                    if not stop.is_set():
                        self.status[cid]='Verbindung wird erneut versucht · '+(str(exc) if isinstance(exc,ValueError) else type(exc).__name__)
                stop.wait(5)
            finally:
                if hasattr(cam,'close'):
                    cam.close()

    def public(self,cid):
        with self.lock:
            enabled=self.settings(cid)['enabled']
            now=time.time()
            rows=self.db.execute('SELECT start,coalesce(end,min(start+120,?)) FROM intervals WHERE channel=? AND start>=? ORDER BY start',(now,cid,now-7*86400-120)).fetchall() if enabled else []
            return dict(enabled=enabled,intervals=rows)
