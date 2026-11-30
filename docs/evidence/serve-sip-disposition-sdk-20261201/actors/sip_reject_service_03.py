"""Exercise the real SIP peer and native HTTP entry with both SDK call families."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import csv
import os
import re
import secrets
import socket
import ssl
import time

from tools.serve_audit.sdk_business_evidence import Catalog, CLIENTS, EVIDENCE
from tools.serve_live import sip_reject_acceptance
from tools.serve_live.test_sip_trunk import Peer
from tools.serve_recovery import journal, quota_control, usage_control
from tools.serve_service.package import require, save
from sip_reject_sdk import check, run_client


class Stage(sip_reject_acceptance.Stage):
    carrier_calls = 12
    subscriber_handles_reject = False
    limits = dict(starts=1, ingress_starts=1, calls=12, sdk_requests=36, chats=1, controls=2000, seconds=420)

    def model_command(self):
        return super().model_command() + ["--object-store-dir", str(self.out/"objects")]

    def start(self):
        super().start()
        channel = usage_control.Channel(quota_control.address(os.environ["Q4T_SERVICE_ID"], 1))
        try:
            channel.request("usage_restore")
            for _ in range(300):
                if channel.step(self.model.pid, journal.process_start(self.model.pid))["applied"]:
                    return
                time.sleep(.02)
            raise TimeoutError("Per-client accounting restoration")
        finally:
            channel.close()

    def incoming(self, token):
        messages = [self.receive(), self.receive()]
        events = {m["event"]["type"]: m for m in messages}
        require(set(events) == {"live.transport.incoming", "realtime.call.incoming"},
                "Both verified webhook deliveries are required")
        live = events["live.transport.incoming"]["event"]
        realtime = events["realtime.call.incoming"]["event"]
        require(live["id"] != realtime["id"] and live["data"]["type"] == "sip"
                and realtime["data"]["sip_headers"] == live["data"]["sip_headers"],
                "Webhook correlation differs")
        parties = [h["value"] for h in live["data"]["sip_headers"] if h["name"].lower() == "call-id"]
        require(parties == [token + "@peer.test"], "Carrier transaction differs from both webhook notifications")
        ids = {"live":live["data"]["session_id"], "realtime":realtime["data"]["call_id"]}
        require(re.fullmatch(r"live_[A-Za-z0-9_-]{8,128}",ids["live"])
                and re.fullmatch(r"rtc_[A-Za-z0-9_-]{8,128}",ids["realtime"]), "Missing independent public handles")
        notices = [{"type":name, "id":m["event"]["id"], "sha256":m["digest"]} for name,m in events.items()]
        return ids, notices

    def business(self):
        require(self.dual and len(self.plan["sdks"])==len(CLIENTS) and set(self.plan["sdks"])==set(CLIENTS),
                "Incorrect SDK or webhook families")
        modes = {}
        with (EVIDENCE / "serve-sdk-method-matrix-20261127/methods.csv").open(newline="") as table:
            for row in csv.DictReader(table):
                if row["path"] in ("/live/sessions/{session_id}/reject", "/realtime/calls/{call_id}/reject"):
                    modes[row["path"].split("/")[1]] = row
        catalog = Catalog.published()
        before = self.health(0)
        self.snapshot("before")
        ctx = ssl.create_default_context(cafile=self.ca[0])
        ctx.load_cert_chain(*self.carrier)
        port = self.plan["sip_port"]
        tokens = dict(owner=self.keys["alpha"],peer=self.keys["beta"])
        base = f"https://127.0.0.1:{self.plan['public_port']}/v1"
        traces, handles, notices_seen, cases = set(), set(), set(), []
        for sdk, runtime in self.plan["sdks"].items():
            for family in ("live", "realtime"):
                transaction = secrets.token_hex(12)
                self.budget("calls")
                with ExitStack() as group:
                    sock = group.enter_context(socket.create_connection(("127.0.0.1",port),timeout=12))
                    secure = group.enter_context(ctx.wrap_socket(sock,server_hostname="server.test"))
                    peer = Peer(secure, f"127.0.0.1:{port}")
                    group.callback(peer.reader.close)
                    peer.send("INVITE",transaction)
                    tag = peer.response(180,"INVITE",transaction)
                    ids, notices = self.incoming(transaction)
                    require(not handles.intersection(ids.values()), "A previous physical call was reused")
                    handles.update(ids.values())
                    require(not notices_seen.intersection(n["id"] for n in notices), "Repeated webhook")
                    notices_seen.update(n["id"] for n in notices)
                    mode = modes[family][sdk]
                    self.budget("sdk_requests",3)
                    with ThreadPoolExecutor(max_workers=1) as io:
                        active = io.submit(run_client, runtime, sdk, family, ids[family], base,
                                           self.plan["tls"]["certificate"], tokens, mode)
                        require(peer.response(486, "INVITE", transaction) == tag,
                                "Carrier received a different final response")
                        require(not active.done(), "Owner completed before the carrier ACK")
                        peer.send("ACK", transaction, to_tag=tag)
                        actor = active.result(timeout=32)
                    bound = check(actor,sdk,family,ids[family],mode,catalog)
                    require(not traces.intersection(bound),"Repeated HTTP response")
                    traces.update(bound)
                case = dict(carrier=["INVITE",180,486,"ACK"],transaction=transaction,handles=ids,
                            notifications=notices,sdk=actor)
                cases.append(case)
                save(self.out/(sdk+"-"+family+".json"),case)
                self.same_model()
        after = self.health(24)
        self.core("chat-after-sdk-dispositions")
        self.snapshot("final-drained")
        require(len(cases)==12 and len(handles)==len(notices_seen)==24 and len(traces)==36,
                "SIP carrier, SDK or subscriber accounting differs")
        save(self.out/"calls.json",dict(before=before,after=after,cases=cases,chat="42"))
