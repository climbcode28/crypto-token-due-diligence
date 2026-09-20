"""Offline user-level intake, CLI, browser-budget and delivery workflows."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from report_support import AS_OF, NOW, m, r, make_run, partial


class WorkflowTests(unittest.TestCase):
    def test_native_btc_and_sol_use_no_contract_collection(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(m, "provider_preflight", side_effect=AssertionError("unnecessary provider call")), patch("socket.socket.connect", side_effect=AssertionError("offline only")):
            for variant in ("btc", "sol"):
                path = Path(tmp)/variant; source, ids = make_run(path, variant)
                with m.Run(path, clock=lambda: NOW) as run:
                    a = m.lookup(run.evidence["assets"], source["assessments"][0]["asset_id"])
                    self.assertEqual(a["kind"], "native"); self.assertEqual(a["deployments"], [])
                    self.assertEqual(run.state["reservations"], [])
                    self.assertEqual(r.deliver(run, source)["status"], "ok")

    def test_cli_stdin_render_and_invalid_json_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"run"; source, _ = make_run(path)
            cmd = [sys.executable, str(Path(r.__file__)), "render", "-", "--run", str(path), "--as-of", AS_OF]
            result = subprocess.run(cmd, input=m.encoded(source), capture_output=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            self.assertEqual(result.returncode, 0, result.stdout); self.assertEqual(result.stderr, b"")
            invalid = subprocess.run(cmd, input=b'{"x":1,"x":2}', capture_output=True)
            self.assertEqual(invalid.returncode, 1); self.assertNotIn(b"Traceback", invalid.stderr)

    def test_production_cannot_backdate_render_to_refresh_old_quotes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"run"; source, _ = make_run(path)
            intake = m.read_file(path/"intake.json"); intake["constraints"]["synthetic"] = False
            m.atomic(path,"intake.json",intake)
            state=m.read_file(path/"session.json");state["intake_sha256"]=m.digest(m.encoded(intake));m.atomic(path,"session.json",state)
            result = subprocess.run([sys.executable,str(Path(r.__file__)),"render","-","--run",str(path),"--as-of",AS_OF], input=m.encoded(source),capture_output=True)
            self.assertEqual(result.returncode,1);self.assertFalse((path/"report.md").exists())

    def test_host_reservation_persists_and_cannot_refill(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"run";m.init_run(path,{"request":"Research BTC","targets":[{"input":"BTC"}],"limits":{"host_tool_operations":1}},NOW)
            request={"source_id":"project","operation":"open","url":"https://project.invalid/docs","fact_id":"project-fact"}
            with m.Run(path,clock=lambda:NOW) as run: first=r.reserve_host(run,request)
            self.assertEqual(first["status"],"ok")
            with m.Run(path,clock=lambda:NOW) as run:
                self.assertEqual(r.reserve_host(run,{**request,"fact_id":"another"})["reason_code"],"budget_stop")
                self.assertEqual(run.remaining()["helper_attempts"],60)
                self.assertEqual(len(run.state["attempts"]),1)

    def test_cutoff_stops_browser_dispatch_without_extending_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"run";m.init_run(path,{"request":"Research BTC","targets":[{"input":"BTC"}]},NOW)
            with m.Run(path,clock=lambda:NOW+480) as run:
                result=r.reserve_host(run,{"source_id":"project","operation":"open","url":"https://project.invalid/docs","fact_id":"identity"})
                self.assertEqual(result["reason_code"],"budget_stop");self.assertEqual(run.state["attempts"],[])

    def test_record_failed_host_read_retains_attempt_and_enforces_retry_after(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"run";m.init_run(path,{"request":"Research BTC","targets":[{"input":"BTC"}]},NOW)
            req={"source_id":"x","operation":"open","url":"https://x.invalid/example","fact_id":"sentiment"}
            with m.Run(path,clock=lambda:NOW) as run:
                attempt=r.reserve_host(run,req)["attempt_id"]
                cap={"id":"cap-failed","source_id":"x","url":req["url"],"retrieved_at":AS_OF,"outcome":"failed","transport":"host_tool","excerpt":None,"upstream_ids":[],"metadata":{},"attempt_id":attempt,"failure_code":"rate_limited"}
                r.record(run,{"captures":[cap],"evidence":[m.gap("Access was rate limited.","rate_limited",captures=["cap-failed"])]})
                self.assertEqual(r.reserve_host(run,{**req,"retry":True})["reason_code"],"rate_limited")
            with m.Run(path,clock=lambda:NOW+61) as run:
                self.assertEqual(r.reserve_host(run,{**req,"retry":True})["status"],"ok")
                self.assertEqual(len(run.state["attempts"]),2)

    def test_record_cannot_invent_host_read_or_overwrite_existing_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"run";source,ids=make_run(path)
            with m.Run(path,clock=lambda:NOW) as run:
                before=m.encoded(run.evidence)
                cap={"id":"new","source_id":"x","url":"https://x.invalid/","retrieved_at":AS_OF,"outcome":"usable","transport":"host_tool","excerpt":"text","upstream_ids":[],"metadata":{},"attempt_id":"missing"}
                with self.assertRaises(m.Invalid):r.record(run,{"captures":[cap],"evidence":[]})
                self.assertEqual(m.encoded(run.evidence),before)

    def test_intake_full_request_urls_and_budget_incompatible_gap_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"run";source,ids=make_run(path)
            with m.Run(path,clock=lambda:NOW) as run:
                r.deliver(run,partial(source,ids))
                self.assertEqual(run.intake["requested_urls"][0]["url"],"https://project.invalid/docs")
                self.assertIn("value capture and downside",run.intake["request"])
            self.assertIn("budget_incompatible",(path/"evidence.md").read_text())

    def test_import_and_full_offline_workflow_have_no_network_side_effects(self):
        with tempfile.TemporaryDirectory() as tmp, patch("socket.getaddrinfo",side_effect=AssertionError("DNS forbidden")), patch("socket.socket.connect",side_effect=AssertionError("connect forbidden")):
            path=Path(tmp)/"run";source,_=make_run(path)
            with m.Run(path,clock=lambda:NOW) as run:r.deliver(run,source)

    def test_helper_then_host_shares_source_and_retry_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'run';m.init_run(path,{'request':'Research BTC','targets':[{'input':'BTC'}]},NOW)
            with m.Run(path,clock=lambda:NOW,sleeper=lambda _:None) as run:
                failed=lambda *_:{'body':b'{}','status':500,'headers':{},'truncated':False}
                for provider in ('coingecko','coinmarketcap'):
                    m.fetch(run,{'source_id':provider,'operation':'markets','parameters':{},'fact_id':'shared'},True,transport=failed)
                self.assertEqual(run.state['facts']['shared']['retries'],1)
                self.assertEqual(len(run.state['attempts']),3)
                with self.assertRaises(m.Invalid):r.reserve_host(run,{'source_id':'web-alternate','operation':'open','url':'https://market.invalid/','fact_id':'shared'})
                self.assertEqual(len(run.state['attempts']),3)

    def test_host_then_helper_shares_sources_and_does_not_retry_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'run';m.init_run(path,{'request':'Research BTC','targets':[{'input':'BTC'}]},NOW)
            with m.Run(path,clock=lambda:NOW,sleeper=lambda _:None) as run:
                req={'source_id':'web-primary','operation':'open','url':'https://market.invalid/','fact_id':'shared','fact_scope':{'operation':'markets','asset_ids':[]}}
                for n in range(2):
                    attempt=r.reserve_host(run,{**req,**({'retry':True} if n else {})})['attempt_id']
                    cap={'id':'failed-'+str(n),'source_id':'web-primary','url':req['url'],'retrieved_at':AS_OF,'outcome':'failed','transport':'host_tool','excerpt':None,'upstream_ids':[],'metadata':{},'attempt_id':attempt,'failure_code':'transport_error'}
                    r.record(run,{'captures':[cap],'evidence':[m.gap('Transport failed.','transport_error',captures=[cap['id']])]})
                failed=lambda *_:{'body':b'{}','status':500,'headers':{},'truncated':False}
                m.fetch(run,{'source_id':'coingecko','operation':'markets','parameters':{},'fact_id':'shared'},True,transport=failed)
                self.assertEqual(len(run.state['attempts']),3)
                result=m.fetch(run,{'source_id':'coinmarketcap','operation':'markets','parameters':{},'fact_id':'shared'},True,transport=failed)
                self.assertEqual(result['reason_code'],'budget_stop');self.assertEqual(len(run.state['attempts']),3)


if __name__ == "__main__":unittest.main()
