"""Test64 extension to the Test63 motion store and event worker."""
import re
import threading
import time
import uuid
from urllib.parse import urlsplit
from motion import Motion as BaseMotion
from uid_motion import UIDCamera
from onvif_motion import Camera
from channel_uid import LinkedCamera,details,source_for


def camera_for(url,user,password,source):
    if source:return LinkedCamera(source)
    if url=='linked:':raise ValueError('Der Kanal verwendet keine gespeicherte UID-Quelle mehr')
    return UIDCamera(url[4:],user,password) if url.startswith('uid:') else Camera(url,user,password)


class RoutedCamera:
    def __init__(self,cid,values):
        self.cid,self.values=cid,values
        self.cam=None
        self.source=None

    def subscribe(self):
        self.close()
        self.source=source_for(self.cid)
        self.cam=camera_for(*self.values,self.source)
        self.cam.subscribe()

    def sync(self):
        if source_for(self.cid)!=self.source:raise ConnectionError('Kanalquelle geändert')
        self.cam.sync()

    def pull(self):return self.cam.pull()
    @property
    def status(self):return getattr(self.cam,'status','ONVIF verbunden')
    def close(self):
        if self.cam and hasattr(self.cam,'close'):self.cam.close()


class Motion(BaseMotion):
    def __init__(self,root):
        self.probes={}
        super().__init__(root)

    def launch(self,cid,url,user,pwd):
        stop=self.jobs[cid]=threading.Event()
        self.status[cid]='Verbindung wird aufgebaut'
        threading.Thread(target=self.worker,args=(cid,RoutedCamera(cid,(url,user,pwd)),stop),daemon=True).start()

    def public(self,cid):
        # BaseMotion.public calls settings; keep receiver information out of public requests.
        with self.lock:
            row=self.db.execute('SELECT enabled FROM config WHERE id=?',(cid,)).fetchone()
            now=time.time()
            enabled=bool(row and row[0])
            intervals=self.db.execute('SELECT start,coalesce(end,min(start+120,?)) FROM intervals WHERE channel=? AND start>=? ORDER BY start',(now,cid,now-7*86400-120)).fetchall() if enabled else []
            return dict(enabled=enabled,intervals=intervals)

    def settings(self,cid):
        with self.lock:
            saved=super().settings(cid)
            row=self.db.execute('SELECT url,user,length(password)>0 FROM config WHERE id=?',(cid,)).fetchone()
        source=source_for(cid)
        saved.update(linked=bool(source),hasPassword=bool(row and row[2]))
        if source:
            saved.update(mode='uid',uid='',url='',user='',hasPassword=False)
            try:saved.update(details(source))
            except (OSError,ValueError) as exc:saved['status']=str(exc)
        elif saved['url']=='linked:':saved.update(url='',user='',hasPassword=False)
        return saved

    def inputs(self,cid,req,required):
        source=source_for(cid)
        if source:return ('linked:','','',source)
        if req.get('linked'):raise ValueError('Kanalquelle geändert · Einstellungen erneut öffnen')
        is_uid=req.get('mode')=='uid'
        url=('uid:'+req.get('uid','').strip()) if is_uid else req.get('url','').strip()
        user=req.get('user','').strip()
        row=self.db.execute('SELECT password FROM config WHERE id=? AND url=? AND user=?',(cid,url,user)).fetchone()
        pwd=req.get('password') or (row[0] if row else '')
        if required:
            if not user or not pwd:raise ValueError('Benutzername und Passwort erforderlich')
            if is_uid:
                if not re.fullmatch(r'[A-Za-z0-9-]{4,128}',url[4:]) or any(c in user+pwd for c in ('\r','\n','\x00')):
                    raise ValueError('UID oder Zugangsdaten ungültig')
            else:
                d=urlsplit(url)
                if d.scheme not in ('http','https') or not d.hostname or d.username or d.fragment or not d.path:
                    raise ValueError('Vollständige ONVIF-Geräte-URL erforderlich')
                _=d.port
        return url,user,pwd,None

    def configure(self,cid,req):
        enabled=req.get('enabled') is True
        with self.lock,self.db:
            url,user,pwd,_=self.inputs(cid,req,enabled)
            if cid in self.jobs:self.jobs.pop(cid).set()
            self.close_interval(cid,time.time())
            self.db.execute('INSERT OR REPLACE INTO config VALUES(?,?,?,?,?)',(cid,enabled,url,user,pwd))
            self.status[cid]=''
            if enabled:self.launch(cid,url,user,pwd)
        return self.settings(cid)

    def probe(self,cid,req):
        with self.lock:
            if self.probes.get(cid,{}).get('state')=='running':
                raise ValueError('Für diesen Kanal läuft bereits eine Prüfung')
            values=self.inputs(cid,req,True)
            job=dict(token=uuid.uuid4().hex,state='running',message='Kamera-Anmeldung wird geprüft …')
            self.probes[cid]=job
            threading.Thread(target=self.run_probe,args=(job,values),daemon=True).start()
            return job.copy()

    def probe_status(self,cid,req):
        with self.lock:
            job=self.probes.get(cid)
            if not job or job['token']!=req.get('token'):raise ValueError('Prüfung abgelaufen')
            return job.copy()

    def run_probe(self,job,values):
        cam=None
        try:
            cam=camera_for(*values)
            cam.subscribe()
            if isinstance(cam,Camera):
                list(cam.pull())
            else:
                deadline=time.monotonic()+145
                while not cam.status.startswith('UID verbunden'):
                    if time.monotonic()>=deadline:raise ValueError('Zeitüberschreitung bei der UID-Anmeldung')
                    cam.pull()
            result=('ok','Anmeldung erfolgreich · Kamera hat das Bewegungsabonnement bestätigt.')
        except Exception as exc:
            detail=str(exc) if isinstance(exc,ValueError) else ('Zeitüberschreitung' if isinstance(exc,TimeoutError) else 'Kamera nicht erreichbar')
            if detail in ('ONVIF HTTP 401','ONVIF HTTP 403'):
                detail+=' · Kamera hat die Anfrage abgelehnt. Zugangsdaten und Berechtigung prüfen.'
            if 'Bewegungsabonnement nicht bestätigt' in detail:
                result=('partial','Anmeldung erfolgreich · Kamera hat das Bewegungsabonnement abgelehnt.')
            else:result=('error',detail)
        finally:
            if isinstance(cam,Camera) and hasattr(cam,'url'):
                try:cam.call(cam.url,'http://docs.oasis-open.org/wsn/bw-2/SubscriptionManager/UnsubscribeRequest','<Unsubscribe xmlns="http://docs.oasis-open.org/wsn/b-2"/>',cam.refs)
                except Exception:pass
            elif hasattr(cam,'close'):cam.close()
        with self.lock:job.update(state=result[0],message=result[1])
