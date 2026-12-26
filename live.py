import argparse
import json
import os
import pty
import select
import shutil
import signal
import sqlite3
import struct
import subprocess
import tempfile
import threading
import time
import tty
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

os.chdir(Path(__file__).resolve().parent)
children=[]
guard=threading.Lock()
link=True
lost_ack=False
duplicates=0

def start(args, **options):
    child=subprocess.Popen(args, **options)
    children.append(child)
    return child

def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()

def wait_until(check, timeout=12):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if check():
            return
        time.sleep(.05)
    raise AssertionError("timeout: "+str(check))

def set_input(t,h):
    path=folder/'next'
    path.write_text(f"{int(t)} {int(h)}\n")
    path.replace(folder/'input')

def receiver():
    global duplicates,lost_ack
    sink=sqlite3.connect(folder/'receiver.db')
    sink.execute("CREATE TABLE received(id INTEGER PRIMARY KEY,device,t,h,state,fan)")
    for line in sub.stdout:
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if (not isinstance(row, list) or len(row) != 6
                or any(type(v) is not int or not -(2**63) <= v < 2**63 for v in row)
                or row[0] <= 0 or row[1] not in (1, 2)):
            continue
        with guard:
            if not link:
                continue
            with sink:
                change=sink.execute("INSERT OR IGNORE INTO received VALUES(?,?,?,?,?,?)",row)
            if change.rowcount==0:
                previous = sink.execute("SELECT * FROM received WHERE id=?", (row[0],)).fetchone()
                if previous != tuple(row):
                    continue
                duplicates+=1
            if lost_ack:
                lost_ack=False
                continue
            pub.stdin.write(str(row[0])+'\n')
            pub.stdin.flush()
    sink.close()

def read_status():
    with sqlite3.connect(folder/'edge.db') as db:
        total,pending=db.execute("SELECT count(*),count(*) FILTER (WHERE delivered=0) FROM samples").fetchone()
        rows=db.execute("SELECT device,t,h,state,fan,ts FROM samples ORDER BY id DESC LIMIT 120").fetchall()
    latest={}
    for device,t,h,state,fan,ts in rows:
        latest.setdefault(device,dict(t=t/10,h=h/10,state=state,fan=fan,age=round(time.time()-ts,2)))
    return dict(devices=latest,total=total,pending=pending,link=link,duplicates=duplicates,
                history=[row[1]/10 if row[3]!=2 else None for row in reversed(rows) if row[0]==1])

def verify_serial(fd):
    # Known Modbus FC04 request and an independent bitwise CRC check.
    def frame(start):
        raw=struct.pack('>BBHH',1,4,start,4)
        crc=65535
        for b in raw:
            crc^=b
            for _ in range(8):
                crc=(crc>>1)^(0xa001 if crc&1 else 0)
        return raw+struct.pack('<H',crc)
    request=frame(0)
    os.write(fd,request[:-1]+bytes([request[-1]^1]))
    assert not select.select([fd],[],[],.15)[0]
    os.write(fd,frame(1))
    assert select.select([fd],[],[],1)[0] and os.read(fd,32)==bytes.fromhex('01 84 02 c2 c1')
    os.write(fd,b'junk'+request[:3])
    time.sleep(.001)
    os.write(fd,request[3:])
    assert select.select([fd],[],[],1)[0]
    data=os.read(fd,32)
    assert len(data)==13 and data[:11]==struct.pack('>BBBHHHH',1,4,8,245,550,0,0),data
    print("PASS RTU: bad CRC ignored, illegal address exception, noisy split frame recovered")

def set_link(enabled):
    global link
    with guard:
        link=enabled

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass
    def respond(self,body,mime):
        self.send_response(200)
        self.send_header("Content-Type",mime)
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path=='/':
            self.respond(Path('dashboard.html').read_bytes(),'text/html; charset=utf-8')
        elif self.path=='/status':
            self.respond(json.dumps(read_status()).encode(),'application/json')
        else:
            self.send_error(404)
    def do_POST(self):
        if self.path!='/control' or self.headers.get('Content-Type')!='application/json':
            return self.send_error(400)
        try:
            size=int(self.headers.get('Content-Length',0))
            if not 0<size<256:
                raise ValueError
            command=json.loads(self.rfile.read(size))
            if type(command.get('link')) is bool:
                set_link(command['link'])
            else:
                t,h=int(command['t']),int(command['h'])
                if not (t==-999 or -400<=t<=800) or not 0<=h<=1000:
                    raise ValueError
                set_input(t,h)
        except (ValueError,KeyError,TypeError,AttributeError):
            return self.send_error(400)
        self.respond(b'{}','application/json')

def start_gateway():
    return start(['bin/gateway',os.ttyname(slave),str(folder/'edge.db')])

def verify():
    global lost_ack
    for t,h,state in [(335,710,1),(290,620,1),(280,620,0),(-999,0,2),(235,550,0)]:
        set_input(t,h)
        def matched():
            item=read_status()['devices'].get(1,{})
            return (item.get('t'),item.get('h'),item.get('state'),item.get('fan'))==(t/10,h/10,state,int(state==1))
        wait_until(matched)
    print("PASS RTU + TCP: fan hysteresis, humidity, alarm, fault and recovery")
    wait_until(lambda: read_status()['pending']==0)
    set_link(False)
    wait_until(lambda: read_status()['pending']>=10)
    stop(gateway)
    with sqlite3.connect(folder/'edge.db') as db:
        saved = db.execute('SELECT id,device,t,h,state,fan FROM samples WHERE delivered=0 ORDER BY id').fetchall()
    before=len(saved)
    restarted=start_gateway()
    wait_until(lambda: read_status()['pending']>before)
    print("PASS gateway restart while collector offline, persisted rows:",before)
    lost_ack=True
    set_link(True)
    wait_until(lambda: duplicates>0 and read_status()['pending']==0,25)
    print("PASS lost ACK: receiver deduplicated replay")
    with sqlite3.connect(folder/'receiver.db') as db:
        recovered = db.execute('SELECT * FROM received WHERE id BETWEEN ? AND ? ORDER BY id',
                               (saved[0][0],saved[-1][0])).fetchall()
        assert recovered == saved
    print("PASS every pre-restart pending row matched by ID and payload")
    stop(device)
    wait_until(lambda: read_status()['devices'][2]['age']>1.5)
    start(['bin/device'])
    wait_until(lambda: read_status()['devices'][2]['age']<.65)
    print("PASS TCP device stopped and recovered while RTU remained active")
    stop(mq)
    wait_until(lambda:read_status()['pending']>=8)
    start([broker,'-p','21884'],env=env,stderr=subprocess.DEVNULL)
    wait_until(lambda:read_status()['pending']==0,30)
    print("PASS MQTT broker offline and restarted: automatic reconnect, backlog drained")
    wait_until(lambda:read_status()['pending']==0)
    stop(restarted)
    with sqlite3.connect(folder/'edge.db') as edge,sqlite3.connect(folder/'receiver.db') as sink:
        sent=edge.execute('SELECT id,device,t,h,state,fan FROM samples ORDER BY id').fetchall()
        received=sink.execute('SELECT * FROM received ORDER BY id').fetchall()
        assert len(sent)>10 and sent==received and {r[1] for r in sent}=={1,2}
        print("PASS complete ordered replay, both sources matched:",len(sent))

if __name__=='__main__':
    args=argparse.ArgumentParser()
    args.add_argument('--test',action='store_true')
    args.add_argument('--port',type=int,default=8765)
    options=args.parse_args()
    signal.signal(signal.SIGTERM,lambda *_:exit(0))
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        master,slave=pty.openpty()
        tty.setraw(slave)
        set_input(245,550)
        try:
            broker=shutil.which('mosquitto') or '/var/tmp/tlab-broker/usr/sbin/mosquitto'
            env=dict(os.environ,LD_LIBRARY_PATH='/var/tmp/tlab-broker/usr/lib/x86_64-linux-gnu')
            mq=start([broker,'-p','21884'],env=env,stderr=subprocess.DEVNULL)
            device=start(['bin/device'])
            terminal=start(['bin/terminal',str(master),str(folder/'input')],pass_fds=(master,))
            time.sleep(.5)
            assert all(p.poll() is None for p in children), "port busy or service failed"
            verify_serial(slave)
            sub=start(['mosquitto_sub','-p','21884','-t','lab/v2/data','-q','1'],stdout=subprocess.PIPE,text=True,errors='replace')
            pub=start(['mosquitto_pub','-p','21884','-t','lab/v2/ack','-q','1','-l'],stdin=subprocess.PIPE,text=True)
            thread=threading.Thread(target=receiver,daemon=True)
            thread.start()
            gateway=start_gateway()
            time.sleep(.6)
            wait_until(lambda:len(read_status()['devices'])==2)
            if options.test:
                verify()
            else:
                print(f'http://127.0.0.1:{options.port}',flush=True)
                with HTTPServer(('127.0.0.1',options.port),Handler) as server:
                    server.serve_forever()
        finally:
            # Stop consuming before closing the pipe used to send receipts.
            if 'thread' in globals() and thread.is_alive():
                stop(sub)
                thread.join(timeout=3)
            for child in reversed(children):
                stop(child)
            os.close(master)
            os.close(slave)
