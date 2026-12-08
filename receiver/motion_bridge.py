"""Serve private motion sessions with the receiver's current saved camera record."""
import json
import os
import select
import socketserver
import subprocess
from pathlib import Path

RECORDS=Path('/var/lib/vortex-reolink/cameras.json')
BINARY=Path(__file__).resolve().with_name('uid_motion')

class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(4)
        try:
            op,cid,port=json.loads(self.rfile.readline(512))
            cam=json.loads(RECORDS.read_text())[cid]
            if cam['port']!=port:raise ValueError()
            values=[cam[k] for k in ('uid','username','password')]
            if any(not isinstance(v,str) or '\n' in v or '\r' in v for v in values):raise ValueError()
        except (OSError,ValueError,TypeError,KeyError):
            self.wfile.write(b'{"error":true}\n' if locals().get('op')=='info' else b'ERROR SOURCE\n')
            return
        if op=='info':
            self.wfile.write((json.dumps(dict(uid=values[0],user=values[1],hasPassword=bool(values[2])))+'\n').encode())
            return
        if op!='listen':return
        proc=subprocess.Popen([str(BINARY)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            env={**os.environ,'VORTEX_ACK_PROFILE':'dynamic'})
        try:
            proc.stdin.write(('\n'.join(values)+'\n').encode())
            proc.stdin.close()
            while True:
                ready,_,_=select.select([self.connection,proc.stdout],[],[])
                if self.connection in ready:break
                data=os.read(proc.stdout.fileno(),8192)
                if not data:break
                self.wfile.write(data)
        except (OSError,EOFError):pass
        finally:
            proc.kill()
            proc.wait()
            proc.stdout.close()

def serve():
    path=Path('/run/vortex-reolink/motion.sock')
    path.unlink(missing_ok=True)
    with socketserver.ThreadingUnixStreamServer(str(path),Handler) as server:
        server.daemon_threads=True
        server.serve_forever()
