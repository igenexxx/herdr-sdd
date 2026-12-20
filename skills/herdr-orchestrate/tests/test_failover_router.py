"""Adversarial unit and CLI integration tests for failover_router.py and orch-guard failover."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
ORCH_GUARD_SCRIPT = SCRIPTS_DIR / "orch-guard.py"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "model-routing.json"


def _load_modules() -> tuple[Any, Any, Any, Any]:
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import event_log as el
    import failover_router as fr
    import model_router as mr

    spec = importlib.util.spec_from_file_location("orch_guard_fo", ORCH_GUARD_SCRIPT)
    assert spec and spec.loader
    og = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(og)
    return el, fr, mr, og


event_log, failover_router, model_router, orch_guard = _load_modules()


def _caps(
    kind: str,
    cfg: dict[str, Any],
    models: tuple[str, ...] = (),
    *,
    usable: bool = True,
    model_flag: str = "--model",
    effort_flag: str | None = "--effort",
    auto_approve: list[str] | None = None,
) -> dict[str, Any]:
    base = model_router.synthetic_capabilities(kind, cfg=cfg, available_models=models)
    base["usable"] = usable
    base["modelFlag"] = model_flag if usable else None
    base["effortFlag"] = effort_flag if usable else None
    base["autoApproveFlags"] = list(auto_approve or []) if usable else []
    if not usable:
        base["discoveredModels"] = []
        base["classifiedTiers"] = {t: [] for t in cfg["validModelTiers"]}
    return base


class FailoverRouterTest(unittest.TestCase):
    def test_config_default_fallback_kinds_optional_and_validated(self) -> None:
        cfg = model_router.load_routing_config(CONFIG_PATH)
        self.assertEqual(cfg["defaultFallbackKinds"], [])

        # Backward compatibility: config without defaultFallbackKinds still loads cleanly
        with tempfile.TemporaryDirectory() as tmp:
            compat_cfg = dict(cfg)
            compat_cfg.pop("defaultFallbackKinds", None)
            compat_path = Path(tmp) / "compat.json"
            compat_path.write_text(json.dumps(compat_cfg), encoding="utf-8")
            loaded = model_router.load_routing_config(compat_path)
            self.assertNotIn("defaultFallbackKinds", loaded)

            # Invalid defaultFallbackKinds fails closed
            for bad_val in ("copilot", [123], {"a": "b"}):
                bad_cfg = {**cfg, "defaultFallbackKinds": bad_val}
                bad_path = Path(tmp) / "bad.json"
                bad_path.write_text(json.dumps(bad_cfg), encoding="utf-8")
                with self.subTest(bad_val=bad_val), self.assertRaises(model_router.ModelRoutingConfigError):
                    model_router.load_routing_config(bad_path)

    def test_hydrate_preserves_slice3_fields_and_probes_union_of_primary_and_fallbacks(self) -> None:
        probed_kinds: list[str] = []

        def recording_probe(kind: str) -> tuple[str, ...]:
            probed_kinds.append(kind)
            return {
                "agy": ("gemini-pro-orchestrator", "gemini-4-carbon-high"),
                "copilot": ("gpt-5", "auto"),
                "claude": ("opus", "sonnet", "haiku"),
                "opencode": ("anthropic/claude-sonnet-4-5",),
            }.get(kind, ())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan_path = root / "plan.json"
            state_path = root / ".orchestrator" / "state.json"
            plan_path.write_text(
                json.dumps({
                    "schemaVersion": "1.0",
                    "changeSlug": "2026-12-20-slice-3",
                    "tier": "L",
                    "baseBranch": "main",
                    "defaultKind": "agy",
                    "budgetUsd": 25.0,
                    "fallbackKinds": ["copilot", "claude"],
                    "vcsMode": "jj",
                    "units": [
                        {
                            "id": "u01",
                            "title": "Back",
                            "role": "dev-back",
                            "mode": "write",
                            "dependsOn": [],
                            "ownedPaths": ["src/**"],
                            "readRoute": [],
                            "verifyCmds": ["true"],
                            "budgetUsd": 8.5,
                            "fallbackKinds": ["opencode", "copilot"],
                        },
                    ],
                }),
                encoding="utf-8",
            )
            res = orch_guard.hydrate_state(plan_path, state_path, probe_fn=recording_probe)
            self.assertTrue(res["ok"])
            # Must probe union of primary + unit + plan fallback kinds without duplicates
            self.assertEqual(probed_kinds, ["agy", "opencode", "copilot", "claude"])

            st = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st["budgetUsd"], 25.0)
            self.assertEqual(st["fallbackKinds"], ["copilot", "claude"])
            self.assertEqual(st["vcsMode"], "jj")
            self.assertEqual(st["blockedKinds"], [])
            self.assertNotIn("sandboxProfile", st)
            self.assertEqual(st["units"][0]["budgetUsd"], 8.5)
            self.assertEqual(st["units"][0]["fallbackKinds"], ["opencode", "copilot"])
            self.assertNotIn("sandboxProfile", st["units"][0])
            self.assertFalse(st["units"][0]["failoverExhausted"])

    def test_precedence_foreign_pin_clear_unusable_and_all_models_blocked_triggers(self) -> None:
        cfg = {**model_router.load_routing_config(CONFIG_PATH), "defaultFallbackKinds": ["claude", "copilot"]}
        caps = {
            "agy": _caps("agy", cfg, ("gemini-4-carbon-high",), auto_approve=["--yolo"]),
            "opencode": _caps("opencode", cfg, (), usable=False),
            "copilot": _caps("copilot", cfg, ("gpt-5", "auto"), auto_approve=["--allow-all", "--no-ask-user"]),
            "claude": _caps("claude", cfg, ("opus", "sonnet", "haiku"), auto_approve=["--dangerously-skip-permissions"]),
        }

        # 1) Precedence unit > plan > config, skipping unusable opencode -> picks copilot (NOT claude)
        #    Foreign pinned kind & model MUST be cleared and NEVER leaked into copilot launchFlags!
        pinned_unit = {
            "id": "u01", "role": "arch", "kind": "agy", "kindPinned": True,
            "model": "gemini-4-carbon-high", "modelPinned": True,
            "fallbackKinds": ["opencode", "copilot"],
        }
        resolved, ev = failover_router.resolve_unit_with_failover(
            pinned_unit, cfg=cfg, default_kind="agy", capabilities_by_kind=caps,
            blocked_kinds=frozenset({"agy"}), plan_fallback_kinds=["claude"],
        )
        self.assertEqual(resolved["kind"], "copilot")
        self.assertFalse(resolved["kindPinned"])
        self.assertFalse(resolved["modelPinned"])
        self.assertEqual(resolved["model"], "gpt-5")
        self.assertNotIn("gemini-4-carbon-high", resolved["launchFlags"])
        self.assertEqual(resolved["autoApproveFlags"], ["--allow-all", "--no-ask-user"])
        self.assertEqual(resolved["failoverFromKind"], "agy")
        self.assertFalse(resolved["failoverExhausted"])
        self.assertIsNotNone(ev)
        self.assertEqual(ev["fromKind"], "agy")
        self.assertEqual(ev["toKind"], "copilot")
        self.assertEqual(ev["reason"], "blocked_kind")

        # 2) Unusable primary harness triggers automatic failover even with empty blocked_kinds
        unusable_unit = {"id": "u02", "role": "dev-back", "kind": "opencode", "kindPinned": True}
        r_unusable, ev_u = failover_router.resolve_unit_with_failover(
            unusable_unit, cfg=cfg, default_kind="agy", capabilities_by_kind=caps,
            plan_fallback_kinds=["claude"],
        )
        self.assertEqual(r_unusable["kind"], "claude")
        self.assertEqual(r_unusable["failoverFromKind"], "opencode")
        self.assertFalse(r_unusable["failoverExhausted"])
        self.assertEqual(ev_u["reason"], "unusable_harness")

        # 3) All models blocked on primary kind triggers failover to fallback with unblocked model
        r_blocked_models, ev_bm = failover_router.resolve_unit_with_failover(
            pinned_unit, cfg=cfg, default_kind="agy", capabilities_by_kind=caps,
            blocked_models=frozenset({"gemini-4-carbon-high"}), plan_fallback_kinds=["claude"],
        )
        self.assertEqual(r_blocked_models["kind"], "copilot")
        self.assertEqual(r_blocked_models["model"], "gpt-5")
        self.assertEqual(r_blocked_models["failoverFromKind"], "agy")
        self.assertEqual(ev_bm["reason"], "no_unblocked_model")

        # 4) Fallback candidate whose own models are ALL blocked is skipped cleanly to next fallback
        r_skip_bm, _ = failover_router.resolve_unit_with_failover(
            pinned_unit, cfg=cfg, default_kind="agy", capabilities_by_kind=caps,
            blocked_kinds=frozenset({"agy"}), blocked_models=frozenset({"gpt-5", "auto"}),
            plan_fallback_kinds=["claude"],
        )
        self.assertEqual(r_skip_bm["kind"], "claude")
        self.assertEqual(r_skip_bm["model"], "opus")

    def test_cumulative_blocked_kinds_multihop_exhaustion_and_no_duplicate_events(self) -> None:
        def fake_probe(kind: str) -> tuple[str, ...]:
            return {
                "agy": ("gemini-4-carbon-high", "gemini-pro-orchestrator"),
                "copilot": ("gpt-5", "auto"),
                "claude": ("opus", "sonnet", "haiku"),
            }.get(kind, ())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan_path = root / "plan.json"
            state_path = root / ".orchestrator" / "state.json"
            events_path = state_path.parent / "events.jsonl"
            plan_path.write_text(
                json.dumps({
                    "schemaVersion": "1.0",
                    "changeSlug": "2026-12-20-failover",
                    "tier": "M",
                    "baseBranch": "main",
                    "defaultKind": "agy",
                    "fallbackKinds": ["copilot", "claude"],
                    "units": [
                        {"id": "u00", "title": "Done", "role": "dev-back", "mode": "write", "dependsOn": [], "ownedPaths": ["a/**"], "readRoute": [], "verifyCmds": ["true"]},
                        {"id": "u01", "title": "Active", "role": "dev-back", "mode": "write", "dependsOn": [], "ownedPaths": ["b/**"], "readRoute": [], "verifyCmds": ["true"], "kind": "agy", "model": "gemini-4-carbon-high"},
                    ],
                }),
                encoding="utf-8",
            )
            orch_guard.hydrate_state(plan_path, state_path, probe_fn=fake_probe)
            # Mark u00 as merged — bulk failover must leave completed unit untouched
            event_log.record_event(state_path, event_type="unit.merged", unit_id="u00", unit_patch={"status": "merged"})

            # Hop 1: block agy -> u01 switches agy -> copilot, emits 1 unit.failover event
            r1 = orch_guard.resolve_models_in_state(state_path, blocked_kinds=["agy"], probe_fn=fake_probe)
            self.assertEqual(r1["blockedKinds"], ["agy"])
            u00_1, u01_1 = r1["units"][0], r1["units"][1]
            self.assertEqual(u00_1["kind"], "agy")
            self.assertEqual(u01_1["kind"], "copilot")
            self.assertEqual(u01_1["failoverFromKind"], "agy")
            self.assertFalse(u01_1["failoverExhausted"])
            self.assertEqual(u01_1["model"], "gpt-5")

            # Follow-up resolve without --blocked-kind retains blockedKinds=["agy"] and emits NO duplicate unit.failover
            r1b = orch_guard.resolve_models_in_state(state_path, unit_id="u01", escalate=True, probe_fn=fake_probe)
            self.assertEqual(r1b["blockedKinds"], ["agy"])
            self.assertEqual(r1b["units"][1]["kind"], "copilot")
            failover_evs_1 = [e for e in event_log.read_events(events_path) if e["type"] == "unit.failover"]
            self.assertEqual(len(failover_evs_1), 1)

            # Hop 2: block copilot -> cumulative ["agy", "copilot"], switches copilot -> claude
            r2 = orch_guard.resolve_models_in_state(state_path, blocked_kinds=["copilot"], probe_fn=fake_probe)
            self.assertEqual(r2["blockedKinds"], ["agy", "copilot"])
            self.assertEqual(r2["units"][1]["kind"], "claude")
            self.assertEqual(r2["units"][1]["failoverFromKind"], "copilot")
            self.assertFalse(r2["units"][1]["failoverExhausted"])

            # Hop 3: block claude -> cumulative ["agy", "copilot", "claude"], exhausted!
            r3 = orch_guard.resolve_models_in_state(state_path, blocked_kinds=["claude"], probe_fn=fake_probe)
            self.assertEqual(r3["blockedKinds"], ["agy", "copilot", "claude"])
            self.assertTrue(r3["units"][1]["failoverExhausted"])
            self.assertIsNone(r3["units"][1]["model"])
            self.assertEqual(r3["units"][1]["launchFlags"], [])
            self.assertEqual(r3["units"][1]["autoApproveFlags"], [])

            # Total unit.failover events == 2 (agy->copilot, copilot->claude), seqs strictly contiguous, rebuild lossless
            all_evs = event_log.read_events(events_path)
            self.assertEqual([e["seq"] for e in all_evs], list(range(1, len(all_evs) + 1)))
            fo_evs = [e for e in all_evs if e["type"] == "unit.failover"]
            self.assertEqual([(e["payload"]["fromKind"], e["payload"]["toKind"]) for e in fo_evs], [("agy", "copilot"), ("copilot", "claude")])

            saved_state = json.loads(state_path.read_text(encoding="utf-8"))
            state_path.unlink()
            orch_guard.rebuild_state(state_path, events_path)
            self.assertEqual(json.loads(state_path.read_text(encoding="utf-8")), saved_state)

    def test_cli_resolve_models_and_hydrate_with_blocked_kind_no_deadlock(self) -> None:
        cfg = model_router.load_routing_config(CONFIG_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir(mode=0o700)
            state_path = orch_dir / "state.json"
            plan_path = root / "plan.json"
            plan_path.write_text(
                json.dumps({
                    "schemaVersion": "1.0",
                    "changeSlug": "2026-12-20-cli-fo",
                    "tier": "M",
                    "baseBranch": "main",
                    "defaultKind": "agy",
                    "fallbackKinds": ["copilot", "claude"],
                    "units": [
                        {"id": "u01", "title": "Core", "role": "dev-back", "mode": "write", "dependsOn": [], "ownedPaths": ["src/**"], "readRoute": [], "verifyCmds": ["true"]},
                    ],
                }),
                encoding="utf-8",
            )
            # Pre-seed fresh harness-capabilities cache so CLI runs deterministically offline
            (orch_dir / "harness-capabilities.json").write_text(
                json.dumps({
                    "schemaVersion": cfg["schemaVersion"],
                    "probedAtEpoch": time.time(),
                    "harnesses": {
                        "agy": _caps("agy", cfg, ("gemini-pro-orchestrator",)),
                        "copilot": _caps("copilot", cfg, ("gpt-5", "auto"), auto_approve=["--allow-all"]),
                        "claude": _caps("claude", cfg, ("opus", "sonnet", "haiku"), auto_approve=["--dangerously-skip-permissions"]),
                    },
                }),
                encoding="utf-8",
            )

            h_proc = subprocess.run(
                [sys.executable, str(ORCH_GUARD_SCRIPT), "hydrate", "--plan", str(plan_path), "--state", str(state_path)],
                capture_output=True, text=True, timeout=10, check=False,
            )
            self.assertEqual(h_proc.returncode, 0, h_proc.stderr)

            r_proc = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "resolve-models",
                    "--state", str(state_path), "--blocked-kind", "agy",
                ],
                capture_output=True, text=True, timeout=10, check=False,
            )
            self.assertEqual(r_proc.returncode, 0, r_proc.stdout + r_proc.stderr)
            out = json.loads(r_proc.stdout)
            self.assertTrue(out["ok"])
            self.assertEqual(out["blockedKinds"], ["agy"])
            self.assertEqual(out["units"][0]["kind"], "copilot")
            self.assertEqual(out["units"][0]["failoverFromKind"], "agy")
            self.assertFalse(out["units"][0]["failoverExhausted"])

            events = event_log.read_events(orch_dir / "events.jsonl")
            self.assertEqual([e["type"] for e in events], ["state.hydrate", "unit.failover", "models.resolve"])
            self.assertEqual([e["seq"] for e in events], [1, 2, 3])

    def test_hydrate_falls_back_to_config_default_fallback_kinds_when_plan_omits_it(self) -> None:
        base_cfg = model_router.load_routing_config(CONFIG_PATH)

        def fake_probe(kind: str) -> tuple[str, ...]:
            return {
                "agy": ("gemini-pro-orchestrator",),
                "copilot": ("gpt-5", "auto"),
                "claude": ("opus", "sonnet", "haiku"),
                "opencode": ("anthropic/claude-sonnet-4-5",),
            }.get(kind, ())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            custom_cfg_path = root / "model-routing.json"
            custom_cfg_path.write_text(
                json.dumps({**base_cfg, "defaultFallbackKinds": ["copilot", "claude"]}),
                encoding="utf-8",
            )
            plan_omitted = root / "plan-omitted.json"
            plan_omitted.write_text(
                json.dumps({
                    "schemaVersion": "1.0",
                    "changeSlug": "2026-12-20-m04",
                    "tier": "M",
                    "baseBranch": "main",
                    "defaultKind": "agy",
                    "units": [
                        {"id": "u01", "title": "Core", "role": "dev-back", "mode": "write", "dependsOn": [], "ownedPaths": ["src/**"], "readRoute": [], "verifyCmds": ["true"]},
                    ],
                }),
                encoding="utf-8",
            )

            # 1) Fresh state + plan omitting fallbackKinds -> exposes cfg defaultFallbackKinds in state.json
            state_path = root / ".orchestrator" / "state.json"
            res = orch_guard.hydrate_state(plan_omitted, state_path, config_path=custom_cfg_path, probe_fn=fake_probe)
            self.assertTrue(res["ok"])
            st = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st["fallbackKinds"], ["copilot", "claude"])

            # 2) Existing state.json fallbackKinds takes precedence over config defaults when plan omits it
            event_log.record_event(state_path, event_type="state.patch", state_patch={"fallbackKinds": ["opencode"]})
            orch_guard.hydrate_state(plan_omitted, state_path, config_path=custom_cfg_path, probe_fn=fake_probe)
            self.assertEqual(json.loads(state_path.read_text(encoding="utf-8"))["fallbackKinds"], ["opencode"])

            # 3) Explicit empty fallbackKinds in plan.json overrides config defaults cleanly
            plan_explicit_empty = root / "plan-empty.json"
            plan_explicit_empty.write_text(
                json.dumps({**json.loads(plan_omitted.read_text(encoding="utf-8")), "fallbackKinds": []}),
                encoding="utf-8",
            )
            orch_guard.hydrate_state(plan_explicit_empty, state_path, config_path=custom_cfg_path, probe_fn=fake_probe)
            self.assertEqual(json.loads(state_path.read_text(encoding="utf-8"))["fallbackKinds"], [])

            # 4) resolve_models=False (cfg is None) with omitted fallbackKinds does not crash
            state_no_resolve = root / ".orchestrator2" / "state.json"
            orch_guard.hydrate_state(plan_omitted, state_no_resolve, resolve_models=False)
            self.assertEqual(json.loads(state_no_resolve.read_text(encoding="utf-8"))["fallbackKinds"], [])


if __name__ == "__main__":
    unittest.main()
