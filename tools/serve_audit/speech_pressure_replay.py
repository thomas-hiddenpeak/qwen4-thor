"""Replay real primary-package responses to the six pinned SDKs over isolated loopback HTTP."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
from urllib.parse import urlsplit

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from speech_pressure_matrix import DIRECT_STEPS,ENDPOINTS,direct,read,require,verified

def replay_sources(area, profiles):
    facts=read(profiles)
    case=area/"http-03"
    rows=direct(case,"primary",facts)
    sequence=[]
    for row,(kind,step,label) in zip(rows,DIRECT_STEPS,strict=True):
        name=label+".wire"
        data=verified(case/"client"/name,row["response_sha256"],4<<20)
        status=503 if step=="pressure" else 200
        sequence.append(dict(kind=kind,path="/v1"+ENDPOINTS[kind],data=data,status=status,sha=row["response_sha256"]))
    return facts["capacities"]["primary"],sequence

class Peer(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass
    def do_POST(self):
        srv=self.server
        try:
            index=len(srv.seen)
            require(index<len(srv.sequence),"extra SDK request")
            item=srv.sequence[index]
            require(self.path==item["path"] and self.headers.get("authorization")=="Bearer replay","unexpected route")
            count=int(self.headers.get("content-length","-1"))
            require(0<count<2<<20,"unbounded or missing request body")
            body=self.rfile.read(count)
            if item["kind"]=="asr":
                require(self.headers.get_content_type()=="multipart/form-data" and srv.audio in body and b"qwen3-asr-0.6b" in body,
                        "ASR SDK did not upload the source recording")
            else:
                parsed=json.loads(body)
                require(parsed["model"]==("qwen3.8-flash-next" if item["kind"]=="chat" else "qwen3-tts-12hz-1.7b-customvoice"),
                        "wrong request model")
            trace="q4t-cpu-replay-"+srv.label+"-"+str(index)
            srv.seen.append(dict(method="POST",path=self.path,status=item["status"],trace=trace,response_sha256=item["sha"]))
            self.send_response(item["status"])
            self.send_header("X-Request-Id",trace)
            self.send_header("Content-Type","audio/wav" if item["kind"]=="tts" and item["status"]==200 else "application/json")
            self.send_header("Content-Length",str(len(item["data"])))
            self.end_headers()
            self.wfile.write(item["data"])
        except Exception as err:
            srv.failures.append(str(err))
            self.send_error(400)

def verify(client, result, seen, actual):
    require(result["client"]==client and len(result["rows"])==len(seen)==6,"incomplete SDK capture")
    for index,(row,wire) in enumerate(zip(result["rows"],seen,strict=True)):
        require(all(row.get(k)==wire[k] for k in ("status","method","path","trace")),"SDK observation differs from peer")
        kind,step,_=DIRECT_STEPS[index]
        require(row["kind"]==kind and wire["path"]=="/v1"+ENDPOINTS[kind] and
                row["trace"]=="q4t-cpu-replay-"+client+"-"+str(index),"request order or trace differs")
        if step=="pressure":
            require(row.get("sdk_status")==503 and row.get("code")==kind+"_resource_exhausted" and
                    row.get("type")=="service_unavailable_error" and row.get("exception")=="InternalServerError",
                    "client lost service failure classification")
        else:
            expected={"chat":"42","asr":actual["asr_recovered"],"tts":actual["tts_wav_sha256"]}[kind]
            require(row.get("value")==expected and row["status"]==200,"SDK changed the successful business content")
    return [dict(r,response_sha256=w["response_sha256"]) for r,w in zip(result["rows"],seen,strict=True)]

def encode(value):
    return (json.dumps(value,ensure_ascii=False,indent=2)+"\n").encode()

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--area",required=True,type=Path)
    cli.add_argument("--profiles",required=True,type=Path)
    cli.add_argument("--audio",required=True,type=Path)
    cli.add_argument("--sdks",required=True,type=Path)
    cli.add_argument("--output",required=True,type=Path)
    cli.add_argument("--reuse",type=Path,help="Reuse fully checked SDK rows from an interrupted CPU replay")
    cfg=cli.parse_args()
    output=cfg.output
    output.mkdir(parents=True,mode=0o700,exist_ok=False)
    actual,sequence=replay_sources(cfg.area,cfg.profiles)
    clients=read(cfg.sdks)
    require(set(clients)=={"python-2.8.1","python-2.33.0","python-3.42.1","python-3.55.1","node-6.34.0","node-7.47.0"},
            "expected the six pinned official clients")
    audio=cfg.audio.read_bytes()
    require(0<len(audio)<1<<20 and hashlib.sha256(audio).hexdigest()==read(cfg.area/"http-03/accepted.json")["client"]["audio"],"changed ASR fixture")
    captures={}
    retained={}
    if cfg.reuse:
        partial=read(cfg.reuse/"partial.json")
        require(partial["sources"]["speech_pressure_matrix.py"]==hashlib.sha256((HERE/"speech_pressure_matrix.py").read_bytes()).hexdigest(),"source wire reader changed")
        for name in ("speech_pressure_replay.py","speech_pressure_replay_sdk.py"):
            require(partial["sources"][name]==hashlib.sha256((cfg.reuse/(name+".original")).read_bytes()).hexdigest(),"original test actor changed")
        retained=partial["completed"]
        require(set(retained)<=set(clients),"unknown retained client")
    for client,directory in clients.items():
        if client in retained:
            data=verified(cfg.reuse/(client+".json"),retained[client],65536)
            result=json.loads(data)
            expected=[dict(method="POST",path=i["path"],status=i["status"],trace="q4t-cpu-replay-"+client+"-"+str(n),response_sha256=i["sha"]) for n,i in enumerate(sequence)]
            require(verify(client,result,expected,actual)==result["rows"],"retained request differs from the original six source bodies")
            (output/(client+".json")).write_bytes(data)
            captures[client]=retained[client]
            continue
        lang,version=client.split("-",1)
        interpreter=Path(directory)
        program=HERE/("speech_pressure_replay_sdk."+("py" if lang=="python" else "mjs"))
        argv=[interpreter,"-IB",program] if lang=="python" else ["node",program,interpreter]
        with ThreadingHTTPServer(("127.0.0.1",0),Peer) as srv:
            srv.label,srv.audio,srv.sequence,srv.seen,srv.failures=client,audio,sequence,[],[]
            thread=threading.Thread(target=srv.serve_forever,daemon=True)
            thread.start()
            try:
                payload=dict(base="http://127.0.0.1:"+str(srv.server_port)+"/v1",audio=str(cfg.audio.resolve()),version=version)
                with (output/(client+".stderr")).open("xb") as err:
                    proc=subprocess.run(argv,input=encode(payload),cwd=HERE,stdout=subprocess.PIPE,stderr=err,
                         env={**os.environ,"CUDA_VISIBLE_DEVICES":"","NO_PROXY":"*"},timeout=45,check=True)
                require(not srv.failures and len(proc.stdout)<64<<10,"replay peer or SDK actor failed")
                rows=verify(client,json.loads(proc.stdout),srv.seen,actual)
            finally:
                srv.shutdown()
                thread.join(3)
        data=encode(dict(client=client,rows=rows))
        (output/(client+".json")).write_bytes(data)
        captures[client]=hashlib.sha256(data).hexdigest()
    receipt=dict(status="PASS_CPU_REPLAY_OF_REAL_NATIVE_RESPONSES",captures=captures,actual_device_sdk="python-2.8.1",
       source_model_starts=1,new_model_starts=0,new_device_requests=0,replay_http_requests=36,distinct_response_bodies=len({q["sha"] for q in sequence}),
       per_client_requests=6,typed_503_responses=12,independent_chats=12,asr_decodes=6,wav_decodes=6,
       reused_client_rows=retained,original_partial_receipt=hashlib.sha256((cfg.reuse/"partial.json").read_bytes()).hexdigest() if cfg.reuse else None,
       status_note="The loopback peer supplies 200 on success, 503 on refusal and synthetic request IDs. All response bodies are the measured primary bytes.",
       original_profile_suite=hashlib.sha256(cfg.profiles.read_bytes()).hexdigest(),lease=actual["receipts"]["lease"],
       source_wires={row["path"]+" "+str(i):row["sha"] for i,row in enumerate(sequence)},
       actors={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (Path(__file__),HERE/"speech_pressure_replay_sdk.py",HERE/"speech_pressure_replay_sdk.mjs",HERE/"speech_pressure_matrix.py")})
    (output/"result.json").write_bytes(encode(receipt))
    print("Six installed SDKs consumed 36 replay exchanges; 12 typed errors and 6 recovered WAVs.")
if __name__=="__main__":main()
