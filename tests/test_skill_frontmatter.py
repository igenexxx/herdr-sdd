"""Validate agentskills.io SKILL.md frontmatter and cross-manifest version parity."""

from __future__ import annotations

import ast
import json
import os
import re
import unittest
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from plugin.toml_subset import load_toml_file, parse_toml_subset

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / "skills"
EXPECTED_SKILLS: tuple[str, ...] = (
    "herdr-hud",
    "herdr-orchestrate",
    "repo-context",
    "interactive-architecture-guide",
)
EXPECTED_ORCHESTRATE_REFS: tuple[str, ...] = (
    "model-routing-and-subagents.md",
    "safety-hooks-and-worktrees.md",
    "phase-playbooks.md",
)
EXPECTED_VERSION = "2.0.0"
EXPECTED_AUTHOR = "igenexxx"
EXPECTED_LICENSE = "MIT"
MAX_SKILL_MD_BYTES = 24_000
SKILL_NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
TOP_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+):(?:\s*(.*))?$")
NESTED_KEY_RE = re.compile(r"^([ \t]+)([A-Za-z0-9_-]+):(?:\s*(.*))?$")
BLOCK_SCALAR_RE = re.compile(r"^([>|])([-+])?$")
INT_RE = re.compile(r"^[+-]?(?:0|[1-9][0-9]*)$")
FLOAT_RE = re.compile(r"^[+-]?(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$")
MAX_NAME_LEN = 64
MAX_DESCRIPTION_LEN = 1024
MAX_COMPATIBILITY_LEN = 500


def _parse_yaml_scalar(raw: str) -> Any:
    """Parse a YAML scalar without PyYAML, distinguishing quoted strings from typed literals."""
    val = raw.strip()
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return val[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return val[1:-1].replace("''", "'")
    low = val.lower()
    if low in ("null", "~"):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if INT_RE.match(val):
        return int(val)
    if FLOAT_RE.match(val):
        return float(val)
    if (val.startswith("[") and val.endswith("]")) or (val.startswith("{") and val.endswith("}")):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return [item.strip() for item in val[1:-1].split(",") if item.strip()] if val.startswith("[") else {}
    return val


def _fold_block_lines(lines: list[str], style: str, chomp: str) -> str:
    """Decode a YAML literal (|) or folded (>) block scalar."""
    non_empty = [line for line in lines if line.strip()]
    if not non_empty:
        return ""
    indent = min(len(line) - len(line.lstrip(" ")) for line in non_empty)
    stripped = [line[indent:] if len(line) >= indent else "" for line in lines]

    trailing_blanks = 0
    while stripped and stripped[-1] == "":
        stripped.pop()
        trailing_blanks += 1

    if style == "|":
        body = "\n".join(stripped)
    else:
        parts: list[str] = []
        idx = 0
        while idx < len(stripped):
            line = stripped[idx]
            if line == "":
                parts.append("\n")
                idx += 1
                continue
            parts.append(line)
            if idx + 1 < len(stripped):
                next_line = stripped[idx + 1]
                if next_line == "" or line.startswith((" ", "\t")) or next_line.startswith((" ", "\t")):
                    parts.append("\n")
                else:
                    parts.append(" ")
            idx += 1
        body = "".join(parts)

    if chomp == "-":
        return body
    if chomp == "+":
        return body + "\n" * (1 + trailing_blanks)
    return f"{body}\n"


def parse_frontmatter(markdown_text: str) -> dict[str, Any]:
    """Extract and parse top-level YAML frontmatter using Python stdlib only."""
    normalized = markdown_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if not lines or lines[0].strip() != "---":
        raise ValueError("SKILL.md must begin with a '---' YAML frontmatter delimiter")

    end_idx = next((i for i in range(1, len(lines)) if lines[i].strip() in ("---", "...")), None)
    if end_idx is None:
        raise ValueError("Missing closing '---' YAML frontmatter delimiter")

    fm_lines = lines[1:end_idx]
    result: dict[str, Any] = {}
    idx = 0
    while idx < len(fm_lines):
        raw_line = fm_lines[idx]
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            idx += 1
            continue
        top_match = TOP_KEY_RE.match(raw_line)
        if not top_match:
            raise ValueError(f"Invalid frontmatter line {idx + 2}: {raw_line!r}")

        key = top_match.group(1)
        rest = (top_match.group(2) or "").strip()
        block_match = BLOCK_SCALAR_RE.match(rest)
        if block_match:
            style, chomp = block_match.group(1), block_match.group(2) or ""
            idx += 1
            block_lines: list[str] = []
            while idx < len(fm_lines):
                cand = fm_lines[idx]
                if cand.strip() == "" or cand.startswith((" ", "\t")):
                    block_lines.append(cand)
                    idx += 1
                else:
                    break
            result[key] = _fold_block_lines(block_lines, style, chomp)
        elif rest == "":
            idx += 1
            nested_map: dict[str, Any] = {}
            base_indent: int | None = None
            while idx < len(fm_lines):
                cand = fm_lines[idx]
                if not cand.strip() or cand.lstrip().startswith("#"):
                    idx += 1
                    continue
                if not cand.startswith((" ", "\t")):
                    break
                nested_match = NESTED_KEY_RE.match(cand)
                if not nested_match:
                    raise ValueError(f"Malformed nested mapping entry under '{key}': {cand!r}")
                indent_len = len(nested_match.group(1))
                if base_indent is None:
                    base_indent = indent_len
                elif indent_len != base_indent:
                    raise ValueError(f"Inconsistent indentation under '{key}': {cand!r}")
                nkey = nested_match.group(2)
                nval = (nested_match.group(3) or "").strip()
                if nval == "":
                    raise ValueError(f"Empty or nested non-scalar value under '{key}.{nkey}'")
                nested_map[nkey] = _parse_yaml_scalar(nval)
                idx += 1
            result[key] = nested_map
        else:
            result[key] = _parse_yaml_scalar(rest)
            idx += 1
    return result


def validate_skill_frontmatter(fm: Mapping[str, Any], expected_name: str) -> list[str]:
    """Validate parsed SKILL.md frontmatter against the agentskills.io contract."""
    errors: list[str] = []

    name = fm.get("name")
    if not isinstance(name, str) or not name:
        errors.append("name must be a non-empty string")
    else:
        if len(name) > MAX_NAME_LEN or not SKILL_NAME_RE.match(name) or "--" in name:
            errors.append(f"name {name!r} violates agentskills.io slug format/length (<= {MAX_NAME_LEN})")
        if name != expected_name:
            errors.append(f"name {name!r} does not match parent directory {expected_name!r}")

    desc = fm.get("description")
    if not isinstance(desc, str) or not desc.strip():
        errors.append("description must be a non-empty string")
    elif len(desc) > MAX_DESCRIPTION_LEN:
        errors.append(f"description length {len(desc)} exceeds {MAX_DESCRIPTION_LEN} chars")

    if fm.get("license") != EXPECTED_LICENSE:
        errors.append(f"license must be {EXPECTED_LICENSE!r}, got {fm.get('license')!r}")

    compat = fm.get("compatibility")
    if not isinstance(compat, str) or not compat.strip():
        errors.append("compatibility must be a non-empty string")
    elif len(compat) > MAX_COMPATIBILITY_LEN:
        errors.append(f"compatibility length {len(compat)} exceeds {MAX_COMPATIBILITY_LEN} chars")

    metadata = fm.get("metadata")
    if not isinstance(metadata, Mapping) or not metadata:
        errors.append("metadata must be a non-empty mapping of string keys to string values")
    else:
        for mk, mv in metadata.items():
            if not isinstance(mk, str) or not mk.strip() or not isinstance(mv, str):
                errors.append(f"metadata[{mk!r}] must map string -> string, got {type(mv).__name__}")
        if metadata.get("author") != EXPECTED_AUTHOR:
            errors.append(f"metadata.author must be {EXPECTED_AUTHOR!r}, got {metadata.get('author')!r}")
        if metadata.get("version") != EXPECTED_VERSION:
            errors.append(f"metadata.version must be {EXPECTED_VERSION!r}, got {metadata.get('version')!r}")

    return errors


def read_python_dunder_version(init_path: Path) -> str:
    """Extract top-level __version__ string literal via AST without executing module code."""
    tree = ast.parse(init_path.read_text(encoding="utf-8"), filename=str(init_path))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Name)
                    and target.id == "__version__"
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                ):
                    return node.value.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "__version__"
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return node.value.value
    raise AssertionError(f"Could not find __version__ string literal in {init_path}")


class SkillFrontmatterRepoTests(unittest.TestCase):
    def test_all_skills_satisfy_agentskills_frontmatter_contract(self) -> None:
        discovered = sorted(p.name for p in SKILLS_DIR.iterdir() if p.is_dir())
        self.assertEqual(discovered, sorted(EXPECTED_SKILLS))

        for skill_name in EXPECTED_SKILLS:
            with self.subTest(skill=skill_name):
                skill_md = SKILLS_DIR / skill_name / "SKILL.md"
                self.assertTrue(skill_md.is_file(), f"Missing {skill_md}")
                fm = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
                errors = validate_skill_frontmatter(fm, expected_name=skill_name)
                self.assertEqual(errors, [], f"{skill_md} frontmatter errors: {errors}")

    def test_version_parity_across_all_manifests_code_and_skills(self) -> None:
        plugin_toml_path = REPO_ROOT / "herdr-plugin.toml"
        plugin_toml = load_toml_file(plugin_toml_path)
        subset_toml = parse_toml_subset(plugin_toml_path.read_text(encoding="utf-8"))
        self.assertEqual(subset_toml.get("version"), plugin_toml.get("version"))

        versions: dict[str, str] = {
            "plugin.json": json.loads((REPO_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"],
            ".claude-plugin/plugin.json": json.loads(
                (REPO_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
            )["version"],
            ".claude-plugin/marketplace.json": json.loads(
                (REPO_ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8")
            )["plugins"][0]["version"],
            ".codex-plugin/plugin.json": json.loads(
                (REPO_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
            )["version"],
            "herdr-plugin.toml": str(plugin_toml["version"]),
            "herdr_hud.__version__": read_python_dunder_version(
                REPO_ROOT / "skills" / "herdr-hud" / "src" / "herdr_hud" / "__init__.py"
            ),
            "mcp_server.__version__": read_python_dunder_version(
                REPO_ROOT / "mcp_server" / "__init__.py"
            ),
            "skills/repo-context/package.json": json.loads(
                (SKILLS_DIR / "repo-context" / "package.json").read_text(encoding="utf-8")
            )["version"],
            "skills/interactive-architecture-guide/package.json": json.loads(
                (SKILLS_DIR / "interactive-architecture-guide" / "package.json").read_text(encoding="utf-8")
            )["version"],
        }
        for skill_name in EXPECTED_SKILLS:
            fm = parse_frontmatter((SKILLS_DIR / skill_name / "SKILL.md").read_text(encoding="utf-8"))
            versions[f"skills/{skill_name}/SKILL.md"] = fm["metadata"]["version"]

        self.assertEqual(len(versions), 13, f"Expected 13 version parity sources, got {sorted(versions)}")
        for source, ver in versions.items():
            with self.subTest(source=source):
                self.assertEqual(ver, EXPECTED_VERSION, f"{source} has version {ver!r}, expected {EXPECTED_VERSION!r}")
        self.assertEqual(set(versions.values()), {EXPECTED_VERSION})

    def test_all_skill_md_files_stay_under_24kb_byte_limit(self) -> None:
        skill_files = sorted(SKILLS_DIR.glob("*/SKILL.md"))
        self.assertEqual([p.parent.name for p in skill_files], sorted(EXPECTED_SKILLS))

        for skill_md in skill_files:
            with self.subTest(skill=skill_md.parent.name):
                size_bytes = len(skill_md.read_bytes())
                self.assertGreater(size_bytes, 0, f"{skill_md} must not be empty")
                self.assertLess(
                    size_bytes,
                    MAX_SKILL_MD_BYTES,
                    f"{skill_md} is {size_bytes} bytes; must stay strictly < {MAX_SKILL_MD_BYTES} bytes",
                )

    def test_herdr_orchestrate_references_exist_and_are_linked(self) -> None:
        orch_dir = SKILLS_DIR / "herdr-orchestrate"
        skill_text = (orch_dir / "SKILL.md").read_text(encoding="utf-8")
        for ref_name in EXPECTED_ORCHESTRATE_REFS:
            with self.subTest(reference=ref_name):
                ref_path = orch_dir / "references" / ref_name
                self.assertTrue(ref_path.is_file(), f"Missing reference doc {ref_path}")
                self.assertGreater(len(ref_path.read_bytes()), 100)
                self.assertIn(f"references/{ref_name}", skill_text)

    def test_v2_release_readiness_and_mcp_manifests(self) -> None:
        for asset_rel in ("LICENSE", "assets/icon.svg"):
            asset_path = REPO_ROOT / asset_rel
            with self.subTest(asset=asset_rel):
                self.assertTrue(asset_path.is_file(), f"Missing release asset {asset_rel}")
                self.assertGreater(len(asset_path.read_bytes()), 0, f"Empty release asset {asset_rel}")

        mcp_cfg_path = REPO_ROOT / "mcp_config.json"
        self.assertTrue(mcp_cfg_path.is_file(), "Missing root mcp_config.json")
        mcp_cfg = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
        agy_srv = mcp_cfg["mcpServers"]["herdr-sdd"]
        self.assertEqual(agy_srv["command"], "python3")
        self.assertEqual(agy_srv["args"], ["${PLUGIN_ROOT}/mcp_server/herdr_sdd_mcp.py"])
        agy_target = REPO_ROOT / agy_srv["args"][0].replace("${PLUGIN_ROOT}/", "")
        self.assertTrue(agy_target.is_file(), f"Missing MCP target {agy_target}")

        claude_plugin = json.loads((REPO_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        claude_srv = claude_plugin["mcpServers"]["herdr-sdd"]
        self.assertEqual(claude_srv["command"], "python3")
        self.assertEqual(claude_srv["args"], ["${CLAUDE_PLUGIN_ROOT}/mcp_server/herdr_sdd_mcp.py"])
        claude_target = REPO_ROOT / claude_srv["args"][0].replace("${CLAUDE_PLUGIN_ROOT}/", "")
        self.assertTrue(claude_target.is_file(), f"Missing Claude MCP target {claude_target}")

        launcher = REPO_ROOT / "mcp_server" / "herdr-sdd-mcp"
        self.assertTrue(launcher.is_file(), "Missing mcp_server/herdr-sdd-mcp launcher")
        self.assertTrue(os.access(launcher, os.X_OK), "mcp_server/herdr-sdd-mcp must be executable")
        self.assertNotIn(b"\r", launcher.read_bytes(), "mcp_server/herdr-sdd-mcp must use LF endings")


class FrontmatterParserAndValidatorEdgeCaseTests(unittest.TestCase):
    def test_parses_folded_and_literal_block_scalars_and_crlf(self) -> None:
        doc = (
            "---\r\n"
            "name: demo-skill\r\n"
            "description: >-\r\n"
            "  First line of folded\r\n"
            "  description text.\r\n"
            "notes: |\r\n"
            "  line one\r\n"
            "  line two\r\n"
            "license: MIT\r\n"
            'compatibility: "Python 3.10+ only"\r\n'
            "metadata:\r\n"
            "  author: igenexxx\r\n"
            f'  version: "{EXPECTED_VERSION}"\r\n'
            "---\r\n"
            "# Body\r\n"
        )
        fm = parse_frontmatter(doc)
        self.assertEqual(fm["description"], "First line of folded description text.")
        self.assertEqual(fm["notes"], "line one\nline two\n")
        self.assertEqual(validate_skill_frontmatter(fm, expected_name="demo-skill"), [])

    def test_double_quoted_utf8_preserved_without_mojibake(self) -> None:
        doc = (
            "---\n"
            "name: utf8-skill\n"
            'description: "Handles em-dash — and dots · cleanly."\n'
            "license: MIT\n"
            'compatibility: "macOS, WSL2, or Linux — Python 3.10+"\n'
            "metadata:\n"
            "  author: igenexxx\n"
            f'  version: "{EXPECTED_VERSION}"\n'
            "---\n"
        )
        fm = parse_frontmatter(doc)
        self.assertEqual(fm["description"], "Handles em-dash — and dots · cleanly.")
        self.assertEqual(fm["compatibility"], "macOS, WSL2, or Linux — Python 3.10+")
        self.assertEqual(validate_skill_frontmatter(fm, expected_name="utf8-skill"), [])

    def test_malformed_frontmatter_raises_value_error(self) -> None:
        cases = (
            ("missing_open", "# No frontmatter\n"),
            ("missing_close", "---\nname: broken\n"),
            ("orphan_indent", "---\n  bad: indent\n---\n"),
            ("nested_list_in_metadata", "---\nmetadata:\n  - bad\n---\n"),
            ("empty_metadata_value", "---\nmetadata:\n  author:\n---\n"),
        )
        for label, payload in cases:
            with self.subTest(case=label), self.assertRaises(ValueError):
                parse_frontmatter(payload)

    def test_validator_rejects_agentskills_violations(self) -> None:
        base: dict[str, Any] = {
            "name": "valid-skill",
            "description": "Concise description of what and when.",
            "license": "MIT",
            "compatibility": "Requires Node.js 20+.",
            "metadata": {"author": "igenexxx", "version": EXPECTED_VERSION},
        }
        cases: tuple[tuple[str, dict[str, Any], str], ...] = (
            ("uppercase_name", {**base, "name": "Valid-Skill"}, "valid-skill"),
            ("leading_hyphen", {**base, "name": "-valid"}, "-valid"),
            ("double_hyphen", {**base, "name": "valid--skill"}, "valid--skill"),
            ("name_too_long", {**base, "name": "a" * 65}, "a" * 65),
            ("name_dir_mismatch", {**base, "name": "other-skill"}, "valid-skill"),
            ("empty_description", {**base, "description": "   "}, "valid-skill"),
            ("description_too_long", {**base, "description": "x" * 1025}, "valid-skill"),
            ("wrong_license", {**base, "license": "Apache-2.0"}, "valid-skill"),
            ("empty_compatibility", {**base, "compatibility": ""}, "valid-skill"),
            ("compatibility_too_long", {**base, "compatibility": "c" * 501}, "valid-skill"),
            ("missing_metadata", {k: v for k, v in base.items() if k != "metadata"}, "valid-skill"),
            ("non_string_metadata_value", {**base, "metadata": {"author": "igenexxx", "version": 2.0}}, "valid-skill"),
            ("wrong_author", {**base, "metadata": {"author": "someone", "version": EXPECTED_VERSION}}, "valid-skill"),
            ("wrong_version", {**base, "metadata": {"author": "igenexxx", "version": "0.9.0"}}, "valid-skill"),
        )
        for label, fm, expected_name in cases:
            with self.subTest(case=label):
                errors = validate_skill_frontmatter(fm, expected_name=expected_name)
                self.assertTrue(errors, f"Expected validation error for {label}")


if __name__ == "__main__":
    unittest.main()
