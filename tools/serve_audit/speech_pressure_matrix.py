"""Build the SDK recovery matrix from the measured HTTP response bytes."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import wave

DIRECT_STEPS = (
    ("asr", "pressure", "limited"), ("chat", "asr_pressure", "chat"),
    ("asr", "restored", "recovered"), ("tts", "pressure", "tts-limited"),
    ("chat", "tts_pressure", "tts-chat"), ("tts", "restored", "tts-recovered"),
)
MANAGED_STEPS = (
    ("asr", "pressure", "asr-limited"), ("chat", "asr_pressure", "asr-chat-under-pressure"),
    ("asr", "restored", "asr-normal"), ("tts", "pressure", "tts-limited"),
    ("chat", "tts_pressure", "tts-chat-under-pressure"), ("tts", "restored", "tts-normal"),
)
FALLBACK_STEPS = (
    ("asr", "gateway_fallback", "asr-normal"), ("tts", "gateway_fallback", "tts-normal"),
    ("chat", "gateway_fallback", "independent-chat"),
)
ENDPOINTS = {"asr": "/audio/transcriptions", "tts": "/audio/speech", "chat": "/chat/completions"}
COLUMNS = ("sdk", "transport", "role", "step", "method", "path", "status", "result", "sdk_exception",
           "response_sha256", "lease_sha256")

def require(ok, message):
    if not ok:
        raise ValueError(message)

def read(path):
    return json.loads(path.read_bytes())

def digest(data):
    return hashlib.sha256(data).hexdigest()

def verified(path, expected, limit):
    require(0 < path.stat().st_size <= limit, "response size outside the measured bounds")
    data = path.read_bytes()
    require(digest(data) == expected, "source digest changed: " + path.name)
    return data

def outcome(kind, failed, wire, transcript, rate, frames):
    if failed:
        error = json.loads(wire)["error"]
        require(kind in ("asr","tts") and error == dict(message=kind.upper()+" weight upload headroom unavailable",
                type="service_unavailable_error",code=kind+"_resource_exhausted",param=None), "unrecognized resource error")
        return error["code"]
    if kind == "tts":
        with wave.open(io.BytesIO(wire), "rb") as wav:
            require((wav.getnchannels(),wav.getsampwidth(),wav.getframerate(),wav.getnframes())==(1,2,rate,frames),
                    "waveform format or frame count changed")
            pcm=wav.readframes(frames)
            require(len(pcm)==frames*2 and any(pcm), "missing speech PCM")
        return "wav %d Hz %d frames"%(rate,frames)
    obj=json.loads(wire)
    if kind == "asr":
        require(bool(transcript) and obj["text"]==transcript, "transcript differs")
        return transcript
    require(obj.get("object")=="chat.completion" and len(obj["choices"])==1, "invalid Chat result")
    choice=obj["choices"][0]
    require(choice["finish_reason"]=="stop" and choice["message"]["content"].strip()=="42", "Chat did not complete")
    return "42"

def row(transport, role, step, kind, wire, lease, reference, sdk_exception=""):
    failed=step=="pressure"
    result=outcome(kind,failed,wire,reference["asr_recovered"],reference["tts_pcm_rate"],reference["tts_pcm_frames"])
    status = 503 if failed else 200
    if transport == "native_tls" and not failed and kind != "tts":
        # These two earlier SDK actors saved the successful parsed body and the
        # response bytes. Only their error path retained the full HTTP status.
        status = "2xx"
    return dict(sdk="python-2.8.1",transport=transport,role=role,step=step,method="POST",
                path=ENDPOINTS[kind],status=status,result=result,sdk_exception=sdk_exception,
                response_sha256=digest(wire),lease_sha256=lease)

def direct(case, role, source):
    claim=source["capacities"][role]
    accepted=json.loads(verified(case/"accepted.json",claim["receipts"]["verified"],1<<20))
    ledger=json.loads(verified(case/"client/result.json",accepted["client_sha256"],1<<20))
    lease=claim["receipts"]["lease"]
    require(read(case/"lease/exit.json")["status"]=="COMPLETED" and digest((case/"lease/exit.json").read_bytes())==lease==accepted["lease_sha256"],
            "direct SDK lease differs")
    require(ledger==accepted["client"] and ledger["sdk"]=="2.8.1" and ledger["same_process"] and ledger["core_ready_during_failure"],
            "SDK version or process guarantee differs")
    require(ledger["mtp_enabled"]==(role=="primary") and ledger["model_starts"]==1 and ledger["request_count"]==6,
            "capacity or request count differs")
    require(ledger["resource_status"]==ledger["tts"]["resource_status"]==503 and ledger["exit"]==0 and not ledger["listeners"],
            "direct runtime status or cleanup differs")
    rows=[]
    for kind,step,label in DIRECT_STEPS:
        wire=verified(case/"client"/(label+".wire"),ledger["captures"][label+".wire"],4<<20)
        rows.append(row("native_tls",role,step,kind,wire,lease,claim))
    require(rows[-1]["response_sha256"]==claim["tts_wav_sha256"],"recorded waveform changed")
    return rows

def supervised(case, business, reference):
    proof=read(business)
    require(proof["status"]=="VERIFIED_MANAGED_SPEECH_PRESSURE_AND_NATIVE_ROLLBACK" and
            proof["registered_revision"]==682 and proof["same_guardian"] and proof["fallback_consumed"] and proof["zero_kernel_oom_kills"],
            "missing actual native fallback")
    hashes=proof["input_and_output_sha256"]
    lease=proof["lease"]
    require(lease==hashes["lease/exit.json"] and json.loads(verified(case/"lease/exit.json",lease,1<<20))["status"]=="COMPLETED",
            "managed SDK lease differs")
    rows=[]
    ids=set()
    for role,sequence in (("primary",MANAGED_STEPS),("fallback",FALLBACK_STEPS)):
        d=case/(role+"-speech")
        audio=proof["roles"][role]["speech"]["tts"]["result"]["audio"]
        require(audio["rate"]==24000 and audio["channels"]==1 and audio["width"]==2 and audio["frames"]>0,
                "uncorroborated managed waveform")
        observed_reference=dict(reference,tts_pcm_rate=audio["rate"],tts_pcm_frames=audio["frames"])
        real=json.loads(verified(case/(role+"-sdk.json"),hashes[role+"-sdk.json"],2<<20))
        journal=[json.loads(line) for line in verified(d/"requests.jsonl",hashes[role+"/requests.jsonl"],2<<20).splitlines()]
        require(journal==real["requests"] and len(journal)==len(sequence), "SDK request journal differs")
        for request,(kind,step,label) in zip(journal,sequence,strict=True):
            trace=request["request_id"]
            require(isinstance(trace,str) and trace.strip() and trace not in ids and request["kind"]==kind and
                    request["endpoint"]==ENDPOINTS[kind], "unbound or duplicated SDK request")
            ids.add(trace)
            capture=read(d/(label+".json"))
            require(all(capture[k]==value for k,value in request.items()) and capture["method"]=="POST" and capture["version"]=="2.8.1",
                    "SDK actor response differs from journal")
            wire=verified(d/(label+".wire"),hashes[role+"/"+label+".wire"],4<<20)
            require(digest(wire)==request["sha256"] and len(wire)==request["bytes"], "managed response differs")
            exception=capture["result"].get("sdk_exception","")
            require(exception==("InternalServerError" if step=="pressure" else ""), "SDK exception differs")
            observed=row("managed_loopback",role,step,kind,wire,lease,observed_reference,exception)
            require(observed["status"]==request["status"], "SDK HTTP status differs")
            rows.append(observed)
    require(len(ids)==proof["distinct_request_ids"]==proof["sdk_requests"]==9, "incomplete managed calls")
    return rows

def table(rows):
    output=io.StringIO(newline="")
    writer=csv.DictWriter(output,fieldnames=COLUMNS,lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()

def assemble(area, profiles, managed=None):
    source=read(profiles)
    require(source["status"]=="PASS_PRIMARY_AND_LIGHT_SPEECH_UPLOAD_RECOVERY" and source["successful_sdk_calls"]==12,
            "missing measured capacity calls")
    rows=direct(area/"http-03","primary",source)+direct(area/"http-02","light",source)
    if managed is not None:
        case=read(managed)["run_directory"]
        require(Path(case).name==case and case.startswith("switch-"), "unknown managed directory")
        rows.extend(supervised(area/case,managed,source["capacities"]["primary"]))
    return table(rows)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("area",type=Path)
    parser.add_argument("profiles",type=Path)
    parser.add_argument("--managed",type=Path)
    args=parser.parse_args()
    print(assemble(args.area,args.profiles,args.managed),end="")
