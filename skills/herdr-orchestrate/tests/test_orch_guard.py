"""Unit tests for herdr-orchestrate scripts (orch-guard, branch_guard, harness_probe, model_router)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
SCRIPT_PATH = SCRIPTS_DIR / "orch-guard.py"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "model-routing.json"


def _load_modules() -> tuple[Any, Any, Any, Any]:
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import branch_guard as bg
    import harness_probe as hp
    import model_router as mr

    spec = importlib.util.spec_from_file_location("orch_guard", SCRIPT_PATH)
    assert spec and spec.loader
    og = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(og)
    return bg, hp, mr, og


branch_guard, harness_probe, model_router, orch_guard = _load_modules()


def _git(cwd: Path, *args: str) -> None:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr}")


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")


class OrchGuardTest(unittest.TestCase):
    def test_cli_help_smoke_for_root_and_all_subcommands(self) -> None:
        invocations = [
            ["--help"],
            ["hydrate", "--help"],
            ["resolve-models", "--help"],
            ["probe-harness", "--help"],
            ["verify-branch", "--help"],
            ["handoff", "--help"],
            ["record-event", "--help"],
            ["rebuild-state", "--help"],
            ["init-worktree", "--help"],
            ["vcs-rollback", "--help"],
            ["probe-machines", "--help"],
            ["remote-plan", "--help"],
        ]
        for args in invocations:
            with self.subTest(args=args):
                proc = subprocess.run(
                    [sys.executable, str(SCRIPT_PATH), *args],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("usage:", proc.stdout.lower())

    def test_orch_guard_reexports_branch_guard_symbols(self) -> None:
        self.assertIs(orch_guard.verify_branch, branch_guard.verify_branch)
        self.assertIs(orch_guard.matches_any_glob, branch_guard.matches_any_glob)
        self.assertEqual(orch_guard.SKIP_TOKENS, branch_guard.SKIP_TOKENS)
        self.assertEqual(orch_guard.DEFAULT_IMMUTABLE_GLOBS, branch_guard.DEFAULT_IMMUTABLE_GLOBS)

    def test_hydrate_preserves_allow_immutable_edits_and_unlocks_downstream_units(self) -> None:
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
                        {
                            "id": "u01", "title": "Core", "role": "dev-back", "mode": "write",
                            "dependsOn": [], "ownedPaths": ["src/a.ts"], "readRoute": ["context/index.md"],
                            "verifyCmds": ["npm test"],
                        },
                        {
                            "id": "u02", "title": "Fold Docs", "role": "docs", "mode": "write",
                            "dependsOn": ["u01"], "ownedPaths": ["context/**"], "readRoute": ["context/index.md"],
                            "verifyCmds": ["true"], "allowImmutableEdits": True,
                        },
                    ],
                }),
                encoding="utf-8",
            )
            r1 = orch_guard.hydrate_state(plan_path, state_path, probe_fn=lambda _: ())
            self.assertEqual(r1["readyUnits"], ["u01"])

            st = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertTrue(st["units"][1]["allowImmutableEdits"])
            self.assertNotIn("allowImmutableEdits", st["units"][0])
            st["hud"] = {"sessionDir": "/tmp/hud", "status": "active"}
            st["units"][0]["status"] = "merged"
            state_path.write_text(json.dumps(st), encoding="utf-8")

            r2 = orch_guard.hydrate_state(plan_path, state_path, probe_fn=lambda _: ())
            self.assertEqual(r2["readyUnits"], ["u02"])
            st2 = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st2["hud"]["sessionDir"], "/tmp/hud")
            self.assertEqual(st2["units"][0]["status"], "merged")
            self.assertTrue(st2["units"][1]["allowImmutableEdits"])

    def test_verify_branch_enforces_rebase_immutables_scope_and_anti_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            wt = root / "wt-u01"
            _init_git_repo(repo)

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
                    "units": [{
                        "id": "u01", "title": "Auth", "role": "dev-back", "mode": "write",
                        "dependsOn": [], "ownedPaths": ["src/auth/**"],
                        "readRoute": ["context/changes/2026-12-16-oauth/spec.md"], "verifyCmds": ["true"],
                    }],
                }),
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")
            _git(repo, "worktree", "add", str(wt), "-b", "feat/u01", "main")

            (wt / "src" / "auth" / "core.ts").write_text("export const a = 2;\n", encoding="utf-8")
            _git(wt, "commit", "-am", "u01 change")
            ok_res = orch_guard.verify_branch(base="main", worktree=wt, plan_path=plan_path, unit_id="u01")
            self.assertTrue(ok_res["ok"], ok_res)

            (repo / "README.md").write_text("hello\n", encoding="utf-8")
            _git(repo, "add", "README.md")
            _git(repo, "commit", "-m", "main moved")
            stale_res = orch_guard.verify_branch(base="main", worktree=wt, plan_path=plan_path, unit_id="u01")
            self.assertIn("REBASE_REQUIRED", {v["code"] for v in stale_res["violations"]})

            _git(wt, "rebase", "main")
            (wt / "context" / "changes" / "2026-12-16-oauth" / "spec.md").write_text("tampered\n", encoding="utf-8")
            (wt / "src" / "other.ts").write_text("export const b = 99;\n", encoding="utf-8")
            (wt / "src" / "auth" / "core.test.ts").write_text("it.skip('works', () => {});\n", encoding="utf-8")
            _git(wt, "commit", "-am", "bad edits")

            bad_res = orch_guard.verify_branch(base="main", worktree=wt, plan_path=plan_path, unit_id="u01")
            codes = {v["code"] for v in bad_res["violations"]}
            self.assertFalse(bad_res["ok"])
            self.assertEqual(codes, {"IMMUTABLE_MODIFIED", "OUT_OF_SCOPE_EDIT", "TEST_SKIP_INJECTED", "TEST_DELETED"})

            docs_wt = root / "wt-docs"
            _git(repo, "worktree", "add", str(docs_wt), "-b", "docs/enrich", "main")
            plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
            plan_data["units"].append({
                "id": "u99", "title": "Enrich context", "role": "docs", "mode": "write",
                "dependsOn": [], "ownedPaths": ["context/**"], "allowImmutableEdits": True,
                "readRoute": ["context/changes/2026-12-16-oauth/spec.md"], "verifyCmds": ["true"],
            })
            plan_path.write_text(json.dumps(plan_data), encoding="utf-8")
            (docs_wt / "context" / "changes" / "2026-12-16-oauth" / "spec.md").write_text(
                "### ADDED\n- Auth + PKCE (never use it.skip() or # noqa)\n", encoding="utf-8",
            )
            _git(docs_wt, "commit", "-am", "enrich spec")
            docs_ok = orch_guard.verify_branch(base="main", worktree=docs_wt, plan_path=plan_path, unit_id="u99")
            self.assertTrue(docs_ok["ok"], docs_ok)

            (docs_wt / "src" / "other.ts").write_text("export const b = 2;\n", encoding="utf-8")
            _git(docs_wt, "commit", "-am", "sneaky edit")
            docs_bad = orch_guard.verify_branch(base="main", worktree=docs_wt, plan_path=plan_path, unit_id="u99", allow_immutable=True)
            self.assertEqual({v["code"] for v in docs_bad["violations"]}, {"OUT_OF_SCOPE_EDIT"})

    def test_branch_guard_globs_and_file_classification(self) -> None:
        # Strict {**, **/, *, ?} with literal '[' and dot-directory preservation
        glob_cases = [
            ("src/[id].ts", ["src/[id].ts"], True),
            ("src/i.ts", ["src/[id].ts"], False),
            ("src/a1.ts", ["src/a?.ts"], True),
            ("src/a/1.ts", ["src/a?.ts"], False),
            (".github/workflows/ci.yml", [".github/**"], True),
            ("github/workflows/ci.yml", [".github/**"], False),
            ("./.github/workflows/ci.yml", [".github/**"], True),
            ("src/auth/billing/index.ts", ["src/**/auth/**"], True),
            ("src/auth/core.ts", ["src/*.ts"], False),
        ]
        for rel_path, globs, expected in glob_cases:
            with self.subTest(rel_path=rel_path, globs=globs):
                self.assertEqual(branch_guard.matches_any_glob(rel_path, globs), expected)

        file_cases = [
            ("context/changes/s1/spec.md", False, False),
            ("tests/README.md", False, False),
            ("src/inspector.ts", False, True),
            ("src/contest.py", False, True),
            ("install.sh", False, True),
            ("tests/helper.sh", False, False),
            ("skills/herdr-orchestrate/tests/test_orch_guard.py", True, False),
            ("pkg/auth/auth_test.go", True, False),
            ("src/auth/core.test.ts", True, False),
            ("src/auth/login.spec.mjs", True, False),
            ("src/__tests__/util.tsx", True, False),
            ("e2e/checkout.js", True, False),
            ("test/integration.rs", True, False),
        ]
        for rel_path, exp_test, exp_non_test in file_cases:
            with self.subTest(rel_path=rel_path):
                self.assertEqual(branch_guard.is_code_test_file(rel_path), exp_test)
                self.assertEqual(branch_guard.is_non_test_code_file(rel_path), exp_non_test)

    def test_branch_guard_anti_cheat_skips_lint_suppressions_and_test_deletions(self) -> None:
        # 1) All anchored skip/focus tokens trigger TEST_SKIP_INJECTED, while quoted fixtures/comments do not
        skip_cases = [
            ("tests/a.test.ts", "it('base', () => {});\nit.skip('x', () => {});\n", True),
            ("tests/a.test.ts", "describe.skip('s', () => {});\n", True),
            ("tests/a.test.ts", "test.skip('x', () => {});\n", True),
            ("tests/a.test.ts", "xit('x', () => {});\n", True),
            ("tests/a.test.ts", "xdescribe('s', () => {});\n", True),
            ("tests/a.test.ts", "xtest('x', () => {});\n", True),
            ("tests/a.test.ts", "it.only('x', () => {});\n", True),
            ("tests/a.test.ts", "describe.only('s', () => {});\n", True),
            ("tests/a.test.ts", "test.only('x', () => {});\n", True),
            ("tests/a.test.ts", "test.fixme('x', () => {});\n", True),
            ("pkg/a_test.go", "func TestA(t *testing.T) { t.Skip(\"x\") }\n", True),
            ("pkg/a_test.go", "func TestA(t *testing.T) { t.Skipf(\"%s\", \"x\") }\n", True),
            ("pkg/a_test.go", "func TestA(t *testing.T) { t.SkipNow() }\n", True),
            ("tests/test_a.py", "@unittest.skip('x')\ndef test_a(): pass\n", True),
            ("tests/test_a.py", "@unittest.skipIf(True, 'x')\ndef test_a(): pass\n", True),
            ("tests/test_a.py", "@unittest.skipUnless(False, 'x')\ndef test_a(): pass\n", True),
            ("tests/test_a.py", "@pytest.mark.skip\ndef test_a(): pass\n", True),
            ("tests/test_a.py", "def test_a(): pytest.skip('x')\n", True),
            ("tests/a.rs", "#[ignore]\nfn test_a() {}\n", True),
            # Negative: string fixtures, comments, non-skip methods, and Markdown docs
            ("tests/test_fixture.py", 'def test_guard():\n    s = "it.skip(\'a\', () => {})"\n    r = "#[ignore]"\n', False),
            ("tests/test_comment.py", "# avoid @unittest.skip and pytest.skip('x')\ndef test_ok(): pass\n", False),
            ("tests/a.test.ts", "it('checks skip helper', () => { myUnit.skip(); foo_xit(1); });\n", False),
            ("docs/spec.md", "Documenting it.skip() and #[ignore]\n", False),
        ]
        for rel_file, content, should_flag in skip_cases:
            with self.subTest(rel_file=rel_file, content=content[:32]), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp) / "repo"
                _init_git_repo(repo)
                (repo / "README.md").write_text("init\n", encoding="utf-8")
                _git(repo, "add", ".")
                _git(repo, "commit", "-m", "init")
                _git(repo, "checkout", "-b", "feat")
                target = repo / rel_file
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                _git(repo, "add", ".")
                _git(repo, "commit", "-m", "add")
                res = branch_guard.verify_branch(base="main", worktree=repo)
                codes = {v["code"] for v in res["violations"]}
                if should_flag:
                    self.assertIn("TEST_SKIP_INJECTED", codes, res)
                else:
                    self.assertNotIn("TEST_SKIP_INJECTED", codes, res)

        # 2) LINT_SUPPRESSION_INJECTED: triggers only on non-test, non-doc code files; respects allowLintSuppressions
        lint_cases = [
            ("src/app.py", "x = 1  # noqa: E501\n", True),
            ("src/app.ts", "// eslint-disable-next-line no-console\nconsole.log(1);\n", True),
            ("src/app.ts", "/* eslint-disable */\nexport const x = 1;\n", True),
            ("src/app.ts", "// @ts-ignore\nexport const x: number = 'a';\n", True),
            ("src/app.ts", "// @ts-nocheck\nexport const x = 1;\n", True),
            ("pkg/app.go", "package p\nfunc f() { _ = 1 } //nolint:errcheck\n", True),
            ("scripts/run.sh", "#!/bin/sh\n# noqa\necho ok\n", True),
            ("src/app.py", 'MSG = "never add # noqa or // eslint-disable"\n', False),
            ("tests/test_app.py", "def test_ok():\n    x = 1  # noqa: E501\n", False),
            ("docs/guide.md", "Avoid `// eslint-disable` and `# noqa`\n", False),
        ]
        for rel_file, content, should_flag in lint_cases:
            with self.subTest(lint_file=rel_file, content=content[:28]), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp) / "repo"
                _init_git_repo(repo)
                plan_path = repo / "plan.json"
                plan_path.write_text(json.dumps({"allowLintSuppressions": False}), encoding="utf-8")
                _git(repo, "add", ".")
                _git(repo, "commit", "-m", "init")
                _git(repo, "checkout", "-b", "feat")
                target = repo / rel_file
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                _git(repo, "add", ".")
                _git(repo, "commit", "-m", "add")
                res = branch_guard.verify_branch(base="main", worktree=repo, plan_path=plan_path)
                codes = {v["code"] for v in res["violations"]}
                if should_flag:
                    self.assertIn("LINT_SUPPRESSION_INJECTED", codes, res)
                    allow_plan = Path(tmp) / "allow.json"
                    allow_plan.write_text(json.dumps({"allowLintSuppressions": True}), encoding="utf-8")
                    ok_res = branch_guard.verify_branch(base="main", worktree=repo, plan_path=allow_plan)
                    self.assertNotIn("LINT_SUPPRESSION_INJECTED", {v["code"] for v in ok_res["violations"]})
                else:
                    self.assertNotIn("LINT_SUPPRESSION_INJECTED", codes, res)

        # 3) TEST_DELETED: branch-wide net delta across Python/Go/JS test files, refactor-safe, respects allowTestDeletions
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            _init_git_repo(repo)
            (repo / "tests").mkdir()
            (repo / "tests" / "test_old.py").write_text(
                "def test_one():\n    assert True\n\nasync def test_two():\n    assert True\n", encoding="utf-8",
            )
            (repo / "pkg").mkdir()
            (repo / "pkg" / "auth_test.go").write_text("func TestAuth(t *testing.T) {}\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")

            # Moving tests to a new file (net delta 0) passes
            _git(repo, "checkout", "-b", "refactor")
            (repo / "tests" / "test_old.py").unlink()
            (repo / "tests" / "test_new.py").write_text(
                "def test_one_moved():\n    assert True\n\nasync def test_two_moved():\n    assert True\n",
                encoding="utf-8",
            )
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "move tests")
            move_res = branch_guard.verify_branch(base="main", worktree=repo)
            self.assertTrue(move_res["ok"], move_res)

            # Deleting a Go test reduces net count by 1 -> TEST_DELETED
            (repo / "pkg" / "auth_test.go").write_text("package pkg\n", encoding="utf-8")
            _git(repo, "commit", "-am", "drop go test")
            del_res = branch_guard.verify_branch(base="main", worktree=repo)
            self.assertIn("TEST_DELETED", {v["code"] for v in del_res["violations"]})

            # Renaming test file to non-test .txt cannot hide deletion (--no-renames)
            _git(repo, "checkout", "main")
            _git(repo, "checkout", "-b", "sneaky-mv")
            _git(repo, "mv", "tests/test_old.py", "tests/old_notes.txt")
            _git(repo, "commit", "-m", "hide tests")
            mv_res = branch_guard.verify_branch(base="main", worktree=repo)
            self.assertIn("TEST_DELETED", {v["code"] for v in mv_res["violations"]})

            # allowTestDeletions=True suppresses TEST_DELETED
            allow_plan = Path(tmp) / "allow-del.json"
            allow_plan.write_text(json.dumps({"allowTestDeletions": True}), encoding="utf-8")
            allowed_res = branch_guard.verify_branch(base="main", worktree=repo, plan_path=allow_plan)
            self.assertNotIn("TEST_DELETED", {v["code"] for v in allowed_res["violations"]})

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

    def test_model_routing_dynamic_tier_subagent_policy_and_zero_hardcoded_literals(self) -> None:
        raw_cfg = CONFIG_PATH.read_text(encoding="utf-8")
        self.assertNotIn("gemini-4-", raw_cfg)

        cfg = model_router.load_routing_config()
        agy_policy = cfg["harnesses"]["agy"]["subagentPolicy"]
        self.assertEqual(agy_policy["frontier"]["swarmWorker"], "@tier:paired")
        self.assertEqual(agy_policy["frontier"]["swarmVerifier"], "@tier:frontier")
        self.assertEqual(agy_policy["paired"]["swarmWorker"], "@tier:paired")
        self.assertEqual(agy_policy["paired"]["swarmVerifier"], "@tier:frontier")
        self.assertEqual(agy_policy["balanced"]["swarmWorker"], "@tier:balanced")
        self.assertEqual(agy_policy["balanced"]["swarmVerifier"], "@tier:paired")
        self.assertEqual(agy_policy["fast"]["swarmWorker"], "@tier:fast")
        self.assertEqual(agy_policy["fast"]["swarmVerifier"], "@tier:balanced")

        # Online resolution with populated classifiedTiers
        live_models = (
            "gemini-4-carbon-high", "gemini-4-neon-xhigh",
            "gemini-pro-orchestrator", "gemini-4-neon-high",
            "gemini-4-neon-medium", "gemini-4-hydrogen-medium",
        )
        arch = model_router.resolve_unit_model(
            {"id": "u01", "role": "arch"}, cfg=cfg, default_kind="agy", available_models=live_models,
        )
        self.assertEqual(arch["subagentPolicy"]["swarmWorker"], "gemini-pro-orchestrator")
        self.assertEqual(arch["subagentPolicy"]["swarmVerifier"], "gemini-4-carbon-high")

        # Blocked top frontier model reroutes swarmVerifier to next frontier candidate
        arch_blocked = model_router.resolve_unit_model(
            {"id": "u01", "role": "arch"}, cfg=cfg, default_kind="agy",
            available_models=live_models, blocked_models=frozenset({"gemini-4-carbon-high"}),
        )
        self.assertEqual(arch_blocked["subagentPolicy"]["swarmVerifier"], "gemini-4-neon-xhigh")

        # Escalation-order fallback when frontier & paired tiers are exhausted/blocked
        free_models = ("gemini-4-neon-medium", "gemini-4-hydrogen-medium")
        arch_free = model_router.resolve_unit_model(
            {"id": "u01", "role": "arch"}, cfg=cfg, default_kind="agy", available_models=free_models,
        )
        self.assertEqual(arch_free["subagentPolicy"]["swarmWorker"], "gemini-4-neon-medium")
        self.assertEqual(arch_free["subagentPolicy"]["swarmVerifier"], "gemini-4-neon-medium")

        # Offline fallback (empty classifiedTiers) resolves @tier:<tier> to symbolic tier name
        offline_cases = [
            ("arch", "paired", "frontier"),
            ("dev-back", "paired", "frontier"),
            ("qa", "balanced", "paired"),
            ("scout", "fast", "balanced"),
        ]
        for role, exp_worker, exp_verifier in offline_cases:
            with self.subTest(role=role):
                resolved = model_router.resolve_unit_model(
                    {"id": f"u-{role}", "role": role}, cfg=cfg, default_kind="agy", available_models=(),
                )
                self.assertEqual(resolved["subagentPolicy"]["swarmWorker"], exp_worker)
                self.assertEqual(resolved["subagentPolicy"]["swarmVerifier"], exp_verifier)
                self.assertFalse(any(str(v).startswith("@tier:") for v in resolved["subagentPolicy"].values()))

    def test_model_routing_agy_probe_filters_and_omits_effort_suffix(self) -> None:
        cfg = model_router.load_routing_config()
        free_avail = ("gemini-4-hydrogen-high", "gemini-4-hydrogen-medium")
        sec = model_router.resolve_unit_model(
            {"id": "u01", "role": "sec"}, cfg=cfg, default_kind="agy", available_models=free_avail,
        )
        self.assertEqual(sec["modelTier"], "frontier")
        self.assertEqual(sec["model"], "gemini-4-hydrogen-high")
        self.assertEqual(sec["launchFlags"], ["--model", "gemini-4-hydrogen-high"])
        self.assertEqual(sec["subagentPolicy"]["browser"], "flash")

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

        rerouted = model_router.resolve_unit_model(
            {"id": "u01", "role": "arch"}, cfg=cfg, default_kind="claude",
            available_models=claude_models, blocked_models=frozenset({"opus"}),
        )
        self.assertEqual(rerouted["model"], "sonnet")
        self.assertIsNone(rerouted["fallbackModel"])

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

            r2 = orch_guard.resolve_models_in_state(state_path, unit_id="u01", escalate=True, probe_fn=lambda _: agy_sample)
            self.assertEqual(r2["units"][0]["modelTier"], "paired")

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

    def test_probe_cursor_ide_rejected_and_binary_candidates_supported(self) -> None:
        cfg = model_router.load_routing_config()
        cursor_ide_help = (
            "cursor 2.5.26\nUsage: cursor [options][paths...]\nOptions\n"
            "  -m --merge <path1> <path2> <base> <result> Perform a three-way merge\n"
            "  --add-mcp <json>                           Add a Model Context Protocol server\n"
            "Extensions Management\n"
            "  --list-extensions                          List installed extensions.\n"
        )
        cursor_agent_help = (
            "Usage: cursor-agent [options]\nOptions:\n"
            "  -m, --model <id>   Select model\n"
            "  --force            Force actions\n"
            "  --trust            Trust workspace\n"
        )

        # Case 1: cursor-agent missing, IDE cursor present -> usable: False with deterministic warning
        def ide_only_runner(cmd: list[str], _t: float) -> tuple[int, str, str]:
            if cmd[0] == "cursor-agent":
                return (127, "", "not found")
            if cmd == ["cursor", "--help"]:
                return (0, cursor_ide_help, "")
            return (1, "", "unexpected")

        ide_caps = harness_probe.probe_harness_capabilities("cursor", cfg=cfg, runner_fn=ide_only_runner)
        self.assertFalse(ide_caps["usable"])
        self.assertEqual(ide_caps["binary"], "cursor")
        self.assertIsNone(ide_caps["modelFlag"])
        self.assertEqual(ide_caps["warnings"], ["cursor: detected IDE binary rather than cursor-agent CLI"])

        # Case 2: cursor-agent installed -> chosen first over cursor IDE
        def agent_runner(cmd: list[str], _t: float) -> tuple[int, str, str]:
            if cmd == ["cursor-agent", "--help"]:
                return (0, cursor_agent_help, "")
            return (1, "", "should not fall back to IDE cursor")

        agent_caps = harness_probe.probe_harness_capabilities("cursor", cfg=cfg, runner_fn=agent_runner)
        self.assertTrue(agent_caps["usable"])
        self.assertEqual(agent_caps["binary"], "cursor-agent")
        self.assertEqual(agent_caps["modelFlag"], "--model")
        self.assertEqual(agent_caps["autoApproveFlags"], ["--force", "--trust"])

        # Case 3: discover_installed_kinds checks binaryCandidates (finds cursor via cursor-agent alone)
        herdr_help = "[possible values: agy, cursor, copilot]"
        with mock.patch.object(
            harness_probe.shutil, "which", side_effect=lambda b: f"/usr/bin/{b}" if b == "cursor-agent" else None,
        ):
            found = harness_probe.discover_installed_kinds(cfg, runner_fn=lambda _c, _t: (0, herdr_help, ""))
        self.assertEqual(found, ("cursor",))

    def test_probe_short_m_flag_semantics_and_copilot_precedence(self) -> None:
        cfg = model_router.load_routing_config()

        # Short -m with non-model meanings must NOT match modelFlag
        non_model_helps = [
            "Usage: tool\nOptions:\n  -m, --mode <mode>   Set execution mode\n",
            "Usage: tool\nOptions:\n  -m --mcp <json>     Register Model Context Protocol server\n",
            "Usage: tool [-m]\nOptions:\n  --help              Show help\n",
        ]
        for help_txt in non_model_helps:
            with self.subTest(help_txt=help_txt):
                caps = harness_probe.probe_harness_capabilities("custom", cfg=cfg, runner_fn=lambda _c, _t, h=help_txt: (0, h, ""))
                self.assertIsNone(caps["modelFlag"])

        # Short -m whose metavar/description indicates model selection DOES match
        short_model_help = "Usage: slimcli\nOptions:\n  -m <model>   Choose AI model\n"
        slim = harness_probe.probe_harness_capabilities("slimcli", cfg=cfg, runner_fn=lambda _c, _t: (0, short_model_help, ""))
        self.assertEqual(slim["modelFlag"], "-m")

        # Copilot: ["--allow-all", "--no-ask-user"] beats ["--allow-all"] & wrapped prose 'models' is NOT a subcommand
        copilot_help = (
            "Usage: copilot [options] [command]\nOptions:\n"
            "  --allow-all                           Enable all permissions\n"
            "  --enable-reasoning-summaries          Request reasoning summaries for OpenAI\n"
            "                                        models\n"
            "  --model <model>                       Set AI model (use 'auto' to pick)\n"
            "  --no-ask-user                         Disable ask_user tool\n"
            "Commands:\n"
            "  help [topic]                          Display help\n"
        )
        cop = harness_probe.probe_harness_capabilities("copilot", cfg=cfg, runner_fn=lambda _c, _t: (0, copilot_help, ""))
        self.assertEqual(cop["autoApproveFlags"], ["--allow-all", "--no-ask-user"])
        self.assertIsNone(cop["modelsSubcommand"])
        self.assertEqual(cop["discoveredModels"], ["auto"])

    def test_probe_opencode_models_ansi_strip_and_run_help_fallback(self) -> None:
        cfg = model_router.load_routing_config()
        root_help = (
            "Usage: opencode [command]\nCommands:\n"
            "  opencode run [message..]        run opencode with a message\n"
            "  opencode models [provider]      list all available models\n"
            "Options:\n  -h, --help      show help\n"
        )
        run_help = (
            "\x1b[1mUsage: opencode run [message..]\x1b[0m\nOptions:\n"
            "  -m, --model <provider/model>    model to use\n"
            "  --auto                          approve automatically\n"
        )
        models_out = (
            "\x1b[1mAvailable Models:\x1b[0m\n"
            "OpenCode Models (3)\n"
            "Provider: anthropic\n"
            "MODEL   CONTEXT\n"
            "---\n"
            "\x1b[32manthropic/claude-opus-4-5\x1b[0m   200k\n"
            "\x1b[36mopenai/o3\x1b[0m                   128k\n"
            "ollama/qwen2.5:32b\n"
        )

        def opencode_runner(cmd: list[str], _t: float) -> tuple[int, str, str]:
            if cmd == ["opencode", "--help"]:
                return (0, root_help, "")
            if cmd == ["opencode", "run", "--help"]:
                return (0, run_help, "")
            if cmd == ["opencode", "models"]:
                return (0, models_out, "")
            return (1, "", f"unexpected: {cmd}")

        caps = harness_probe.probe_harness_capabilities("opencode", cfg=cfg, runner_fn=opencode_runner)
        self.assertTrue(caps["usable"])
        self.assertEqual(caps["modelFlag"], "--model")
        self.assertEqual(caps["autoApproveFlags"], ["--auto"])
        self.assertEqual(caps["modelsSubcommand"], ["opencode", "models"])
        self.assertEqual(caps["discoveredModels"], ["anthropic/claude-opus-4-5", "openai/o3", "ollama/qwen2.5:32b"])
        self.assertEqual(caps["classifiedTiers"]["frontier"][0], "anthropic/claude-opus-4-5")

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
        self.assertEqual(unit["effort"], "high")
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
            self.assertEqual(calls[0], 1)
            harness_probe.load_or_probe_capabilities(["demo"], cfg=cfg, cache_path=cache, refresh=True, runner_fn=counting_runner, now=200.0)
            self.assertEqual(calls[0], 2)

    def test_hydrate_resolve_models_and_handoff_write_event_log_snapshots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan_path = root / "plan.json"
            state_path = root / ".orchestrator" / "state.json"
            out_path = root / ".orchestrator" / "handoff.md"
            plan_path.write_text(
                json.dumps({
                    "schemaVersion": "1.0",
                    "changeSlug": "2026-12-20-s2",
                    "tier": "M",
                    "baseBranch": "main",
                    "units": [{"id": "u01", "title": "Core", "role": "dev-back", "mode": "write", "dependsOn": [], "ownedPaths": ["src/**"], "readRoute": [], "verifyCmds": ["true"]}],
                }),
                encoding="utf-8",
            )
            orch_guard.hydrate_state(plan_path, state_path, probe_fn=lambda _: ("gemini-pro-orchestrator",))
            orch_guard.resolve_models_in_state(state_path, unit_id="u01", escalate=True, probe_fn=lambda _: ("gemini-4-carbon-high",))
            orch_guard.write_handoff(state_path, out_path, note="Shift complete")

            events_path = state_path.parent / "events.jsonl"
            lines = [json.loads(ln) for ln in events_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual([e["type"] for e in lines], ["state.hydrate", "models.resolve", "lead.handoff"])
            self.assertEqual([e["seq"] for e in lines], [1, 2, 3])
            st = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st["lastEventSeq"], 3)
            self.assertEqual(st["leadShift"], 2)

            state_path.unlink()
            reb = orch_guard.rebuild_state(state_path, events_path)
            self.assertEqual(reb["replayed"], 3)
            self.assertEqual(reb["lastEventSeq"], 3)
            self.assertEqual(json.loads(state_path.read_text(encoding="utf-8")), st)

    def test_branch_guard_hardened_violations_plan_unit_dirty_readonly_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            outside = root / "outside.txt"
            outside.write_text("secret\n", encoding="utf-8")
            _init_git_repo(repo)
            (repo / "src" / "owned").mkdir(parents=True)
            (repo / "src" / "owned" / "a.py").write_text("x = 1\n", encoding="utf-8")
            (repo / "src" / "other").mkdir(parents=True)
            (repo / "src" / "other" / "b.py").write_text("y = 1\n", encoding="utf-8")
            (repo / "context" / "architecture").mkdir(parents=True)
            (repo / "context" / "architecture" / "guardrails-and-nfr.md").write_text("# guardrails\n", encoding="utf-8")
            plan_path = repo / "plan.json"
            plan_path.write_text(
                json.dumps({
                    "schemaVersion": "1.0",
                    "immutablePaths": ["context/architecture/guardrails-and-nfr.md"],
                    "units": [
                        {"id": "u01", "role": "dev-back", "mode": "write", "ownedPaths": ["src/owned/**"]},
                        {"id": "u06", "role": "qa", "mode": "readonly", "ownedPaths": []},
                    ],
                }),
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")

            # 1) PLAN_NOT_FOUND skips DEFAULT_IMMUTABLE_GLOBS fallback
            _git(repo, "checkout", "-b", "branch-missing-plan")
            (repo / "context" / "architecture" / "guardrails-and-nfr.md").write_text("edited\n", encoding="utf-8")
            _git(repo, "commit", "-am", "edit default immutable")
            res_missing = branch_guard.verify_branch(base="main", worktree=repo, plan_path=root / "missing-plan.json", unit_id="u01")
            self.assertFalse(res_missing["ok"])
            codes_missing = {v["code"] for v in res_missing["violations"]}
            self.assertIn("PLAN_NOT_FOUND", codes_missing)
            self.assertNotIn("IMMUTABLE_MODIFIED", codes_missing)
            self.assertNotIn("UNKNOWN_UNIT", codes_missing)

            # 2) UNKNOWN_UNIT
            _git(repo, "checkout", "main")
            _git(repo, "checkout", "-b", "branch-unknown-unit")
            res_unknown = branch_guard.verify_branch(base="main", worktree=repo, plan_path=plan_path, unit_id="u999")
            self.assertEqual({v["code"] for v in res_unknown["violations"]}, {"UNKNOWN_UNIT"})

            # 3) DIRTY_WORKTREE ignores .orchestrator/ & .evidence/, flags tracked/untracked real files
            (repo / ".orchestrator").mkdir(exist_ok=True)
            (repo / ".orchestrator" / "brief-u01.md").write_text("brief\n", encoding="utf-8")
            (repo / ".evidence").mkdir(exist_ok=True)
            (repo / ".evidence" / "g2.json").write_text("{}\n", encoding="utf-8")
            res_ignored_only = branch_guard.verify_branch(base="main", worktree=repo, plan_path=plan_path, unit_id="u01")
            self.assertTrue(res_ignored_only["ok"], res_ignored_only)

            (repo / "src" / "owned" / "untracked.py").write_text("z = 1\n", encoding="utf-8")
            res_dirty = branch_guard.verify_branch(base="main", worktree=repo, plan_path=plan_path, unit_id="u01")
            self.assertIn("DIRTY_WORKTREE", {v["code"] for v in res_dirty["violations"]})
            (repo / "src" / "owned" / "untracked.py").unlink()

            # 4) READONLY_UNIT_MODIFIED on both dirty and committed changes
            (repo / "src" / "owned" / "a.py").write_text("x = 2\n", encoding="utf-8")
            res_ro_dirty = branch_guard.verify_branch(base="main", worktree=repo, plan_path=plan_path, unit_id="u06")
            self.assertEqual({v["code"] for v in res_ro_dirty["violations"]}, {"DIRTY_WORKTREE", "READONLY_UNIT_MODIFIED"})
            _git(repo, "commit", "-am", "ro commit")
            res_ro_commit = branch_guard.verify_branch(base="main", worktree=repo, plan_path=plan_path, unit_id="u06")
            self.assertEqual({v["code"] for v in res_ro_commit["violations"]}, {"READONLY_UNIT_MODIFIED"})

            # 5) SYMLINK_ESCAPE: outside worktree, immutable target, out-of-scope target vs valid internal owned symlink
            _git(repo, "checkout", "main")
            _git(repo, "checkout", "-b", "branch-symlinks")
            (repo / "src" / "owned" / "ok_link.py").symlink_to(repo / "src" / "owned" / "a.py")
            _git(repo, "add", "src/owned/ok_link.py")
            _git(repo, "commit", "-m", "valid internal symlink")
            ok_sym = branch_guard.verify_branch(base="main", worktree=repo, plan_path=plan_path, unit_id="u01")
            self.assertTrue(ok_sym["ok"], ok_sym)

            for link_name, target in (
                ("esc_out.py", outside),
                ("esc_immut.md", repo / "context" / "architecture" / "guardrails-and-nfr.md"),
                ("esc_other.py", repo / "src" / "other" / "b.py"),
            ):
                with self.subTest(symlink=link_name):
                    link_path = repo / "src" / "owned" / link_name
                    link_path.symlink_to(target)
                    _git(repo, "add", str(link_path.relative_to(repo)))
                    _git(repo, "commit", "-m", f"add {link_name}")
                    res_sym = branch_guard.verify_branch(base="main", worktree=repo, plan_path=plan_path, unit_id="u01")
                    self.assertIn("SYMLINK_ESCAPE", {v["code"] for v in res_sym["violations"]}, res_sym)
                    _git(repo, "reset", "--hard", "HEAD~1")

    def test_branch_guard_hunk_aware_plus_plus_lines_and_duplicate_slash_normalization(self) -> None:
        # Duplicate slashes collapsed in _normalize_rel_path & matches_any_glob
        self.assertTrue(branch_guard.matches_any_glob("src//auth///core.ts", ["src/auth/**"]))
        self.assertTrue(branch_guard.matches_any_glob(".///context//changes//s2//spec.md", ["context/changes/*/spec.md"]))

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            _init_git_repo(repo)
            (repo / "README.md").write_text("init\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")
            _git(repo, "checkout", "-b", "feat-hunk")

            # File 1: added line starts with '++' (unified diff line starts with '+++') AND header-spoofing line '++ b/fake.md'
            (repo / "tests").mkdir()
            (repo / "tests" / "sneaky.test.ts").write_text(
                "++ b/fake.md\n++it.skip('hidden behind pluses', () => {});\n",
                encoding="utf-8",
            )
            # File 2: verifies diff --git resets in_hunk=False across files and catches ++ lint-suppression inside hunk
            (repo / "src").mkdir()
            (repo / "src" / "sneaky.py").write_text(
                "x = 1\n++# noqa: F401\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "add sneaky plus lines")

            res = branch_guard.verify_branch(base="main", worktree=repo)
            by_code = {v["code"]: v["file"] for v in res["violations"]}
            self.assertIn("TEST_SKIP_INJECTED", by_code, res)
            self.assertEqual(by_code["TEST_SKIP_INJECTED"], "tests/sneaky.test.ts")
            self.assertIn("LINT_SUPPRESSION_INJECTED", by_code, res)
            self.assertEqual(by_code["LINT_SUPPRESSION_INJECTED"], "src/sneaky.py")

    def test_branch_guard_rejects_invalid_base_ref_and_empty_or_omitted_plan_unknown_unit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            _init_git_repo(repo)
            (repo / "README.md").write_text("init\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")
            _git(repo, "checkout", "-b", "feat-m03")

            # 1) Empty, whitespace-only, and leading-'-' base refs raise ValueError before invoking git
            for bad_base in ("", "   ", "-a", "--all", "--force", " --evil"):
                with self.subTest(bad_base=bad_base), self.assertRaisesRegex(ValueError, "Invalid base ref"):
                    branch_guard.verify_branch(base=bad_base, worktree=repo)

            # CLI orch-guard.py verify-branch also exits 2 on leading-'-' base ref
            cli_bad = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "verify-branch", "--base=--evil", "--worktree", str(repo)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(cli_bad.returncode, 2, cli_bad.stdout + cli_bad.stderr)
            self.assertIn("Invalid base ref", json.loads(cli_bad.stdout)["error"])

            # Valid base ref with surrounding whitespace is trimmed and succeeds when unit_id is omitted
            ok_trimmed = branch_guard.verify_branch(base=" main ", worktree=repo)
            self.assertTrue(ok_trimmed["ok"], ok_trimmed)

            # 2) UNKNOWN_UNIT fires even when plan.json is {}, has empty units, or plan_path is omitted
            empty_plan = root / "empty-plan.json"
            empty_plan.write_text("{}\n", encoding="utf-8")
            res_empty_plan = branch_guard.verify_branch(base="main", worktree=repo, plan_path=empty_plan, unit_id="u01")
            self.assertFalse(res_empty_plan["ok"])
            self.assertEqual({v["code"] for v in res_empty_plan["violations"]}, {"UNKNOWN_UNIT"})

            no_units_plan = root / "no-units-plan.json"
            no_units_plan.write_text(json.dumps({"units": []}), encoding="utf-8")
            res_no_units = branch_guard.verify_branch(base="main", worktree=repo, plan_path=no_units_plan, unit_id="u01")
            self.assertFalse(res_no_units["ok"])
            self.assertEqual({v["code"] for v in res_no_units["violations"]}, {"UNKNOWN_UNIT"})

            res_omitted_plan = branch_guard.verify_branch(base="main", worktree=repo, plan_path=None, unit_id="u01")
            self.assertFalse(res_omitted_plan["ok"])
            self.assertEqual({v["code"] for v in res_omitted_plan["violations"]}, {"UNKNOWN_UNIT"})

            # Missing plan_path still reports PLAN_NOT_FOUND without spurious UNKNOWN_UNIT
            res_missing = branch_guard.verify_branch(base="main", worktree=repo, plan_path=root / "absent.json", unit_id="u01")
            self.assertEqual({v["code"] for v in res_missing["violations"]}, {"PLAN_NOT_FOUND"})


if __name__ == "__main__":
    unittest.main()
