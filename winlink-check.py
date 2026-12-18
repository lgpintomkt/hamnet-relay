"""One CMS self-test for HAMNET Relay. Run in WSL with sudo python3 winlink-check.py."""
import json
import os
import secrets
import select
import socket
import subprocess
import tempfile
import time
from pathlib import Path

def report(line):
    value = line.strip().lower()
    if not value:
        return
    for prefix, label in [
        (b'callsign', 'callsign prompt'), (b'password', 'Telnet service prompt'),
        (b'[', 'server identification'), (b';pq:', 'secure challenge'),
        (b';fw:', 'forwarding list'), (b';pm:', 'inbound mail waiting'),
        (b'fs ', 'proposal response'), (b'ff', 'turn returned'), (b'fq', 'session ended'),
        (b'fc ', 'inbound proposal'), (b'f>', 'end of proposals')]:
        if value.startswith(prefix):
            if prefix == b'fs ':
                label += ' / ' + {b'+':'accept',b'y':'accept',b'-':'reject or duplicate',
                                  b'n':'reject or duplicate',b'=':'defer',b'l':'defer',
                                  b'h':'defer',b'r':'reject',b'a':'resume',b'!':'resume'}.get(value[3:4], 'other')
            print('CMS:', label, flush=True)
            return
    if value.endswith(b'>'):
        print('CMS: ready prompt', flush=True)
    elif value.startswith(b'***'):
        categories = ['secure login failed','password','authentication','login','callsign',
                      'already connected','duplicate','invalid','blocked','denied',
                      'timeout','unsupported','error','busy','limit','version','stats']
        print('CMS notice:', next((x for x in categories if x.encode() in value), 'other'), flush=True)

def relay(listener):
    listener.settimeout(12)
    with listener.accept()[0] as client, socket.socket(socket.AF_UNIX) as upstream:
        client.settimeout(10)
        upstream.settimeout(10)
        upstream.connect('/run/relay-winlink/gateway.sock')
        buf = b''
        end = time.monotonic() + 100
        while time.monotonic() < end:
            ready = select.select([client,upstream],[],[],5)[0]
            for src in ready:
                chunk = src.recv(16384)
                if not chunk:
                    if buf: report(buf)
                    print('Closed by', 'gateway' if src is upstream else 'sender')
                    return
                if src is upstream:
                    lines = (buf+chunk).replace(b'\n', b'\r').split(b'\r')
                    buf = lines.pop()[:4096]
                    for line in lines: report(line)
                    client.sendall(chunk)
                else:
                    upstream.sendall(chunk)

def main():
    image = subprocess.check_output(['docker','inspect','--format','{{.Image}}',
                                     'relay-pwa-alerts-1'], text=True).strip()
    if not Path('/run/relay-winlink/gateway.sock').is_socket():
        raise SystemExit('Station gateway socket missing')
    q = dict(Host='cms', From='CR7CKE', To='CR7CKE', MID=secrets.token_hex(6).upper(),
             Subject='Relay CMS test', Body='One test message from HAMNET Relay.')
    with tempfile.TemporaryDirectory(dir='/run') as folder, socket.socket(socket.AF_UNIX) as listener:
        path = folder+'/gateway.sock'
        listener.bind(path)
        listener.listen(1)
        os.chown(path,0,10001)
        os.chmod(path,0o660)
        os.chown(folder,0,10001)
        os.chmod(folder,0o750)
        cmd = ['docker','run','--rm','-i','--network','none','--read-only',
               '--cap-drop','ALL','--security-opt','no-new-privileges',
               '-v',folder+':/link:ro','-v','/etc/hamnet-relay/winlink:/credentials:ro',
               '--entrypoint','/usr/local/bin/b2send',image]
        with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
            p.stdin.write(json.dumps(q).encode())
            p.stdin.close()
            try:
                relay(listener)
            except OSError as e:
                print('Transport:', type(e).__name__)
            listener.close()
            p.wait(timeout=110)
            out, err = p.stdout.read().strip(), p.stderr.read().strip()
            known = ['accepted','already known or rejected','gateway socket unavailable',
                     'gateway selection failed','gateway greeting failed','invalid Winlink message',
                     'message encoding failed','check Winlink secure login','B2F transfer not acknowledged']
            print('Sender exit',p.returncode,next((x for x in known if out==x.encode()
                  or err.endswith(x.encode())), 'unclassified failure'))
if __name__ == '__main__':
    main()
