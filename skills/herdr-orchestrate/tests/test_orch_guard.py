"""Unit tests for herdr-orchestrate scripts/orch-guard.py."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
import sys

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "orch-guard.py"
sys.path.insert(0, str(SCRIPT_PATH.parent))
import harness_probe
import model_router
_SPEC = importlib.util.spec_from_file_location("orch_guard", SCRIPT_PATH)
assert _SPEC and _SPEC.loader
orch_guard = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(orch_guard)


def _git(cwd: Path, *args: str) -> None:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr}")


class OrchGuardTest(unittest.TestCase):
    def test_hydrate_and_idempotent_resume_unlocks_downstream_units(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan_path = root / "plan.json"
            state_path = root / ".orchestrator" / "state.json"
            plan_path.write_text(
                json.dumps({
                    "schemaVersion": "1.0",
                    "changeSlug": "2026-12-16-oauth",
                    "tier": "M",
                    "baseBranch": "main",
                    "immutablePaths": ["context/changes/2026-12-16-oauth/spec.md"],
                    "units": [
                        {"id": "u01", "title": "Core", "role": "dev-back", "mode": "write", "dependsOn": [], "ownedPaths": ["src/a.ts"], "readRoute": ["context/index.md"], "verifyCmds": ["npm test"]},
                        {"id": "u02", "title": "API", "role": "dev-back", "mode": "write", "dependsOn": ["u01"], "ownedPaths": ["src/b.ts"], "readRoute": ["context/index.md"], "verifyCmds": ["npm test"]},
                    ],
                }),
                encoding="utf-8",
            )
            r1 = orch_guard.hydrate_state(plan_path, state_path, probe_fn=lambda _: ())
            self.assertEqual(r1["readyUnits"], ["u01"])

            # Simulate u01 merged + existing HUD metadata preserved on re-hydrate
            st = json.loads(state_path.read_text(encoding="utf-8"))
            st["hud"] = {"sessionDir": "/tmp/hud", "status": "active"}
            st["units"][0]["status"] = "merged"
            state_path.write_text(json.dumps(st), encoding="utf-8")

            r2 = orch_guard.hydrate_state(plan_path, state_path, probe_fn=lambda _: ())
            self.assertEqual(r2["readyUnits"], ["u02"])
            st2 = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st2["hud"]["sessionDir"], "/tmp/hud")
            self.assertEqual(st2["units"][0]["status"], "merged")

    def test_verify_branch_enforces_rebase_immutables_scope_and_anti_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            wt = root / "wt-u01"
            repo.mkdir()
            _git(repo, "init", "-b", "main")
            _git(repo, "config", "user.email", "dev@example.com")
            _git(repo, "config", "user.name", "Dev")

            (repo / "src" / "auth").mkdir(parents=True)
            (repo / "src" / "auth" / "core.ts").write_text("export const a = 1;\n", encoding="utf-8")
            (repo / "src" / "auth" / "core.test.ts").write_text("it('works', () => {});\n", encoding="utf-8")
            (repo / "src" / "other.ts").write_text("export const b = 1;\n", encoding="utf-8")
            change_dir = repo / "context" / "changes" / "2026-12-16-oauth"
            change_dir.mkdir(parents=True)
            (change_dir / "spec.md").write_text("### ADDED\n- Auth\n", encoding="utf-8")
            plan_path = change_dir / "plan.json"
            plan_path.write_text(
                json.dumps({
                    "schemaVersion": "1.0",
                    "changeSlug": "2026-12-16-oauth",
                    "tier": "M",
                    "baseBranch": "main",
                    "immutablePaths": ["context/changes/2026-12-16-oauth/spec.md"],
                    "units": [
                        {"id": "u01", "title": "Auth", "role": "dev-back", "mode": "write", "dependsOn": [], "ownedPaths": ["src/auth/**"], "readRoute": ["context/changes/2026-12-16-oauth/spec.md"], "verifyCmds": ["true"]},
                    ],
                }),
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")
            _git(repo, "worktree", "add", str(wt), "-b", "feat/u01", "main")

            # Valid in-scope edit passes
            (wt / "src" / "auth" / "core.ts").write_text("export const a = 2;\n", encoding="utf-8")
            _git(wt, "commit", "-am", "u01 change")
            ok_res = orch_guard.verify_branch(base="main", worktree=wt, plan_path=plan_path, unit_id="u01")
            self.assertTrue(ok_res["ok"], ok_res)

            # Advance main -> REBASE_REQUIRED
            (repo / "README.md").write_text("hello\n", encoding="utf-8")
            _git(repo, "add", "README.md")
            _git(repo, "commit", "-m", "main moved")
            stale_res = orch_guard.verify_branch(base="main", worktree=wt, plan_path=plan_path, unit_id="u01")
            self.assertIn("REBASE_REQUIRED", {v["code"] for v in stale_res["violations"]})

            # Rebase onto main + trigger IMMUTABLE_MODIFIED, OUT_OF_SCOPE_EDIT, TEST_SKIP_INJECTED
            _git(wt, "rebase", "main")
            (wt / "context" / "changes" / "2026-12-16-oauth" / "spec.md").write_text("tampered\n", encoding="utf-8")
            (wt / "src" / "other.ts").write_text("export const b = 99;\n", encoding="utf-8")
            (wt / "src" / "auth" / "core.test.ts").write_text("it.skip('works', () => {});\n", encoding="utf-8")
            _git(wt, "commit", "-am", "bad edits")

            bad_res = orch_guard.verify_branch(base="main", worktree=wt, plan_path=plan_path, unit_id="u01")
            codes = {v["code"] for v in bad_res["violations"]}
            self.assertFalse(bad_res["ok"])
            self.assertEqual(codes, {"IMMUTABLE_MODIFIED", "OUT_OF_SCOPE_EDIT", "TEST_SKIP_INJECTED"})

            # Authorized docs:context / docs:fold unit may edit immutablePaths when scoped to context/**
            docs_wt = root / "wt-docs"
            _git(repo, "worktree", "add", str(docs_wt), "-b", "docs/enrich", "main")
            plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
            plan_data["units"].append({
                "id": "u99", "title": "Enrich context", "role": "docs", "mode": "write",
                "dependsOn": [], "ownedPaths": ["context/**"], "allowImmutableEdits": True,
                "readRoute": ["context/changes/2026-12-16-oauth/spec.md"], "verifyCmds": ["true"],
            })
            plan_path.write_text(json.dumps(plan_data), encoding="utf-8")
            (docs_wt / "context" / "changes" / "2026-12-16-oauth" / "spec.md").write_text("### ADDED\n- Auth + PKCE\n", encoding="utf-8")
            _git(docs_wt, "commit", "-am", "enrich spec")
            docs_ok = orch_guard.verify_branch(base="main", worktree=docs_wt, plan_path=plan_path, unit_id="u99")
            self.assertTrue(docs_ok["ok"], docs_ok)
            # Even with allow_immutable=True, editing src/other.ts outside ownedPaths still fails
            (docs_wt / "src" / "other.ts").write_text("export const b = 2;\n", encoding="utf-8")
            _git(docs_wt, "commit", "-am", "sneaky edit")
            docs_bad = orch_guard.verify_branch(base="main", worktree=docs_wt, plan_path=plan_path, unit_id="u99", allow_immutable=True)
            self.assertEqual({v["code"] for v in docs_bad["violations"]}, {"OUT_OF_SCOPE_EDIT"})

    def test_handoff_increments_lead_shift_and_writes_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / "state.json"
            out_path = root / "handoff.md"
            dec_path = root / "decisions.md"
            state_path.write_text(
                json.dumps({
                    "changeSlug": "2026-12-16-oauth",
                    "tier": "L",
                    "baseBranch": "main",
                    "leadShift": 1,
                    "units": [
                        {"id": "u01", "role": "dev-back", "status": "merged", "dependsOn": []},
                        {"id": "u02", "role": "qa", "status": "pending", "dependsOn": ["u01"]},
                    ],
                }),
                encoding="utf-8",
            )
            dec_path.write_text("- D1: Use PKCE S256\n", encoding="utf-8")
            res = orch_guard.write_handoff(state_path, out_path, dec_path, note="Wave 1 complete")
            self.assertEqual(res["leadShift"], 2)
            self.assertEqual(res["readyUnits"], ["u02"])
            content = out_path.read_text(encoding="utf-8")
            self.assertIn("Shift #2", content)
            self.assertIn("Wave 1 complete", content)
            self.assertIn("D1: Use PKCE S256", content)

    def test_model_routing_agy_probe_filters_and_omits_effort_suffix(self) -> None:
        cfg = model_router.load_routing_config()
        # Only hydrogen models available (free-tier simulation)
        free_avail = ("gemini-4-hydrogen-high", "gemini-4-hydrogen-medium")
        sec = model_router.resolve_unit_model(
            {"id": "u01", "role": "sec"}, cfg=cfg, default_kind="agy", available_models=free_avail,
        )
        self.assertEqual(sec["modelTier"], "frontier")
        self.assertEqual(sec["model"], "gemini-4-hydrogen-high")
        # Suffixed -high omits redundant --effort
        self.assertEqual(sec["launchFlags"], ["--model", "gemini-4-hydrogen-high"])
        self.assertEqual(sec["subagentPolicy"]["browser"], "flash")

        # Paired orchestrator model without level suffix keeps --effort high
        paired_avail = ("gemini-pro-orchestrator", "gemini-4-hydrogen-high")
        dev = model_router.resolve_unit_model(
            {"id": "u02", "role": "dev-back"}, cfg=cfg, default_kind="agy", available_models=paired_avail,
        )
        self.assertEqual(dev["model"], "gemini-pro-orchestrator")
        self.assertEqual(dev["launchFlags"], ["--model", "gemini-pro-orchestrator", "--effort", "high"])

    def test_model_routing_claude_flags_escalation_and_blocked_reroute(self) -> None:
        cfg = model_router.load_routing_config()
        claude_models = ("opus", "sonnet", "haiku")
        arch = model_router.resolve_unit_model(
            {"id": "u01", "role": "arch"}, cfg=cfg, default_kind="claude", available_models=claude_models,
        )
        self.assertEqual(arch["launchFlags"], ["--model", "opus", "--effort", "high", "--fallback-model", "sonnet"])

        # Blocked primary reroutes to next candidate in tier/lower tier
        rerouted = model_router.resolve_unit_model(
            {"id": "u01", "role": "arch"}, cfg=cfg, default_kind="claude",
            available_models=claude_models, blocked_models=frozenset({"opus"}),
        )
        self.assertEqual(rerouted["model"], "sonnet")
        self.assertIsNone(rerouted["fallbackModel"])

        # Retry escalation (attempts >= 1) and force_escalate via resolve_models_in_state
        agy_sample = (
            "gemini-4-hydrogen-medium", "gemini-4-neon-medium",
            "gemini-pro-orchestrator", "gemini-pro-orchestrator-neon", "gemini-4-carbon-high",
        )
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            state_path.write_text(json.dumps({"units": [{"id": "u01", "role": "scout", "attempts": 0}]}), encoding="utf-8")
            r0 = orch_guard.resolve_models_in_state(state_path, default_kind="agy", probe_fn=lambda _: agy_sample)
            self.assertEqual(r0["units"][0]["modelTier"], "fast")

            st = json.loads(state_path.read_text(encoding="utf-8"))
            st["units"][0]["attempts"] = 1
            state_path.write_text(json.dumps(st), encoding="utf-8")
            r1 = orch_guard.resolve_models_in_state(state_path, unit_id="u01", probe_fn=lambda _: agy_sample)
            self.assertEqual(r1["units"][0]["modelTier"], "balanced")

            # Explicit --escalate bumps balanced -> paired
            r2 = orch_guard.resolve_models_in_state(state_path, unit_id="u01", escalate=True, probe_fn=lambda _: agy_sample)
            self.assertEqual(r2["units"][0]["modelTier"], "paired")

            # Blocking chosen paired model reroutes cleanly
            blocked = r2["units"][0]["model"]
            r3 = orch_guard.resolve_models_in_state(
                state_path, unit_id="u01", blocked_models=frozenset({blocked}), probe_fn=lambda _: agy_sample,
            )
            self.assertNotEqual(r3["units"][0]["model"], blocked)

    def test_model_routing_config_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(model_router.ModelRoutingConfigError):
                model_router.load_routing_config(root / "missing.json")
            bad = root / "bad.json"
            bad.write_text('{"schemaVersion": "1.0"}', encoding="utf-8")
            with self.assertRaises(model_router.ModelRoutingConfigError):
                model_router.load_routing_config(bad)

    def test_live_probe_discovers_unlisted_harness_and_clamps_effort(self) -> None:
        cfg = model_router.load_routing_config()
        fake_help = (
            "Usage: futurecli [OPTIONS]\nOptions:\n"
            "  -m, --model <id>         Select model\n"
            "  --thinking <lvl>         Thinking level (low|medium|high)\n"
            "  --fallback-model <id>    Fallback model\n"
            "  --allow-all              Approve all tools\n"
            "Commands:\n"
            "  models   List available models\n"
        )
        fake_models = "Fetching available models...\nquantum-9-mini\nquantum-9-ultra\n"

        def runner(cmd: list[str], _timeout: float) -> tuple[int, str, str]:
            if cmd == ["futurecli", "--help"]:
                return (0, fake_help, "")
            if cmd == ["futurecli", "models"]:
                return (0, fake_models, "")
            return (1, "", "unexpected")

        caps = harness_probe.probe_harness_capabilities("futurecli", cfg=cfg, runner_fn=runner)
        self.assertTrue(caps["usable"])
        self.assertEqual(caps["modelFlag"], "--model")
        self.assertEqual(caps["effortFlag"], "--thinking")
        self.assertEqual(caps["supportedEfforts"], ["low", "medium", "high"])
        self.assertEqual(caps["autoApproveFlags"], ["--allow-all"])

        unit = model_router.resolve_unit_model(
            {"id": "u01", "role": "arch", "effort": "xhigh"}, cfg=cfg, default_kind="futurecli", capabilities=caps,
        )
        self.assertEqual(unit["model"], "quantum-9-ultra")
        self.assertEqual(unit["effort"], "high")  # clamped from xhigh -> high
        self.assertEqual(unit["launchFlags"], ["--model", "quantum-9-ultra", "--thinking", "high", "--fallback-model", "quantum-9-mini"])
        self.assertEqual(unit["autoApproveFlags"], ["--allow-all"])

        fast = model_router.resolve_unit_model(
            {"id": "u02", "role": "scout"}, cfg=cfg, default_kind="futurecli", capabilities=caps,
        )
        self.assertEqual(fast["model"], "quantum-9-mini")

    def test_probe_parses_claude_aliases_and_ranks_opencode_versions(self) -> None:
        cfg = model_router.load_routing_config()
        claude_help = (
            "Usage: claude [options]\nOptions:\n"
            "  --model <model>   Use an alias for the latest model (e.g.\n"
            "                    'fable', 'opus', or 'sonnet') or a full name.\n"
            "  --effort <level>  Effort level (low, medium, high, xhigh, max)\n"
        )
        caps = harness_probe.probe_harness_capabilities("claude", cfg=cfg, runner_fn=lambda _c, _t: (0, claude_help, ""))
        self.assertEqual(set(caps["discoveredModels"]), {"fable", "opus", "sonnet", "haiku"})
        self.assertIn("fable", caps["classifiedTiers"]["frontier"])

        ranked = harness_probe.classify_and_rank_models(
            [
                "lmstudio/claude-opus-9-9",
                "opencode/deepseek-v4.1-flash-free",
                "azure/claude-opus-4-5",
                "azure/claude-opus-5-5",
                "google/gemini-embedding-2",
                "azure/claude-haiku-4-5",
                "azure/claude-haiku-5-5",
            ],
            cfg=cfg,
            kind="opencode",
        )
        self.assertEqual(ranked["frontier"][0], "azure/claude-opus-5-5")
        self.assertEqual(ranked["frontier"][-1], "lmstudio/claude-opus-9-9")
        self.assertEqual(ranked["fast"][0], "azure/claude-haiku-5-5")
        self.assertTrue(all("embedding" not in m for items in ranked.values() for m in items))

    def test_probe_handles_broken_shim_and_ttl_cache(self) -> None:
        cfg = model_router.load_routing_config()
        shim_err = "mise ERROR No version is set for shim: gemini\n"
        caps = harness_probe.probe_harness_capabilities("gemini", cfg=cfg, runner_fn=lambda _c, _t: (1, "", shim_err))
        self.assertFalse(caps["usable"])
        self.assertTrue(caps["warnings"])
        unit = model_router.resolve_unit_model({"id": "u01", "role": "dev"}, cfg=cfg, default_kind="gemini", capabilities=caps)
        self.assertEqual(unit["launchFlags"], [])
        self.assertEqual(unit["autoApproveFlags"], [])

        calls = [0]

        def counting_runner(_cmd: list[str], _t: float) -> tuple[int, str, str]:
            calls[0] += 1
            return (0, "Usage: demo\n  --model <m>\n  --yolo\n", "")

        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "harness-capabilities.json"
            harness_probe.load_or_probe_capabilities(["demo"], cfg=cfg, cache_path=cache, runner_fn=counting_runner, now=100.0)
            self.assertEqual(calls[0], 1)
            harness_probe.load_or_probe_capabilities(["demo"], cfg=cfg, cache_path=cache, runner_fn=counting_runner, now=200.0)
            self.assertEqual(calls[0], 1)  # cache hit
            harness_probe.load_or_probe_capabilities(["demo"], cfg=cfg, cache_path=cache, refresh=True, runner_fn=counting_runner, now=200.0)
            self.assertEqual(calls[0], 2)  # refreshed


if __name__ == "__main__":
    unittest.main()
