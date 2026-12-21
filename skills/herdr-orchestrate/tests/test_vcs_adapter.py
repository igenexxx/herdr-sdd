"""Adversarial unit, real-git, and executable fake-jj shim integration tests for vcs_adapter.py."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
ORCH_GUARD_SCRIPT = SCRIPTS_DIR / "orch-guard.py"


def _load_modules() -> tuple[Any, Any]:
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import branch_guard as bg
    import vcs_adapter as va

    return bg, va


branch_guard, vcs_adapter = _load_modules()


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr}")
    return proc


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")


# Executable stateful fake-jj shim for genuine subprocess end-to-end integration tests
_FAKE_JJ_SHIM = textwrap.dedent(r"""
    #!/usr/bin/env python3
    import difflib, hashlib, json, os, shutil, sys
    from pathlib import Path

    def resolve_jj_root(repo_arg: Path):
        jj = repo_arg / ".jj"
        entry = jj / "repo"
        if entry.is_file():
            raw = entry.read_text(encoding="utf-8").strip()
            target = Path(raw) if Path(raw).is_absolute() else (jj / raw)
            return Path(os.path.realpath(str(target))), repo_arg
        return Path(os.path.realpath(str(entry))), repo_arg

    def load_state(jj_repo: Path):
        return json.loads((jj_repo / "fake_state.json").read_text(encoding="utf-8"))

    def save_state(jj_repo: Path, st):
        (jj_repo / "fake_state.json").write_text(json.dumps(st, indent=2), encoding="utf-8")

    def next_hex(st, key):
        st[key] = int(st.get(key, 1)) + 1
        return hashlib.sha1(f"{key}:{st[key]}".encode()).hexdigest()[:12]

    def snap_tree(wt: Path):
        files = {}
        for p in sorted(wt.rglob("*")):
            if p.is_file() and ".jj" not in p.parts:
                rel = p.relative_to(wt).as_posix()
                if not rel.startswith((".orchestrator/", ".evidence/")):
                    files[rel] = p.read_text(encoding="utf-8")
        return files

    def write_tree(wt: Path, files):
        for p in sorted(wt.rglob("*"), reverse=True):
            if ".jj" in p.parts:
                continue
            rel = p.relative_to(wt).as_posix()
            if rel.startswith((".orchestrator", ".evidence", ".agents", ".claude", ".github/hooks")):
                continue
            if p.is_file() or p.is_symlink():
                p.unlink()
            elif p.is_dir():
                try:
                    p.rmdir()
                except OSError:
                    pass
        for rel, content in files.items():
            dst = wt / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(content, encoding="utf-8")

    def ancestors(st, start_cids):
        seen, stack = set(), [c for c in start_cids if c in st["commits"]]
        while stack:
            cid = stack.pop()
            if cid in seen:
                continue
            seen.add(cid)
            p = st["commits"][cid].get("parent")
            if p and p in st["commits"]:
                stack.append(p)
        return seen

    def ws_for_path(st, wt: Path):
        real = os.path.realpath(str(wt))
        for name, info in st["workspaces"].items():
            if os.path.realpath(info["path"]) == real:
                return name, info
        return "default", st["workspaces"]["default"]

    def compute_diff_map(base_files, cur_files):
        removed = {k: v for k, v in base_files.items() if k not in cur_files}
        added = {k: v for k, v in cur_files.items() if k not in base_files}
        renames = []
        used_add = set()
        for rk, rv in list(removed.items()):
            for ak, av in added.items():
                if ak not in used_add and av == rv:
                    renames.append((rk, ak))
                    used_add.add(ak)
                    del removed[rk]
                    break
        for ak in used_add:
            del added[ak]
        modified = [k for k in sorted(cur_files) if k in base_files and base_files[k] != cur_files[k]]
        return renames, sorted(removed), sorted(added), modified

    def main():
        argv = sys.argv[1:]
        repo_arg = Path.cwd()
        if len(argv) >= 2 and argv[0] == "-R":
            repo_arg = Path(argv[1])
            argv = argv[2:]
        jj_repo, wt = resolve_jj_root(repo_arg)
        st = load_state(jj_repo)
        st.setdefault("log", []).append(argv)

        if not argv:
            sys.exit(1)
        cmd = argv[0]

        if cmd == "workspace" and argv[1] == "add":
            wt_path = Path(argv[2])
            name = argv[argv.index("--name") + 1]
            base = argv[argv.index("-r") + 1].strip('"')
            base_cid = st["bookmarks"].get(base, base)
            base_files = dict(st["commits"][base_cid]["files"])
            wt_path.mkdir(parents=True, exist_ok=True)
            (wt_path / ".jj").mkdir(exist_ok=True)
            (wt_path / ".jj" / "repo").write_text(str(jj_repo) + "\n", encoding="utf-8")
            write_tree(wt_path, base_files)
            wc_cid = next_hex(st, "commit_seq")
            st["commits"][wc_cid] = {"parent": base_cid, "files": base_files, "conflict": False}
            st["workspaces"][name] = {"path": os.path.realpath(str(wt_path)), "at": wc_cid, "base": base_cid, "conflicts": []}
            op_id = next_hex(st, "op_seq")
            st["op_id"] = op_id
            st["op_history"][op_id] = json.loads(json.dumps({
                "bookmarks": st["bookmarks"], "commits": st["commits"], "workspaces": st["workspaces"],
            }))
            save_state(jj_repo, st)
            return

        if cmd == "workspace" and argv[1] == "forget":
            name = argv[2]
            if name not in st["workspaces"]:
                print(f"No such workspace: {name}", file=sys.stderr)
                sys.exit(1)
            del st["workspaces"][name]
            st["op_id"] = next_hex(st, "op_seq")
            save_state(jj_repo, st)
            return

        ws_name, ws = ws_for_path(st, wt)

        if cmd == "log":
            rev = argv[argv.index("-r") + 1]
            if "~ ::@" in rev:
                base = rev.split("~ ::@", 1)[0].strip().strip('"')
                base_cid = st["bookmarks"].get(base, base)
                if base_cid not in ancestors(st, [ws["at"]]):
                    print(base_cid)
            elif "& conflict()" in rev:
                cids = list(ws.get("conflict_commits", []))
                if ws.get("conflicts"):
                    cids.append(ws["at"])
                for cid in dict.fromkeys(cids):
                    print(cid)
            elif rev == "@-":
                print(ws["base"])
            elif "..@" in rev:
                target = rev.split("..@", 1)[0].strip().lstrip("(").strip().strip('"')
                target_cid = st["bookmarks"].get(target, target)
                target_anc = ancestors(st, [target_cid])
                desc, cur = [], ws["at"]
                while cur and cur in st["commits"] and cur not in target_anc:
                    desc.append(cur)
                    cur = st["commits"][cur].get("parent")
                if "~ ::(" in rev:
                    prot_roots = []
                    if "immutable()" in rev:
                        prot_roots.extend(st.get("immutable", []))
                    if "bookmarks()" in rev:
                        prot_roots.extend(st.get("bookmarks", {}).values())
                    if "remote_bookmarks()" in rev:
                        prot_roots.extend(st.get("remote_bookmarks", {}).values())
                    if "working_copies() ~ @" in rev:
                        prot_roots.extend(info["at"] for n, info in st["workspaces"].items() if n != ws_name)
                    protected = ancestors(st, prot_roots)
                    desc = [cid for cid in desc if cid not in protected]
                for cid in desc:
                    print(cid)
            else:
                target = rev.strip().strip('"')
                cid = st["bookmarks"].get(target, target)
                if cid in st["commits"]:
                    print(cid)
                else:
                    print(f"Revision {target} not found", file=sys.stderr)
                    sys.exit(1)
            save_state(jj_repo, st)
            return

        if cmd == "rebase":
            dst = argv[argv.index("-d") + 1].strip('"')
            dst_cid = st["bookmarks"].get(dst, dst)
            ws["base"] = dst_cid
            st["commits"][ws["at"]]["parent"] = dst_cid
            st["op_id"] = next_hex(st, "op_seq")
            save_state(jj_repo, st)
            return

        if cmd == "diff" and "--summary" in argv:
            rev = argv[argv.index("-r") + 1]
            base = rev.split("..@", 1)[0].strip().strip('"')
            base_cid = st["bookmarks"].get(base, base)
            base_files = st["commits"][base_cid]["files"]
            cur_files = snap_tree(wt)
            renames, removed, added, modified = compute_diff_map(base_files, cur_files)
            for old_p, new_p in renames:
                print(f"R {old_p} => {new_p}")
            for p in removed:
                print(f"D {p}")
            for p in added:
                print(f"A {p}")
            for p in modified:
                print(f"M {p}")
            # Simulate jj auto-snapshot including excluded hook/orchestrator entries to verify adapter filters them
            if (wt / ".agents" / "hooks.json").is_file():
                print("A .agents/hooks.json")
            if (wt / ".orchestrator").is_dir():
                print("A .orchestrator/report-u01-dev.md")
            save_state(jj_repo, st)
            return

        if cmd == "diff" and "--git" in argv:
            rev = argv[argv.index("-r") + 1]
            base = rev.split("..@", 1)[0].strip().strip('"')
            base_cid = st["bookmarks"].get(base, base)
            base_files = st["commits"][base_cid]["files"]
            cur_files = snap_tree(wt)
            req = set(argv[argv.index("--") + 1 :]) if "--" in argv else set()
            renames, removed, added, modified = compute_diff_map(base_files, cur_files)
            for old_p, new_p in renames:
                if not req or old_p in req or new_p in req:
                    print(f"diff --git a/{old_p} b/{new_p}\nrename from {old_p}\nrename to {new_p}")
            for p in removed:
                if not req or p in req:
                    lines = base_files[p].splitlines()
                    print(f"diff --git a/{p} b/{p}\n--- a/{p}\n+++ /dev/null\n@@ -1,{len(lines)} +0,0 @@")
                    for ln in lines:
                        print(f"-{ln}")
            for p in added:
                if not req or p in req:
                    lines = cur_files[p].splitlines()
                    print(f"diff --git a/{p} b/{p}\n--- /dev/null\n+++ b/{p}\n@@ -0,0 +1,{len(lines)} @@")
                    for ln in lines:
                        print(f"+{ln}")
            for p in modified:
                if not req or p in req:
                    print(f"diff --git a/{p} b/{p}")
                    diff_lines = list(difflib.unified_diff(
                        base_files[p].splitlines(), cur_files[p].splitlines(),
                        fromfile=f"a/{p}", tofile=f"b/{p}", n=0, lineterm="",
                    ))
                    for ln in diff_lines:
                        print(ln)
            save_state(jj_repo, st)
            return

        if cmd == "file" and argv[1] == "show":
            rev = argv[argv.index("-r") + 1].strip('"')
            if "--" in argv:
                path = argv[argv.index("--") + 1]
            else:
                path = argv[-1]
                if path.startswith("-"):
                    print(f"Unexpected flag: {path}", file=sys.stderr)
                    sys.exit(2)
            cid = st["bookmarks"].get(rev, rev)
            content = st["commits"][cid]["files"].get(path)
            if content is None:
                print(f"No such path: {path}", file=sys.stderr)
                sys.exit(1)
            sys.stdout.write(content)
            save_state(jj_repo, st)
            return

        if cmd == "file" and argv[1] == "list":
            path = argv[-1]
            base_files = st["commits"][ws["base"]]["files"]
            if path in base_files:
                print(path)
            save_state(jj_repo, st)
            return

        if cmd == "resolve" and "--list" in argv:
            conflicts = ws.get("conflicts", [])
            if not conflicts:
                print("Error: No conflicts found at this revision", file=sys.stderr)
                save_state(jj_repo, st)
                sys.exit(1)
            for c in conflicts:
                print(f"{c}    2-sided conflict")
            save_state(jj_repo, st)
            return

        if cmd == "op" and argv[1] == "log":
            print(st["op_id"])
            save_state(jj_repo, st)
            return

        if cmd == "op" and argv[1] == "restore":
            op_id = argv[2]
            if op_id not in st["op_history"]:
                print(f"Unknown op {op_id}", file=sys.stderr)
                sys.exit(1)
            snap = json.loads(json.dumps(st["op_history"][op_id]))
            st["bookmarks"] = snap["bookmarks"]
            st["commits"] = snap["commits"]
            st["workspaces"] = snap["workspaces"]
            for info in st["workspaces"].values():
                wdir = Path(info["path"])
                if wdir.is_dir():
                    write_tree(wdir, st["commits"][info["at"]]["files"])
            st["op_id"] = next_hex(st, "op_seq")
            st["restored_op"] = op_id
            save_state(jj_repo, st)
            return

        if cmd == "new":
            target = argv[1].strip('"')
            cid = st["bookmarks"].get(target, target)
            if cid not in st["commits"]:
                print(f"Unknown target {target}", file=sys.stderr)
                sys.exit(1)
            base_files = dict(st["commits"][cid]["files"])
            write_tree(wt, base_files)
            new_cid = next_hex(st, "commit_seq")
            st["commits"][new_cid] = {"parent": cid, "files": base_files, "conflict": False}
            ws["at"] = new_cid
            ws["base"] = cid
            ws["conflicts"] = []
            ws["conflict_commits"] = []
            ws["local_commits"] = [new_cid]
            st["op_id"] = next_hex(st, "op_seq")
            save_state(jj_repo, st)
            return

        if cmd == "abandon":
            for cid in argv[1:]:
                st.setdefault("abandoned", []).append(cid)
                st["commits"].pop(cid, None)
            save_state(jj_repo, st)
            return

        print(f"Unsupported fake jj args: {argv}", file=sys.stderr)
        sys.exit(2)

    if __name__ == "__main__":
        main()
""").lstrip()


def _create_fake_jj_env(root: Path, base_files: dict[str, str]) -> tuple[Path, Path, dict[str, str]]:
    """Create executable fake `jj` shim on PATH + primary jj repo with initial commit."""
    bin_dir = root / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    shim = bin_dir / "jj"
    shim.write_text(_FAKE_JJ_SHIM, encoding="utf-8")
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    repo = root / "repo"
    jj_repo = repo / ".jj" / "repo"
    jj_repo.mkdir(parents=True, exist_ok=True)
    for rel, content in base_files.items():
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")

    init_cid = "aaaa11110000"
    init_op = "deadbeef0001"
    state = {
        "commit_seq": 1,
        "op_seq": 1,
        "op_id": init_op,
        "bookmarks": {"main": init_cid},
        "commits": {init_cid: {"parent": None, "files": dict(base_files), "conflict": False}},
        "workspaces": {"default": {"path": os.path.realpath(str(repo)), "at": init_cid, "base": init_cid, "conflicts": []}},
        "op_history": {
            init_op: {
                "bookmarks": {"main": init_cid},
                "commits": {init_cid: {"parent": None, "files": dict(base_files), "conflict": False}},
                "workspaces": {"default": {"path": os.path.realpath(str(repo)), "at": init_cid, "base": init_cid, "conflicts": []}},
            },
        },
        "log": [],
        "abandoned": [],
    }
    (jj_repo / "fake_state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
    return repo, jj_repo, env


class VcsAdapterTest(unittest.TestCase):
    def test_detect_vcs_mode_and_strict_ref_op_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git_repo = root / "git_only"
            (git_repo / ".git").mkdir(parents=True)
            coloc = root / "colocated"
            (coloc / ".git").mkdir(parents=True)
            (coloc / ".jj" / "repo").mkdir(parents=True)
            jj_sec = root / "jj_secondary"
            (jj_sec / ".jj").mkdir(parents=True)
            (jj_sec / ".jj" / "repo").write_text(str(coloc / ".jj" / "repo") + "\n", encoding="utf-8")
            nested = jj_sec / "src" / "sub"
            nested.mkdir(parents=True)
            bare = root / "bare"
            bare.mkdir()

            self.assertEqual(vcs_adapter.detect_vcs_mode(git_repo, "auto"), "git")
            self.assertEqual(vcs_adapter.detect_vcs_mode(coloc, "auto"), "jj")
            self.assertEqual(vcs_adapter.detect_vcs_mode(jj_sec, "auto"), "jj")
            self.assertEqual(vcs_adapter.detect_vcs_mode(nested, "auto"), "jj")
            self.assertEqual(vcs_adapter.detect_vcs_mode(bare, "auto"), "git")
            self.assertEqual(vcs_adapter.detect_vcs_mode(coloc, "git"), "git")
            self.assertEqual(vcs_adapter.detect_vcs_mode(git_repo, "jj"), "jj")

            for bad_mode in ("svn", "hg", "", "   "):
                with self.subTest(bad_mode=bad_mode), self.assertRaises(ValueError):
                    vcs_adapter.detect_vcs_mode(git_repo, bad_mode)

            # find_repo_root resolves secondary jj pointer to primary repo
            self.assertEqual(vcs_adapter.find_repo_root(nested), Path(os.path.realpath(str(coloc))))

        # Strict ref validation rejects revset/flag injection
        for ok_ref in ("main", "slice3/u02", "origin/main", "v1.2.3_rc-1", "deadbeef"):
            self.assertEqual(vcs_adapter.validate_vcs_ref(ok_ref), ok_ref)
        for bad_ref in ("", " ", "-f", "--all", "..", "a..b", 'main" | all()', "a;rm -rf /", "a b", "/abs", "a/", "a//b", ".", "a" * 129):
            with self.subTest(bad_ref=bad_ref), self.assertRaises(ValueError):
                vcs_adapter.validate_vcs_ref(bad_ref)

        # Strict op_id validation (4..128 lowercase hex)
        self.assertEqual(vcs_adapter.validate_op_id("deadbeef01"), "deadbeef01")
        for bad_op in ("", "abc", "DEADBEEF", "zzzz", "abc;rm", "--op", "a" * 129):
            with self.subTest(bad_op=bad_op), self.assertRaises(ValueError):
                vcs_adapter.validate_op_id(bad_op)

    def test_git_vcs_adapter_end_to_end_real_repo_and_cli_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            wt = root / "wt-u01"
            _init_git_repo(repo)
            (repo / "src").mkdir()
            (repo / "src" / "app.py").write_text("v = 1\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "init")

            adapter = vcs_adapter.create_vcs_adapter(repo, "auto")
            self.assertIsInstance(adapter, vcs_adapter.GitVcsAdapter)
            adapter.create_workspace(repo, wt, "slice3/u01", "main")
            self.assertTrue(adapter.is_rebased(wt, "main"))

            snap0 = adapter.snapshot_op(wt)
            self.assertEqual(snap0["vcsMode"], "git")
            base_sha = snap0["commit"]

            # Edit & commit in worktree
            (wt / "src" / "app.py").write_text("v = 2\n", encoding="utf-8")
            (wt / ".orchestrator").mkdir()
            (wt / ".orchestrator" / "brief.md").write_text("ignored\n", encoding="utf-8")
            self.assertEqual(adapter.dirty_files(wt), ["src/app.py"])
            _git(wt, "commit", "-am", "v2")
            self.assertEqual(adapter.dirty_files(wt), [])
            self.assertEqual(adapter.changed_files(wt, "main"), ["src/app.py"])
            self.assertIn("+v = 2", adapter.unified_diff(wt, "main", ["src/app.py"]))

            # Move main -> stale -> rebase
            (repo / "README.md").write_text("main moved\n", encoding="utf-8")
            _git(repo, "add", "README.md")
            _git(repo, "commit", "-m", "main moved")
            self.assertFalse(adapter.is_rebased(wt, "main"))
            adapter.rebase(wt, "main")
            self.assertTrue(adapter.is_rebased(wt, "main"))

            # Rollback rejects bogus commit and --global-op, succeeds on valid commit via CLI
            with self.assertRaises(vcs_adapter.VcsError):
                adapter.rollback(wt, "nonexistentref123")
            with self.assertRaises(ValueError):
                adapter.rollback(wt, base_sha, global_op=True)

            bad_cli = subprocess.run(
                [sys.executable, str(ORCH_GUARD_SCRIPT), "vcs-rollback", "--worktree", str(wt), "--target", "bogusref999"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(bad_cli.returncode, 2)
            self.assertFalse(json.loads(bad_cli.stdout)["ok"])

            ok_cli = subprocess.run(
                [sys.executable, str(ORCH_GUARD_SCRIPT), "vcs-rollback", "--worktree", str(wt), "--target", base_sha],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(ok_cli.returncode, 0, ok_cli.stdout + ok_cli.stderr)
            rb = json.loads(ok_cli.stdout)
            self.assertEqual(rb["vcsMode"], "git")
            self.assertFalse(rb["globalOp"])
            self.assertEqual((wt / "src" / "app.py").read_text(encoding="utf-8"), "v = 1\n")

            adapter.remove_workspace(repo, wt, "slice3/u01")
            self.assertFalse(wt.exists())

    def test_jj_adapter_braced_renames_copies_conflicts_and_unsafe_remove_guard(self) -> None:
        # Unit-level check of braced rename/copy parsing & unsafe remove_workspace refusal
        def runner(cmd: list[str], _t: float, _c: str | None) -> tuple[int, str, str]:
            if "diff" in cmd and "--summary" in cmd:
                summary = (
                    "M src/app.py\nR tests/{test_old.py => old_notes.txt}\nC pkg/{a.py => b.py}\n"
                    "A .agents/hooks.json\nA .orchestrator/state.json\nA .evidence/g3.txt\n"
                )
                return (0, summary, "")
            if "conflict()" in " ".join(cmd):
                return (0, "abc12345\n", "")
            if "resolve" in cmd:
                return (1, "", "Error: No conflicts found at this revision")
            return (0, "", "")

        adapter = vcs_adapter.JjVcsAdapter(runner=runner)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            changed = adapter.changed_files(repo, "main")
            self.assertEqual(changed, ["src/app.py", "tests/test_old.py", "tests/old_notes.txt", "pkg/a.py", "pkg/b.py"])

            # Ancestor conflict caught even when jj resolve --list exits 1 with "No conflicts"
            self.assertEqual(adapter.dirty_files(repo, "main"), ["conflict:abc12345"])

            # Unsafe remove_workspace targets refused before invoking jj
            for bad_wt in (repo, root, Path("/"), Path.home()):
                with self.subTest(bad_wt=bad_wt), self.assertRaises(vcs_adapter.VcsError):
                    adapter.remove_workspace(repo, bad_wt, "u01")

    def test_fake_jj_shim_full_parallel_workspaces_verify_rename_conflict_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan_rel = "context/changes/2026-12-20-s3/plan.json"
            base_plan = {
                "schemaVersion": "1.0",
                "changeSlug": "2026-12-20-s3",
                "tier": "M",
                "baseBranch": "main",
                "defaultKind": "agy",
                "vcsMode": "jj",
                "immutablePaths": ["context/changes/2026-12-20-s3/spec.md"],
                "units": [
                    {"id": "u01", "title": "Unit 1", "role": "dev-back", "mode": "write", "dependsOn": [], "ownedPaths": ["src/u01/**", "tests/**"], "readRoute": [], "verifyCmds": ["true"]},
                    {"id": "u02", "title": "Unit 2", "role": "dev-back", "mode": "write", "dependsOn": [], "ownedPaths": ["src/u02/**"], "readRoute": [], "verifyCmds": ["true"]},
                ],
            }
            base_files = {
                "src/u01/core.py": "x = 1\n",
                "src/u02/core.py": "y = 1\n",
                "tests/test_old.py": "def test_keep_me():\n    assert True\n",
                "context/changes/2026-12-20-s3/spec.md": "# Spec\n",
                plan_rel: json.dumps(base_plan),
            }
            repo, jj_repo, env = _create_fake_jj_env(root, base_files)
            plan_path = repo / plan_rel
            state_path = repo / ".orchestrator" / "state.json"
            wt1, wt2 = root / "wt-u01", root / "wt-u02"

            # 1) Create TWO parallel jj workspaces via real CLI subprocess (init-worktree --vcs-mode auto)
            for uid, wt, br in (("u01", wt1, "slice3/u01"), ("u02", wt2, "slice3/u02")):
                p = subprocess.run(
                    [
                        sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                        "--plan", str(plan_path), "--unit", uid,
                        "--worktree", str(wt), "--branch", br, "--vcs-mode", "auto",
                        "--no-sandbox", "--skip-capacity-check", "--state", str(state_path),
                    ],
                    env=env, capture_output=True, text=True, check=False,
                )
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                out = json.loads(p.stdout)
                self.assertEqual(out["vcsMode"], "jj")
                self.assertEqual(out["worktreeMethod"], "jj")
                self.assertTrue((wt / ".agents" / "hooks.json").is_file())
            self.assertTrue((jj_repo / "config.toml").is_file())

            # Snapshot base commit & global op_id right after creating both workspaces
            adapter = vcs_adapter.JjVcsAdapter(
                runner=lambda cmd, t, cwd: vcs_adapter.exec_vcs_cmd(
                    [str(root / "bin" / "jj") if cmd[0] == "jj" else cmd[0], *cmd[1:]], timeout=t, cwd=cwd,
                ),
            )
            snap1 = adapter.snapshot_op(wt1)
            self.assertEqual(snap1["commit"], "aaaa11110000")
            global_op_before_edits = snap1["opId"]

            # 2) Valid owned edits in both parallel workspaces -> verify-branch passes & filters .agents/hooks.json
            (wt1 / "src" / "u01" / "core.py").write_text("x = 2\n", encoding="utf-8")
            (wt2 / "src" / "u02" / "core.py").write_text("y = 2\n", encoding="utf-8")
            vb_ok = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "verify-branch",
                    "--base", "main", "--worktree", str(wt1), "--plan", str(plan_path),
                    "--unit", "u01", "--vcs-mode", "auto",
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(vb_ok.returncode, 0, vb_ok.stdout + vb_ok.stderr)
            vb_json = json.loads(vb_ok.stdout)
            self.assertEqual(vb_json["vcsMode"], "jj")
            self.assertEqual(vb_json["changedFiles"], ["src/u01/core.py"])
            self.assertEqual(vb_json["violations"], [])

            # 3) Pure test-file rename (tests/test_old.py -> tests/old_notes.txt) caught via jj file show synthesis!
            (wt1 / "tests" / "test_old.py").rename(wt1 / "tests" / "old_notes.txt")
            vb_ren = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "verify-branch",
                    "--base", "main", "--worktree", str(wt1), "--plan", str(plan_path),
                    "--unit", "u01", "--vcs-mode", "jj",
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(vb_ren.returncode, 1)
            ren_codes = {v["code"] for v in json.loads(vb_ren.stdout)["violations"]}
            self.assertIn("TEST_DELETED", ren_codes)
            (wt1 / "tests" / "old_notes.txt").rename(wt1 / "tests" / "test_old.py")

            # 4) Unresolved conflict caught as DIRTY_WORKTREE; stale main caught as REBASE_REQUIRED -> rebase fixes it
            fake_st = json.loads((jj_repo / "fake_state.json").read_text(encoding="utf-8"))
            fake_st["workspaces"]["slice3/u01"]["conflicts"] = ["src/u01/core.py"]
            (jj_repo / "fake_state.json").write_text(json.dumps(fake_st), encoding="utf-8")
            vb_conf = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "verify-branch",
                    "--base", "main", "--worktree", str(wt1), "--plan", str(plan_path), "--unit", "u01",
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(vb_conf.returncode, 1)
            self.assertIn("DIRTY_WORKTREE", {v["code"] for v in json.loads(vb_conf.stdout)["violations"]})

            # Clear conflict, advance main bookmark -> REBASE_REQUIRED -> rebase -> clean
            fake_st = json.loads((jj_repo / "fake_state.json").read_text(encoding="utf-8"))
            fake_st["workspaces"]["slice3/u01"]["conflicts"] = []
            fake_st["commits"]["bbbb22220000"] = {"parent": "aaaa11110000", "files": dict(base_files), "conflict": False}
            fake_st["bookmarks"]["main"] = "bbbb22220000"
            (jj_repo / "fake_state.json").write_text(json.dumps(fake_st), encoding="utf-8")
            self.assertFalse(adapter.is_rebased(wt1, "main"))
            adapter.rebase(wt1, "main")
            self.assertTrue(adapter.is_rebased(wt1, "main"))

            # 5) Workspace-isolated rollback after rebase onto new main (c0 -> c1_main -> c2_wt)
            #    MUST abandon ONLY c2_wt, leaving c1_main (main bookmark) and sibling wt2 intact!
            fake_before_iso = json.loads((jj_repo / "fake_state.json").read_text(encoding="utf-8"))
            wt1_commit_before_rb = fake_before_iso["workspaces"]["slice3/u01"]["at"]
            rb_iso = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "vcs-rollback",
                    "--worktree", str(wt1), "--target", "aaaa11110000", "--vcs-mode", "auto",
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(rb_iso.returncode, 0, rb_iso.stdout + rb_iso.stderr)
            rb_iso_json = json.loads(rb_iso.stdout)
            self.assertTrue(rb_iso_json["ok"])
            self.assertEqual(rb_iso_json["vcsMode"], "jj")
            self.assertFalse(rb_iso_json["globalOp"])
            self.assertEqual((wt1 / "src" / "u01" / "core.py").read_text(encoding="utf-8"), "x = 1\n")
            # Sibling wt2 MUST still have its edit!
            self.assertEqual((wt2 / "src" / "u02" / "core.py").read_text(encoding="utf-8"), "y = 2\n")
            fake_after_iso = json.loads((jj_repo / "fake_state.json").read_text(encoding="utf-8"))
            self.assertEqual(fake_after_iso["abandoned"], [wt1_commit_before_rb])
            self.assertIn("bbbb22220000", fake_after_iso["commits"])
            self.assertNotIn("bbbb22220000", fake_after_iso["abandoned"])
            expected_rev = '("aaaa11110000"..@) ~ ::(immutable() | bookmarks() | remote_bookmarks() | (working_copies() ~ @))'
            self.assertTrue(
                any(entry[:2] == ["log", "--no-graph"] and expected_rev in entry for entry in fake_after_iso["log"]),
                fake_after_iso["log"],
            )
            # Also verify _show_del passed "--" before path during step 3 rename synthesis
            self.assertTrue(
                any(entry[:2] == ["file", "show"] and "--" in entry and entry[entry.index("--") + 1] == "tests/test_old.py" for entry in fake_after_iso["log"]),
                fake_after_iso["log"],
            )

            # 6) Explicit --global-op REFUSED when sibling unit u02 is active in state.json!
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(
                json.dumps({
                    "units": [
                        {"id": "u01", "status": "failed", "worktree": str(wt1)},
                        {"id": "u02", "status": "running", "worktree": str(wt2)},
                    ],
                }),
                encoding="utf-8",
            )
            rb_refused = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "vcs-rollback",
                    "--worktree", str(wt1), "--target", global_op_before_edits,
                    "--global-op", "--state", str(state_path),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(rb_refused.returncode, 2)
            self.assertIn("sibling active", json.loads(rb_refused.stdout)["error"].lower())

            # 7) Once sibling u02 is merged, --global-op invokes jj op restore <op_id> and succeeds!
            state_path.write_text(
                json.dumps({
                    "units": [
                        {"id": "u01", "status": "failed", "worktree": str(wt1)},
                        {"id": "u02", "status": "merged", "worktree": str(wt2)},
                    ],
                }),
                encoding="utf-8",
            )
            rb_glob = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "vcs-rollback",
                    "--worktree", str(wt1), "--target", global_op_before_edits,
                    "--global-op", "--state", str(state_path),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(rb_glob.returncode, 0, rb_glob.stdout + rb_glob.stderr)
            rb_glob_json = json.loads(rb_glob.stdout)
            self.assertTrue(rb_glob_json["ok"])
            self.assertTrue(rb_glob_json["globalOp"])
            self.assertEqual(rb_glob_json["target"], global_op_before_edits)
            fake_after_glob = json.loads((jj_repo / "fake_state.json").read_text(encoding="utf-8"))
            self.assertEqual(fake_after_glob.get("restored_op"), global_op_before_edits)

            # 8) remove_workspace forgets and deletes wt1 safely
            adapter.remove_workspace(repo, wt1, "slice3/u01")
            self.assertFalse(wt1.exists())

    def test_jj_resolve_missing_repo_dir_show_del_separator_and_rollback_protects_shared_ancestors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1) Primary workspace with .jj/ directory but missing .jj/repo directory -> VcsError
            primary_broken = root / "primary_broken"
            (primary_broken / ".jj").mkdir(parents=True)
            with self.assertRaises(vcs_adapter.VcsError) as ctx_pri:
                vcs_adapter.resolve_jj_repo_dir(primary_broken)
            self.assertIn("Missing .jj/repo directory", str(ctx_pri.exception))

            # 2) Secondary workspace with .jj/repo pointer targeting nonexistent directory -> VcsError
            sec_broken = root / "sec_broken"
            (sec_broken / ".jj").mkdir(parents=True)
            (sec_broken / ".jj" / "repo").write_text(str(root / "ghost" / ".jj" / "repo") + "\n", encoding="utf-8")
            with self.assertRaises(vcs_adapter.VcsError) as ctx_sec:
                vcs_adapter.resolve_jj_repo_dir(sec_broken)
            self.assertIn("Missing .jj/repo directory", str(ctx_sec.exception))

            # 3) _show_del passes "--" before path even for dash-prefixed filenames
            seen_cmds: list[list[str]] = []

            def capture_runner(cmd: list[str], _t: float, _c: str | None) -> tuple[int, str, str]:
                seen_cmds.append(cmd)
                return (0, "def test_dash():\n    assert True\n", "")

            unit_adapter = vcs_adapter.JjVcsAdapter(runner=capture_runner)
            diff_out = unit_adapter._show_del(root, "main", "-weird_test.py")
            self.assertIn("--- a/-weird_test.py", diff_out)
            self.assertEqual(seen_cmds[0], ["jj", "-R", str(root), "file", "show", "-r", '"main"', "--", "-weird_test.py"])

            # 4) Rebase chain c0 -> c1_main -> c2_sibling_shared -> c3_wt: rollback protects both main & sibling/immutable commits
            repo, jj_repo, _env = _create_fake_jj_env(root, {"src/a.py": "v = 0\n"})
            wt1, wt2 = root / "wt1", root / "wt2"
            shim_adapter = vcs_adapter.JjVcsAdapter(
                runner=lambda cmd, t, cwd: vcs_adapter.exec_vcs_cmd(
                    [str(root / "bin" / "jj") if cmd[0] == "jj" else cmd[0], *cmd[1:]], timeout=t, cwd=cwd,
                ),
            )
            shim_adapter.create_workspace(repo, wt1, "u01", "main")
            shim_adapter.create_workspace(repo, wt2, "u02", "main")

            # Construct c0 (aaaa11110000) -> c1_main -> c_sib_shared (parent of wt2) -> c2_wt (wt1)
            st = json.loads((jj_repo / "fake_state.json").read_text(encoding="utf-8"))
            c0 = "aaaa11110000"
            c1_main = "1111bbbb0000"
            c_sib = "2222cccc0000"
            c2_wt = st["workspaces"]["u01"]["at"]
            st["commits"][c1_main] = {"parent": c0, "files": {"src/a.py": "v = 1\n"}, "conflict": False}
            st["commits"][c_sib] = {"parent": c1_main, "files": {"src/a.py": "v = 1\n"}, "conflict": False}
            st["bookmarks"]["main"] = c1_main
            st["commits"][st["workspaces"]["u02"]["at"]]["parent"] = c_sib
            st["commits"][c2_wt]["parent"] = c_sib
            (jj_repo / "fake_state.json").write_text(json.dumps(st, indent=2), encoding="utf-8")

            res = shim_adapter.rollback(wt1, c0)
            self.assertTrue(res["ok"])
            st_after = json.loads((jj_repo / "fake_state.json").read_text(encoding="utf-8"))
            self.assertEqual(st_after["abandoned"], [c2_wt])
            self.assertIn(c1_main, st_after["commits"])
            self.assertIn(c_sib, st_after["commits"])
            self.assertNotIn(c2_wt, st_after["commits"])


if __name__ == "__main__":
    unittest.main()
