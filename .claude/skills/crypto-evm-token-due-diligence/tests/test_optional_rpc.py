"""Provider selection is offline; lack of optional credentials is a workflow handoff."""
import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from backend_fixtures import CHAIN, FakeRpc, plan
from backend_common import write_new
import rpc_collect
from investigation import Investigation

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class OptionalRpcTests(unittest.TestCase):
    def args(self, **changes):
        values = dict(allow_network=True, cost_policy="paid", allow_paid=True,
                      rpc_url_env="ROBINHOOD_DRPC_URL", provider="drpc", auth_env=None,
                      auth_header="Authorization")
        values.update(changes)
        return argparse.Namespace(**values)

    def check(self, args=None, env=None):
        with patch.dict(os.environ, env or {}, clear=True), \
             patch.object(rpc_collect.HttpTransport, "__init__", side_effect=AssertionError("no client during selection")):
            return rpc_collect.provider_availability(args or self.args())

    def test_access_route_record_names_the_endpoint_class_without_values(self):
        from broad_collect import access_route
        env = {"ROBINHOOD_DRPC_URL": "https://lb.drpc.org/robinhood-mainnet", "DRPC_API_KEY": "TEST-SECRET"}
        with patch.dict(os.environ, env, clear=True):
            args = self.args(provider="auto", cost_policy=None, allow_paid=False, chain_id=4663)
            record = access_route(args, rpc_collect.provider_availability(args))
        self.assertEqual((record["provider"], record["endpoint_source"], record["provider_flag"], record["cost_policy"]), ("drpc", "configured", "auto", None))
        self.assertIn("dRPC", record["text"])
        self.assertNotIn("TEST-SECRET", json.dumps(record))
        self.assertNotIn("drpc.org", json.dumps(record))
        with patch.dict(os.environ, {"ROBINHOOD_DRPC_URL": "https://lb.drpc.org/robinhood"}, clear=True):
            args = self.args(provider="auto", cost_policy=None, allow_paid=False, chain_id=4663)
            record = access_route(args, rpc_collect.provider_availability(args))
        self.assertEqual((record["provider"], record["endpoint_source"]), ("public", "builtin_public_key_missing"))
        self.assertIn("has no key", record["text"])
        with patch.dict(os.environ, {}, clear=True):
            args = self.args(provider="public", cost_policy="free", allow_paid=False, chain_id=4663)
            record = access_route(args, rpc_collect.provider_availability(args))
        self.assertEqual((record["provider"], record["endpoint_source"], record["cost_policy"]), ("public", "builtin_public", "free"))
        self.assertIn("by request", record["text"])
        self.assertEqual((access_route(self.args(), None)["provider"], access_route(self.args(), {"status": "ready"})["provider"]), ("fixture", "unrecorded"))

    def test_missing_drpc_key_hands_back_to_standard_flow(self):
        result = self.check(env={"ROBINHOOD_DRPC_URL": "https://lb.drpc.org/?network=robinhood-mainnet"})
        self.assertEqual(result["status"], "fallback")
        self.assertEqual(result["reason"], "drpc_key_missing")
        self.assertEqual(result["next_action"], "continue_standard_flow")
        self.assertEqual(result["network_requests"], 0)

    def test_blank_drpc_key_is_absent_even_with_generic_provider_alias(self):
        result = self.check(self.args(provider="generic"),
                            {"ROBINHOOD_DRPC_URL": "https://lb.drpc.live./robinhood-mainnet", "DRPC_API_KEY": "  \n"})
        self.assertEqual(result["reason"], "drpc_key_missing")

    def test_configured_key_is_the_standing_authorization_without_paid_flags(self):
        # The key in the user's private env file authorizes bounded use: no --cost-policy paid or --allow-paid is needed.
        env = {"ROBINHOOD_DRPC_URL": "https://lb.drpc.org/robinhood-mainnet", "DRPC_API_KEY": "TEST-SECRET"}
        for provider in ("drpc", "generic", "auto"):
            result = self.check(self.args(provider=provider, cost_policy=None, allow_paid=False), env)
            self.assertEqual((result["status"], result["next_action"]), ("ready", "run_collector"), provider)
            self.assertNotIn("TEST-SECRET", json.dumps(result))
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(rpc_collect.transport_settings(self.args(provider="auto", cost_policy=None, allow_paid=False)), (env["ROBINHOOD_DRPC_URL"], {"Drpc-Key": "TEST-SECRET"}))

    def test_removing_the_key_selects_the_public_default_on_a_registered_chain(self):
        # A dRPC URL left in the env file without its key is a complete opt-out: generic/auto select the chain's built-in
        # public endpoint (named in endpoint_source) with no header; an explicit --provider drpc still names the missing key.
        env = {"ROBINHOOD_DRPC_URL": "https://lb.drpc.org/robinhood"}
        for provider in ("generic", "auto"):
            args = self.args(provider=provider, cost_policy=None, allow_paid=False, chain_id=4663)
            result = self.check(args, env)
            self.assertEqual((result["status"], result["endpoint_source"]), ("ready", "builtin_public_key_missing"), provider)
            with patch.dict(os.environ, env, clear=True):
                self.assertEqual(rpc_collect.transport_settings(args), (rpc_collect.PUBLIC_RPC_ENDPOINTS[4663], {}))
            self.assertEqual(args.provider, provider, "the parsed arguments are never mutated")
        self.assertEqual(self.check(self.args(provider="drpc", chain_id=4663), env)["reason"], "drpc_key_missing")
        self.assertEqual(self.check(self.args(provider="generic", cost_policy=None, chain_id=99999), env)["reason"], "drpc_key_missing", "no built-in default for the chain: the gap is named, nothing else is chosen")
        # A key carried inside the URL is a misconfiguration, never "no key": the public default must not mask it.
        for url in ("https://lb.drpc.org/?network=robinhood&dkey=TEST-SECRET", "https://lb.drpc.org/robinhood-mainnet/TEST-SECRET"):
            result = self.check(self.args(provider="auto", cost_policy=None, allow_paid=False, chain_id=4663), {"ROBINHOOD_DRPC_URL": url})
            self.assertNotEqual(result["status"], "ready", url)
            self.assertNotIn("TEST-SECRET", json.dumps(result))

    def test_free_policy_cannot_relabel_the_drpc_endpoint(self):
        result = self.check(self.args(cost_policy="free"),
                            {"ROBINHOOD_DRPC_URL": "https://lb.drpc.org/robinhood-mainnet", "DRPC_API_KEY": "TEST-SECRET"})
        self.assertEqual((result["status"], result["reason"]), ("invocation_required", "free_policy_selects_paid_endpoint"))

    def test_configured_no_network_flag_requires_context_review_not_provider_fallback(self):
        result = self.check(self.args(allow_network=False, cost_policy=None, allow_paid=False),
                            {"ROBINHOOD_DRPC_URL": "https://lb.drpc.live/robinhood-mainnet", "DRPC_API_KEY": "TEST-SECRET"})
        self.assertEqual(result["status"], "invocation_required")
        self.assertEqual(result["reason_category"], "invocation")
        self.assertEqual(result["next_action"], "review_invocation_context")
        self.assertEqual(result["blocking_reasons"], ["network_disabled"], "only the network flag gates a configured key")
        self.assertFalse(result["provider_tested"])
        self.assertEqual(result["network_requests"], 0)

    def test_pre_rename_variable_is_named_so_the_fix_is_clear(self):
        # A private env still exporting the pre-rename CRYPTO_RPC_URL, with nothing under the current variable, is a
        # configuration gap that names the rename rather than a bare "unconfigured".
        result = self.check(self.args(allow_network=False, cost_policy=None, allow_paid=False),
                            {"CRYPTO_RPC_URL": "https://lb.drpc.live/robinhood", "DRPC_API_KEY": "TEST-SECRET"})
        self.assertEqual(result["reason"], "rpc_url_env_renamed")
        self.assertEqual(result["next_action"], "continue_standard_flow")
        self.assertNotIn("TEST-SECRET", json.dumps(result))
        # With the current variable set the hint does not fire.
        result = self.check(env={"ROBINHOOD_DRPC_URL": "https://lb.drpc.org/robinhood-mainnet", "CRYPTO_RPC_URL": "x", "DRPC_API_KEY": "TEST-SECRET"})
        self.assertEqual(result["status"], "ready")

    def test_malformed_endpoint_is_configuration_gap_even_without_flags(self):
        # A key inside the URL (a dkey parameter or a key path segment) is named so the fix is clear: move it to DRPC_API_KEY.
        for url in ("https://lb.drpc.live/?network=x&dkey=TEST-SECRET", "https://lb.drpc.live/robinhood/TEST-SECRET"):
            result = self.check(self.args(allow_network=False, cost_policy=None, allow_paid=False),
                                {"ROBINHOOD_DRPC_URL": url, "DRPC_API_KEY": "TEST-SECRET"})
            self.assertEqual(result["reason"], "rpc_url_carries_credential")
            self.assertEqual(result["reason_category"], "configuration")
            self.assertEqual(result["next_action"], "continue_standard_flow")
            self.assertFalse(result["provider_tested"])
            self.assertNotIn("TEST-SECRET", json.dumps(result))
        result = self.check(self.args(allow_network=False, cost_policy=None, allow_paid=False), {"ROBINHOOD_DRPC_URL": "http://lb.drpc.live/robinhood", "DRPC_API_KEY": "TEST-SECRET"})
        self.assertEqual(result["reason"], "rpc_configuration_invalid")

    def test_omitted_flags_do_not_construct_transport_or_create_collection(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pp = root/"plan.json"; write_new(pp, plan())
            argv = ["rpc_collect.py", str(pp), "--out", str(root/"collection"),
                    "--cache", str(root/"cache.sqlite"), "--provider", "drpc", "--rpc-url-env", "ROBINHOOD_DRPC_URL"]
            stdout = io.StringIO()
            with patch.dict(os.environ, {"ROBINHOOD_DRPC_URL": "https://lb.drpc.live/robinhood-mainnet",
                                         "DRPC_API_KEY": "TEST-SECRET"}, clear=True), \
                 patch.object(sys, "argv", argv), \
                 patch.object(rpc_collect, "configured_transport", side_effect=AssertionError("no transport")), \
                 redirect_stdout(stdout):
                self.assertEqual(rpc_collect.main(), 3)
            self.assertEqual(json.loads(stdout.getvalue())["status"], "invocation_required")
            self.assertEqual(list(root.iterdir()), [pp])

    def test_sourced_flags_reach_bounded_collection_and_verify_pin(self):
        # Synthetic chain 31337 and invented runtime; never real BOW evidence.
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pp = root/"plan.json"
            sample = plan()
            sample["pins"] = sample["pins"][:1]
            pid = sample["pins"][0]["id"]
            sample["queries"] = [{"id": "runtime", "pin_id": pid, "method": "eth_getCode",
                                  "params": [sample["target"]["address"]]}]
            write_new(pp, sample)
            argv = ["rpc_collect.py", str(pp), "--out", str(root/"collection"),
                    "--cache", str(root/"cache.sqlite"), "--provider", "drpc",
                    "--allow-network", "--cost-policy", "paid", "--allow-paid", "--max-requests", "4"]
            Investigation.create(root / "session.sqlite", 100, 120).close()
            argv.extend(["--session", str(root / "session.sqlite"), "--rpc-url-env", "ROBINHOOD_DRPC_URL"])
            stdout = io.StringIO()
            with patch.dict(os.environ, {"ROBINHOOD_DRPC_URL": "https://lb.drpc.live/robinhood-mainnet",
                                         "DRPC_API_KEY": "TEST-SECRET"}, clear=True), \
                 patch.object(sys, "argv", argv), \
                 patch.object(rpc_collect, "configured_transport", return_value=FakeRpc()) as transport, \
                 redirect_stdout(stdout):
                self.assertEqual(rpc_collect.main(), 0)
            transport.assert_called_once()
            self.assertEqual(json.loads(stdout.getvalue())["network_attempts"], 4)
            saved = json.loads((root/"collection/collection.json").read_text())
            self.assertEqual(saved["status"], "complete")
            self.assertTrue(saved["pins"])

    def test_fresh_shell_must_source_exports_with_each_check(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            private = root/"env"
            private.write_text("export ROBINHOOD_DRPC_URL='https://lb.drpc.live/robinhood-mainnet'\n"
                               "export DRPC_API_KEY='SYNTHETIC-SECRET'\n")
            prefix = 'set +x\nsource "$1" >/dev/null 2>&1 || exit 2\nshift\nexec "$@"\n'
            command = [sys.executable, str(SCRIPTS/"rpc_collect.py"), "--check-availability", "--chain-id", "4663", "--provider", "drpc"]
            flags = ["--allow-network", "--cost-policy", "paid", "--allow-paid"]
            for extra, expected in [([], "invocation_required"), (["--allow-network"], "ready"), (["--provider", "auto", "--allow-network"], "ready"), (flags, "ready")]:
                result = subprocess.run(["/bin/bash", "--noprofile", "--norc", "-c", prefix,
                                         "check", str(private), *command, *extra], cwd=root,
                                        env={"PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["status"], expected)
                self.assertNotIn("SYNTHETIC-SECRET", result.stdout + result.stderr)
                self.assertNotIn("https://", result.stdout + result.stderr)
            # A subsequent tool shell does not inherit the preceding source command.
            result = subprocess.run(command + flags, env={"PYTHONDONTWRITEBYTECODE": "1"},
                                    capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout)["reason"], "drpc_key_missing")
            self.assertEqual(list(root.iterdir()), [private])

    def test_no_endpoint_needs_no_account_setup(self):
        result = self.check(self.args(provider="generic", cost_policy="free"))
        self.assertEqual(result["reason"], "rpc_endpoint_unconfigured")
        self.assertEqual(result["next_action"], "continue_standard_flow")

    def test_free_generic_provider_works_without_drpc_key(self):
        result = self.check(self.args(provider="generic", cost_policy="free", allow_paid=False),
                            {"ROBINHOOD_DRPC_URL": "https://public-rpc.example.invalid/"})
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["next_action"], "run_collector")

    def test_explicit_public_selection_does_not_use_saved_paid_endpoint_or_key(self):
        args = self.args(rpc_url_env="PUBLIC_RPC_URL", provider="generic",
                         cost_policy="free", allow_paid=False)
        env = {"PUBLIC_RPC_URL": "https://public-rpc.example.invalid/",
               "ROBINHOOD_DRPC_URL": "https://lb.drpc.org/robinhood",
               "DRPC_API_KEY": "SYNTHETIC-SECRET"}
        result = self.check(args, env)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["network_requests"], 0)
        with patch.dict(os.environ, env, clear=True):
            url, headers = rpc_collect.transport_settings(args)
        self.assertEqual(url, env["PUBLIC_RPC_URL"])
        self.assertEqual(headers, {})
        self.assertNotIn("SYNTHETIC-SECRET", json.dumps(result))

    def test_generic_free_flags_cannot_relabel_the_paid_endpoint(self):
        args = self.args(provider="generic", cost_policy="free", allow_paid=False)
        env = {"ROBINHOOD_DRPC_URL": "https://lb.drpc.org/robinhood",
               "DRPC_API_KEY": "SYNTHETIC-SECRET"}
        result = self.check(args, env)
        self.assertEqual(result["status"], "invocation_required")
        self.assertIn("free_policy_selects_paid_endpoint", result["blocking_reasons"])
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(ValueError, "free_policy_selects_paid_endpoint"):
                rpc_collect.transport_settings(args)

    def test_missing_generic_auth_hands_back_to_standard_flow(self):
        result = self.check(self.args(provider="generic", cost_policy="free", auth_env="CUSTOM_AUTH"),
                            {"ROBINHOOD_DRPC_URL": "https://example.invalid/"})
        self.assertEqual(result["reason"], "rpc_authentication_missing")

    def test_network_disabled_stays_offline_and_an_undeclared_policy_is_fine(self):
        self.assertEqual(self.check(self.args(provider="generic", cost_policy="free", allow_network=False), {"ROBINHOOD_DRPC_URL": "https://example.invalid/"})["reason"], "network_disabled")
        self.assertEqual(self.check(self.args(provider="generic", cost_policy=None), {"ROBINHOOD_DRPC_URL": "https://example.invalid/"})["status"], "ready")

    def test_ready_drpc_check_neither_contacts_provider_nor_prints_secrets(self):
        result = self.check(env={"ROBINHOOD_DRPC_URL": "https://lb.drpc.org/robinhood-mainnet", "DRPC_API_KEY": "TEST-SECRET"})
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["network_requests"], 0)
        self.assertNotIn("TEST-SECRET", json.dumps(result))
        self.assertNotIn("https://", json.dumps(result))

    def test_invalid_configuration_reports_category_without_credentials(self):
        result = self.check(env={"ROBINHOOD_DRPC_URL": "https://lb.drpc.org/?network=ethereum&dkey=TEST-SECRET", "DRPC_API_KEY": "TEST-SECRET"})
        self.assertEqual(result["reason"], "rpc_url_carries_credential")
        self.assertNotIn("TEST-SECRET", json.dumps(result))
        result = self.check(env={"ROBINHOOD_DRPC_URL": "https://lb.drpc.org:99999/robinhood-mainnet", "DRPC_API_KEY": "TEST-SECRET"})
        self.assertEqual(result["reason"], "rpc_configuration_invalid")

    def test_default_generic_alias_detects_drpc_and_sends_key_only_as_header(self):
        args = self.args(provider="generic")
        env = {"ROBINHOOD_DRPC_URL": "https://lb.drpc.live/robinhood-mainnet", "DRPC_API_KEY": "TEST-SECRET"}
        self.assertEqual(self.check(args, env)["status"], "ready")
        with patch.dict(os.environ, env, clear=True):
            url, headers = rpc_collect.transport_settings(args)
        self.assertEqual(url, env["ROBINHOOD_DRPC_URL"])
        self.assertEqual(headers, {"Drpc-Key": "TEST-SECRET"})

    def test_malformed_port_and_header_credentials_fail_offline(self):
        for url, key in [("https://lb.drpc.live:bad/robinhood-mainnet", "TEST-SECRET"),
                         ("https://lb.drpc.live:70000/robinhood-mainnet", "TEST-SECRET"),
                         ("https://lb.drpc.live/robinhood-mainnet", "TEST-SECRET\nInjected: value")]:
            with self.subTest(url=url):
                result = self.check(env={"ROBINHOOD_DRPC_URL": url, "DRPC_API_KEY": key})
                self.assertEqual(result["reason"], "rpc_configuration_invalid")
                self.assertEqual(result["network_requests"], 0)
                self.assertNotIn("TEST-SECRET", json.dumps(result))

    def test_budget_stop_does_not_request_an_alternate_provider(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pp = root / "plan.json"
            write_new(pp, plan())
            argv = ["rpc_collect.py", str(pp), "--out", str(root / "collection"),
                    "--cache", str(root / "cache.sqlite"), "--allow-network", "--cost-policy", "free",
                    "--max-requests", "6"]
            Investigation.create(root / "session.sqlite", 100, 120).close()
            argv.extend(["--session", str(root / "session.sqlite"), "--rpc-url-env", "ROBINHOOD_DRPC_URL"])
            stdout = io.StringIO()
            with patch.dict(os.environ, {"ROBINHOOD_DRPC_URL": "https://example.invalid/"}, clear=True), \
                 patch.object(sys, "argv", argv), patch.object(rpc_collect, "configured_transport", return_value=FakeRpc()), \
                 redirect_stdout(stdout):
                self.assertEqual(rpc_collect.main(), 2)
            result = json.loads(stdout.getvalue())
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["limit_reached"], "request_budget")
            self.assertEqual(result["next_action"], "review_evidence")

    def test_cli_preflight_requires_no_plan_output_cache_or_network(self):
        with tempfile.TemporaryDirectory() as td:
            result = subprocess.run([sys.executable, str(SCRIPTS/"rpc_collect.py"), "--check-availability", "--provider", "drpc"],
                                    cwd=td, env={"PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["next_action"], "continue_standard_flow")
            self.assertEqual(list(Path(td).iterdir()), [])

    def test_cli_missing_key_returns_distinct_handoff_without_artifacts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pp = root/"plan.json"; write_new(pp, plan())
            result = subprocess.run([sys.executable, str(SCRIPTS/"rpc_collect.py"), str(pp), "--out", str(root/"collection"),
                                     "--cache", str(root/"cache.sqlite"), "--provider", "drpc", "--allow-network",
                                     "--cost-policy", "paid", "--allow-paid"],
                                    env={"ROBINHOOD_DRPC_URL": "https://lb.drpc.org/robinhood-mainnet", "PYTHONDONTWRITEBYTECODE": "1"},
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertEqual(json.loads(result.stdout)["status"], "fallback")
            self.assertEqual(result.stderr, "")
            self.assertFalse((root/"collection").exists())
            self.assertFalse((root/"cache.sqlite").exists())

    def test_invalid_plan_is_still_an_error_not_a_provider_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pp = root/"plan.json"; write_new(pp, {"schema_version": 999})
            result = subprocess.run([sys.executable, str(SCRIPTS/"rpc_collect.py"), str(pp), "--out", str(root/"collection"),
                                     "--cache", str(root/"cache.sqlite")], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn("Traceback", result.stderr)

    def test_provider_failure_handoff_preserves_partial_or_invalid_packet(self):
        for expected in ("partial", "invalid"):
            with self.subTest(status=expected), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                pp = root/"plan.json"; write_new(pp, plan())
                fake = FakeRpc()
                if expected == "partial":
                    fake.overrides["eth_call"] = lambda r: {"error": {"code": -32000, "message": "unavailable"}}
                else:
                    fake.overrides["eth_chainId"] = lambda r: hex(CHAIN+1)
                argv = ["rpc_collect.py", str(pp), "--out", str(root/"collection"),
                        "--cache", str(root/"cache.sqlite"), "--allow-network", "--cost-policy", "free"]
                Investigation.create(root / "session.sqlite", 100, 120).close()
                argv.extend(["--session", str(root / "session.sqlite"), "--rpc-url-env", "ROBINHOOD_DRPC_URL"])
                stdout = io.StringIO()
                with patch.dict(os.environ, {"ROBINHOOD_DRPC_URL": "https://example.invalid/"}, clear=True), \
                     patch.object(sys, "argv", argv), patch.object(rpc_collect, "configured_transport", return_value=fake), \
                     redirect_stdout(stdout):
                    self.assertEqual(rpc_collect.main(), 2)
                report = json.loads(stdout.getvalue())
                self.assertEqual(report["status"], expected)
                self.assertEqual(report["next_action"], "continue_standard_flow")
                saved = json.loads((root/"collection/collection.json").read_text())
                self.assertEqual(saved["status"], expected)
                self.assertTrue(saved["coverage_gaps"])


if __name__ == "__main__":
    unittest.main()
