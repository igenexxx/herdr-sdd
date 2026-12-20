"""Adversarial unit and git integration tests for safety_hooks.py."""

from __future__ import annotations

import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
ORCH_GUARD_SCRIPT = SCRIPTS_DIR / "orch-guard.py"


def _load_modules() -> tuple[Any, Any]:
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import event_log as el
    import safety_hooks as sh

    return el, sh


event_log, safety_hooks = _load_modules()


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr}")
    return proc


def _init_repo_with_plan(repo: Path) -> Path:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")
    (repo / "src" / "owned").mkdir(parents=True)
    (repo / "src" / "owned" / "app.py").write_text("x = 1\n", encoding="utf-8")
    plan_dir = repo / "context" / "changes" / "2026-12-20-s2"
    plan_dir.mkdir(parents=True)
    (plan_dir / "spec.md").write_text("# Spec\n", encoding="utf-8")
    plan_path = plan_dir / "plan.json"
    plan_path.write_text(
        json.dumps({
            "schemaVersion": "1.0",
            "changeSlug": "2026-12-20-s2",
            "tier": "M",
            "baseBranch": "main",
            "defaultKind": "agy",
            "immutablePaths": ["context/changes/2026-12-20-s2/spec.md"],
            "units": [
                {
                    "id": "u02",
                    "title": "Safety",
                    "role": "dev-back",
                    "mode": "write",
                    "dependsOn": [],
                    "ownedPaths": ["src/owned/**"],
                    "readRoute": ["context/changes/2026-12-20-s2/spec.md"],
                    "verifyCmds": ["true"],
                },
                {
                    "id": "u06",
                    "title": "QA",
                    "role": "qa",
                    "mode": "readonly",
                    "dependsOn": ["u02"],
                    "readRoute": ["context/changes/2026-12-20-s2/spec.md"],
                },
            ],
        }),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return plan_path


class SafetyHooksTest(unittest.TestCase):
    def test_validate_branch_name_rejects_leading_dash_and_bad_refs(self) -> None:
        self.assertEqual(safety_hooks.validate_branch_name("slice2/u02"), "slice2/u02")
        self.assertEqual(safety_hooks.validate_branch_name("feat/my-branch_1"), "feat/my-branch_1")
        for bad in ("", "   ", "-b", "--force", "bad..ref", "bad ref", "bad.lock", "bad~1", "bad^2"):
            with self.subTest(bad_branch=bad), self.assertRaises(ValueError):
                safety_hooks.validate_branch_name(bad)

    def test_probe_os_sandbox_linux_macos_and_apparmor_failure(self) -> None:
        seen_cmds: list[list[str]] = []

        def ok_bwrap(cmd: list[str], timeout: float, _cwd: str | None) -> tuple[int, str, str]:
            seen_cmds.append(cmd)
            self.assertEqual(timeout, 2.0)
            return (0, "", "")

        res_ok = safety_hooks.probe_os_sandbox(platform_name="linux", runner=ok_bwrap)
        self.assertTrue(res_ok["available"])
        self.assertEqual(res_ok["backend"], "bwrap")
        self.assertEqual(seen_cmds[0], ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "/bin/true"])

        # AppArmor userns denied -> non-zero exit -> degrades cleanly
        res_denied = safety_hooks.probe_os_sandbox(
            platform_name="linux",
            runner=lambda _c, _t, _d: (1, "", "bwrap: setting up uid map: Permission denied"),
        )
        self.assertFalse(res_denied["available"])
        self.assertEqual(res_denied["backend"], "bwrap")
        self.assertIn("Permission denied", res_denied["reason"])

        # macOS checks /usr/bin/sandbox-exec
        res_mac_ok = safety_hooks.probe_os_sandbox(platform_name="darwin", sandbox_exec_exists=lambda p: p == "/usr/bin/sandbox-exec")
        self.assertTrue(res_mac_ok["available"])
        self.assertEqual(res_mac_ok["backend"], "sandbox-exec")
        res_mac_no = safety_hooks.probe_os_sandbox(platform_name="darwin", sandbox_exec_exists=lambda _p: False)
        self.assertFalse(res_mac_no["available"])

        # Unsupported platform
        res_other = safety_hooks.probe_os_sandbox(platform_name="win32")
        self.assertFalse(res_other["available"])
        self.assertEqual(res_other["backend"], "none")

    def test_install_hooks_all_dialects_policy_outside_worktree_excludes_and_merges(self) -> None:
        def bwrap_ok(_cmd: list[str], _t: float, _cwd: str | None) -> tuple[int, str, str]:
            return (0, "", "")

        def bwrap_fail(_cmd: list[str], _t: float, _cwd: str | None) -> tuple[int, str, str]:
            return (1, "", "userns disabled")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            wt = root / "wt-u02"
            plan_path = _init_repo_with_plan(repo)
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            unit = plan["units"][0]
            _git(repo, "worktree", "add", "-b", "slice2/u02", str(wt), "main")

            # Pre-seed untracked user hook entries to verify non-destructive merge
            (wt / ".agents").mkdir()
            (wt / ".agents" / "hooks.json").write_text(json.dumps({"user-custom": {"PreToolUse": []}}), encoding="utf-8")
            (wt / ".claude").mkdir()
            (wt / ".claude" / "settings.local.json").write_text(
                json.dumps({"permissions": {"allow": ["Read"]}, "hooks": {"PreToolUse": [{"matcher": "Read", "hooks": []}]}}),
                encoding="utf-8",
            )

            # 1) agy dialect
            res_agy = safety_hooks.install_safety_hooks(
                worktree=wt, unit=unit, plan=plan, kind="agy", platform_name="linux", runner=bwrap_ok,
            )
            self.assertEqual(res_agy["hookSupport"], "pre-tool-use")
            self.assertEqual(res_agy["safetyTier"], "hook+sandbox")
            self.assertEqual(res_agy["sandbox"]["flags"], ["--sandbox"])
            self.assertTrue(res_agy["sandbox"]["linkedWorktree"])
            self.assertEqual(res_agy["sandbox"]["writableExtraPaths"], [res_agy["gitCommonDir"]])

            # Policy MUST be stored OUTSIDE writable worktree under <git-common-dir-parent>/.orchestrator/policies/ (0o700)
            pol_path = Path(res_agy["policyPath"])
            self.assertTrue(pol_path.is_file())
            self.assertEqual(pol_path, Path(os.path.realpath(str(repo))) / ".orchestrator" / "policies" / "unit-policy-u02.json")
            self.assertNotEqual(os.path.commonpath([os.path.realpath(str(wt)), str(pol_path)]), os.path.realpath(str(wt)))
            self.assertEqual(stat.S_IMODE(pol_path.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(pol_path.parent.parent.stat().st_mode), 0o700)

            agy_cfg = json.loads((wt / ".agents" / "hooks.json").read_text(encoding="utf-8"))
            self.assertIn("user-custom", agy_cfg)
            self.assertIn("herdr-sdd-guard", agy_cfg)
            agy_cmd = agy_cfg["herdr-sdd-guard"]["PreToolUse"][0]["hooks"][0]["command"]
            self.assertIn("--dialect agy", agy_cmd)
            self.assertEqual(agy_cfg["herdr-sdd-guard"]["PreToolUse"][0]["hooks"][0]["timeout"], 10)

            # Execute generated hook command live to verify end-to-end enforcement!
            live_deny = subprocess.run(
                shlex.split(agy_cmd),
                input=json.dumps({"toolCall": {"name": "write_file", "args": {"Path": "src/other/x.py"}}}),
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(live_deny.returncode, 0)
            self.assertEqual(json.loads(live_deny.stdout)["decision"], "deny")

            # 2) claude dialect with sandbox enabled vs disabled
            res_claude = safety_hooks.install_safety_hooks(
                worktree=wt, unit=unit, plan=plan, kind="claude", platform_name="linux", runner=bwrap_ok,
            )
            self.assertEqual(res_claude["safetyTier"], "hook+sandbox")
            cl_cfg = json.loads((wt / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
            self.assertEqual(cl_cfg["permissions"], {"allow": ["Read"]})
            self.assertEqual(len(cl_cfg["hooks"]["PreToolUse"]), 2)
            self.assertEqual(cl_cfg["sandbox"], {"enabled": True})

            # Re-install claude with --no-sandbox removes our sandbox block & does not duplicate PreToolUse entry
            res_claude_nosb = safety_hooks.install_safety_hooks(
                worktree=wt, unit=unit, plan=plan, kind="claude", no_sandbox=True, platform_name="linux", runner=bwrap_ok,
            )
            self.assertEqual(res_claude_nosb["safetyTier"], "hook-only")
            cl_cfg2 = json.loads((wt / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
            self.assertNotIn("sandbox", cl_cfg2)
            self.assertEqual(len(cl_cfg2["hooks"]["PreToolUse"]), 2)

            # 3) copilot dialect
            res_cop = safety_hooks.install_safety_hooks(
                worktree=wt, unit=unit, plan=plan, kind="copilot", platform_name="linux", runner=bwrap_ok,
            )
            self.assertEqual(res_cop["hookSupport"], "pre-tool-use")
            self.assertEqual(res_cop["safetyTier"], "hook-only")
            cop_cfg = json.loads((wt / ".github" / "hooks" / "herdr-sdd-guard.json").read_text(encoding="utf-8"))
            self.assertEqual(cop_cfg["version"], 1)
            self.assertIn("--dialect copilot", cop_cfg["hooks"]["preToolUse"][0]["bash"])
            self.assertEqual(cop_cfg["hooks"]["preToolUse"][0]["timeoutSec"], 10)

            # 4) codex & other kinds -> post-hoc-only hookSupport, codex gets sandbox flags when available
            res_codex_ok = safety_hooks.install_safety_hooks(
                worktree=wt, unit=unit, plan=plan, kind="codex", platform_name="linux", runner=bwrap_ok,
            )
            self.assertEqual(res_codex_ok["hookSupport"], "post-hoc-only")
            self.assertEqual(res_codex_ok["safetyTier"], "sandbox-only")
            self.assertEqual(res_codex_ok["sandbox"]["flags"], ["--sandbox", "workspace-write"])

            res_codex_fail = safety_hooks.install_safety_hooks(
                worktree=wt, unit=unit, plan=plan, kind="codex", platform_name="linux", runner=bwrap_fail,
            )
            self.assertEqual(res_codex_fail["safetyTier"], "post-hoc-only")
            self.assertEqual(res_codex_fail["sandbox"]["flags"], [])
            self.assertTrue(res_codex_fail["warnings"])

            res_gem = safety_hooks.install_safety_hooks(
                worktree=wt, unit=unit, plan=plan, kind="gemini", platform_name="linux", runner=bwrap_ok,
            )
            self.assertEqual(res_gem["hookSupport"], "post-hoc-only")
            self.assertEqual(res_gem["safetyTier"], "post-hoc-only")

            # 5) <git-common-dir>/info/exclude updated idempotently and git status stays 100% clean!
            exclude_path = Path(res_agy["gitCommonDir"]) / "info" / "exclude"
            exclude_lines = exclude_path.read_text(encoding="utf-8").splitlines()
            for entry in safety_hooks.EXCLUDE_ENTRIES:
                self.assertEqual(exclude_lines.count(entry), 1)
            self.assertTrue((exclude_path.parent / ".exclude.lock").is_file())
            self.assertEqual(_git(wt, "status", "--porcelain").stdout.strip(), "")

    def test_conflict_tracked_hook_never_overwrites_tracked_file(self) -> None:
        def bwrap_ok(_cmd: list[str], _t: float, _cwd: str | None) -> tuple[int, str, str]:
            return (0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            plan_path = _init_repo_with_plan(repo)
            original = '{"tracked": true}\n'
            (repo / ".agents").mkdir()
            (repo / ".agents" / "hooks.json").write_text(original, encoding="utf-8")
            _git(repo, "add", ".agents/hooks.json")
            _git(repo, "commit", "-m", "track hooks")

            wt = Path(tmp) / "wt"
            _git(repo, "worktree", "add", "-b", "slice2/tracked", str(wt), "main")
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            res = safety_hooks.install_safety_hooks(
                worktree=wt, unit=plan["units"][0], plan=plan, kind="agy", platform_name="linux", runner=bwrap_ok,
            )
            self.assertEqual(res["hookSupport"], "conflict-tracked-hook")
            self.assertIsNone(res["hookPath"])
            self.assertTrue(any("tracked by git" in w for w in res["warnings"]))
            self.assertEqual((wt / ".agents" / "hooks.json").read_text(encoding="utf-8"), original)

    def test_init_worktree_herdr_fallback_no_sandbox_audit_and_cli(self) -> None:
        def bwrap_ok(_cmd: list[str], _t: float, _cwd: str | None) -> tuple[int, str, str]:
            return (0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            plan_path = _init_repo_with_plan(repo)
            state_path = repo / ".orchestrator" / "state.json"
            decisions_path = repo / ".orchestrator" / "decisions.md"

            # Hydrate initial state so init_worktree also patches the unit in state.json
            event_log.locked_state_update(
                state_path,
                lambda _st: {"units": [{"id": "u02", "status": "pending"}, {"id": "u06", "status": "pending"}]},
                event_type="state.hydrate",
            )

            # 1) --use-herdr-worktree with HERDR_ENV=1 succeeds via fake herdr_runner
            herdr_calls: list[list[str]] = []

            def fake_herdr_ok(cmd: list[str], _t: float, cwd: str | None) -> tuple[int, str, str]:
                herdr_calls.append(cmd)
                idx_p = cmd.index("--path") + 1
                idx_b = cmd.index("--branch") + 1
                idx_base = cmd.index("--base") + 1
                _git(Path(cwd or str(repo)), "worktree", "add", "-b", cmd[idx_b], cmd[idx_p], cmd[idx_base])
                return (0, "ok", "")

            wt1 = root / "wt-herdr"
            r1 = safety_hooks.init_worktree(
                plan_path=plan_path, unit_id="u02", worktree=wt1, branch="slice2/u02-herdr",
                use_herdr_worktree=True, env={"HERDR_ENV": "1"}, platform_name="linux",
                herdr_runner=fake_herdr_ok, sandbox_runner=bwrap_ok,
                state_path=state_path, decisions_path=decisions_path,
            )
            self.assertTrue(r1["ok"])
            self.assertEqual(r1["worktreeMethod"], "herdr")
            self.assertIn("--no-focus", herdr_calls[0])
            self.assertIn("--trust-repository", herdr_calls[0])
            st_after = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st_after["units"][0]["branch"], "slice2/u02-herdr")

            # 2) --use-herdr-worktree with failing herdr falls back cleanly to git worktree add + --no-sandbox logs decision & event
            wt2 = root / "wt-fallback"
            r2 = safety_hooks.init_worktree(
                plan_path=plan_path, unit_id="u06", worktree=wt2, branch="slice2/u06-qa",
                kind="claude", use_herdr_worktree=True, no_sandbox=True,
                env={"HERDR_ENV": "1"}, platform_name="linux",
                herdr_runner=lambda _c, _t, _d: (1, "", "herdr daemon offline"),
                sandbox_runner=bwrap_ok,
                state_path=state_path, decisions_path=decisions_path,
            )
            self.assertTrue(r2["ok"])
            self.assertEqual(r2["worktreeMethod"], "git-fallback")
            self.assertFalse(r2["sandbox"]["enabled"])
            self.assertTrue(any("herdr worktree create failed" in w for w in r2["warnings"]))
            dec_text = decisions_path.read_text(encoding="utf-8")
            self.assertIn("SANDBOX_DISABLED", dec_text)
            self.assertIn("unit=u06", dec_text)
            events = event_log.read_events(state_path.parent / "events.jsonl")
            ev_types = [e["type"] for e in events]
            self.assertIn("sandbox.disabled", ev_types)
            self.assertIn("worktree.init", ev_types)

            # 3) CLI invocation of orch-guard.py init-worktree rejects leading '-' branch with exit 2
            bad_cli = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                    "--plan", str(plan_path), "--unit", "u02",
                    "--worktree", str(root / "wt-bad"), "--branch", "--evil",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(bad_cli.returncode, 2)

    def test_jj_secondary_workspace_without_git_and_colocated_excludes_and_toml(self) -> None:
        def bwrap_ok(_cmd: list[str], _t: float, _cwd: str | None) -> tuple[int, str, str]:
            return (0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1) Pure jj repo (NO .git anywhere) + secondary workspace with relative .jj/repo pointer
            primary = root / "jj-primary"
            jj_repo = primary / ".jj" / "repo"
            jj_repo.mkdir(parents=True)
            (jj_repo / "config.toml").write_text('[user]\nname = "Dev"\n', encoding="utf-8")

            wt = root / "jj-wt-u02"
            (wt / ".jj").mkdir(parents=True)
            (wt / "src" / "owned").mkdir(parents=True)
            (wt / ".jj" / "repo").write_text(os.path.relpath(jj_repo, wt / ".jj") + "\n", encoding="utf-8")

            plan = {
                "schemaVersion": "1.0",
                "immutablePaths": ["context/changes/s3/spec.md"],
                "units": [{"id": "u02", "mode": "write", "ownedPaths": ["src/owned/**"]}],
            }
            # Ancestor walk from nested subdir resolves pointer to primary repo root
            self.assertEqual(safety_hooks._find_repo_root(wt / "src" / "owned"), Path(os.path.realpath(str(primary))))

            res = safety_hooks.install_safety_hooks(
                worktree=wt, unit=plan["units"][0], plan=plan, kind="agy",
                platform_name="linux", runner=bwrap_ok,
                vcs_runner=lambda _c, _t, _d: (1, "", ""),
            )
            self.assertEqual(res["vcsMode"], "jj")
            self.assertIsNone(res["gitCommonDir"])
            self.assertEqual(res["jjRepoDir"], os.path.realpath(str(jj_repo)))
            self.assertTrue(res["sandbox"]["linkedWorktree"])
            self.assertEqual(res["sandbox"]["writableExtraPaths"], [os.path.realpath(str(jj_repo))])

            # Policy lands OUTSIDE secondary workspace under <primary>/.orchestrator/policies/
            pol_path = Path(res["policyPath"])
            self.assertEqual(pol_path, Path(os.path.realpath(str(primary))) / ".orchestrator" / "policies" / "unit-policy-u02.json")
            self.assertEqual(stat.S_IMODE(pol_path.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(pol_path.stat().st_mode), 0o600)

            # <primary>/.jj/repo/config.toml preserves [user], adds valid [snapshot] auto-track, and is idempotent
            toml_text = (jj_repo / "config.toml").read_text(encoding="utf-8")
            self.assertIn('[user]\nname = "Dev"', toml_text)
            self.assertIn("[snapshot]", toml_text)
            for entry in safety_hooks.EXCLUDE_ENTRIES:
                self.assertIn(entry.rstrip("/"), toml_text)
            if sys.version_info >= (3, 11):
                import tomllib

                parsed = tomllib.loads(toml_text)
                self.assertEqual(parsed["user"]["name"], "Dev")
                self.assertIn(".agents/hooks.json", parsed["snapshot"]["auto-track"])

            # Second run is 100% idempotent
            safety_hooks.ensure_jj_excludes(jj_repo)
            self.assertEqual((jj_repo / "config.toml").read_text(encoding="utf-8"), toml_text)

            # Pre-existing single-quoted auto-track merges cleanly into valid TOML
            (jj_repo / "config.toml").write_text("[snapshot]\nauto-track = \"glob:'*.rs'\"\n", encoding="utf-8")
            safety_hooks.ensure_jj_excludes(jj_repo)
            merged_toml = (jj_repo / "config.toml").read_text(encoding="utf-8")
            self.assertIn(".agents/hooks.json", merged_toml)
            if sys.version_info >= (3, 11):
                import tomllib

                self.assertIn("glob:'*.rs'", tomllib.loads(merged_toml)["snapshot"]["auto-track"])

            # Tracked hook in jj returns conflict-tracked-hook without overwriting
            (wt / ".agents" / "hooks.json").write_text('{"tracked": true}\n', encoding="utf-8")
            res_tracked = safety_hooks.install_safety_hooks(
                worktree=wt, unit=plan["units"][0], plan=plan, kind="agy",
                platform_name="linux", runner=bwrap_ok,
                vcs_runner=lambda cmd, _t, _d: (0, ".agents/hooks.json\n", "") if "file" in cmd else (1, "", ""),
            )
            self.assertEqual(res_tracked["hookSupport"], "conflict-tracked-hook")
            self.assertEqual((wt / ".agents" / "hooks.json").read_text(encoding="utf-8"), '{"tracked": true}\n')

            # 2) Colocated jj + git repo -> writableExtraPaths includes BOTH .jj/repo and .git AND both excludes updated
            coloc = root / "coloc"
            _init_repo_with_plan(coloc)
            coloc_jj_repo = coloc / ".jj" / "repo"
            coloc_jj_repo.mkdir(parents=True)
            coloc_wt = root / "coloc-wt"
            (coloc_wt / ".jj").mkdir(parents=True)
            (coloc_wt / ".jj" / "repo").write_text(str(coloc_jj_repo) + "\n", encoding="utf-8")
            res_coloc = safety_hooks.install_safety_hooks(
                worktree=coloc_wt, unit=plan["units"][0], plan=plan, kind="claude",
                platform_name="linux", runner=bwrap_ok,
            )
            self.assertEqual(res_coloc["vcsMode"], "jj")
            self.assertEqual(
                res_coloc["sandbox"]["writableExtraPaths"],
                [os.path.realpath(str(coloc_jj_repo)), os.path.realpath(str(coloc / ".git"))],
            )
            self.assertTrue((coloc / ".git" / "info" / "exclude").is_file())
            self.assertTrue((coloc_jj_repo / "config.toml").is_file())

    def test_ensure_jj_excludes_toml_safety_dotted_keys_and_triple_quoted_strings(self) -> None:
        def parse_toml(raw: str) -> dict[str, Any] | None:
            if sys.version_info >= (3, 11):
                import tomllib

                return tomllib.loads(raw)
            return None

        # _AUTO_TRACK_RE MUST reject triple-quoted basic and literal strings
        for triple_line in (
            'auto-track = """',
            "auto-track = '''",
            'auto-track = """all()"""',
            "auto-track = '''all()'''",
            'snapshot.auto-track = """',
            "snapshot.auto-track = '''all()'''",
        ):
            with self.subTest(rejected_triple=triple_line):
                self.assertIsNone(safety_hooks._AUTO_TRACK_RE.match(triple_line))

        with tempfile.TemporaryDirectory() as tmp:
            jj_repo = Path(tmp) / ".jj" / "repo"
            jj_repo.mkdir(parents=True)
            cfg = jj_repo / "config.toml"

            # 1) Top-level single-line dotted key snapshot.auto-track updates in place without adding [snapshot]
            for label, initial, expected_sub in (
                ("single_quoted_dotted", "snapshot.auto-track = 'glob:\"*.rs\"'\n\n[user]\nname = \"Dev\"\n", 'glob:"*.rs"'),
                ("double_quoted_dotted", 'snapshot.auto-track = "glob:\'*.rs\'" # keep\n\n[user]\nname = "Dev"\n', "glob:'*.rs'"),
            ):
                with self.subTest(case=label):
                    cfg.write_text(initial, encoding="utf-8")
                    safety_hooks.ensure_jj_excludes(jj_repo)
                    out = cfg.read_text(encoding="utf-8")
                    self.assertNotIn("[snapshot]", out)
                    self.assertEqual(out.count("auto-track"), 1)
                    self.assertIn(expected_sub, out)
                    for entry in safety_hooks.EXCLUDE_ENTRIES:
                        self.assertIn(entry.rstrip("/"), out)
                    if (parsed := parse_toml(out)) is not None:
                        self.assertEqual(parsed["user"]["name"], "Dev")
                        self.assertIn(expected_sub, parsed["snapshot"]["auto-track"])
                        self.assertIn(".agents/hooks.json", parsed["snapshot"]["auto-track"])
                    # Idempotent on second call
                    safety_hooks.ensure_jj_excludes(jj_repo)
                    self.assertEqual(cfg.read_text(encoding="utf-8"), out)

            # 2) Top-level dotted sibling key (snapshot.max-new-file-size) inserts dotted snapshot.auto-track, never [snapshot]
            cfg.write_text('snapshot.max-new-file-size = 1048576\n\n[user]\nname = "Dev"\n', encoding="utf-8")
            safety_hooks.ensure_jj_excludes(jj_repo)
            out_sibling = cfg.read_text(encoding="utf-8")
            self.assertNotIn("[snapshot]", out_sibling)
            self.assertIn("snapshot.auto-track = ", out_sibling)
            if (parsed := parse_toml(out_sibling)) is not None:
                self.assertEqual(parsed["snapshot"]["max-new-file-size"], 1048576)
                self.assertIn(".agents/hooks.json", parsed["snapshot"]["auto-track"])

            # 3) Multiline & single-line triple-quoted auto-track (inside [snapshot] or top-level dotted) and inline table
            #    MUST NOT be corrupted or receive a duplicate auto-track key or duplicate [snapshot] section!
            untouched_cases = (
                ("table_multiline_dq", '[snapshot]\nauto-track = """\nglob:"*.rs"\n"""\n'),
                ("table_multiline_sq", "[snapshot]\nauto-track = '''\nglob:\"*.rs\"\n'''\n"),
                ("table_singleline_dq", '[snapshot]\nauto-track = """all()"""\n'),
                ("table_singleline_sq", "[snapshot]\nauto-track = '''all()'''\n"),
                ("dotted_multiline_dq", 'snapshot.auto-track = """\nglob:"*.rs"\n"""\n'),
                ("dotted_multiline_sq", "snapshot.auto-track = '''\nglob:\"*.rs\"\n'''\n"),
                ("inline_table_snapshot", 'snapshot = { max-new-file-size = 1048576 }\n'),
            )
            for label, initial in untouched_cases:
                with self.subTest(untouched=label):
                    cfg.write_text(initial, encoding="utf-8")
                    safety_hooks.ensure_jj_excludes(jj_repo)
                    out = cfg.read_text(encoding="utf-8")
                    self.assertEqual(out, initial)
                    if (parsed := parse_toml(out)) is not None:
                        self.assertIn("snapshot", parsed)


if __name__ == "__main__":
    unittest.main()
