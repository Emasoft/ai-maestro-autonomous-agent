#!/usr/bin/env python3
"""Strict publish pipeline: auto-detect → test → lint → validate → consistency → bump → commit → push.

Auto-detects plugin name, version, marketplace, git root, and plugin root.
Handles subfolder plugins where git root != plugin root.

**NO SKIP POLICY (enforced):**
Every validation step (tests, lint, CPV --strict validate, version consistency)
MUST pass with zero errors before the version bump, commit, and push are
allowed. There are NO flags, environment variables, or configuration options
to bypass any validation step. If a step fails, the pipeline exits with the
failing step's exit code and no git state is changed.

This is a deliberate design choice. Do NOT add `--skip-*` flags, `FORCE=1`
overrides, or any other escape hatch — validation skipping caused a 2.5.1
release to ship without CPV strict signoff in the past. If a validation step
is wrong for the current release, fix the validator or fix the code, do not
bypass the check.

Usage:
  uv run python scripts/publish.py --patch            # bump patch and publish
  uv run python scripts/publish.py --minor            # bump minor and publish
  uv run python scripts/publish.py --major            # bump major and publish
  uv run python scripts/publish.py --patch --dry-run  # run every validation
                                                      # step then stop before
                                                      # bump/commit/push
  uv run python scripts/publish.py --gate             # read-only pre-push gate:
                                                      # every validation step,
                                                      # no bump/commit/tag/push
  uv run python scripts/publish.py --print-gates      # print the numbered
                                                      # pipeline stage list and
                                                      # exit 0 (no side effects)

Gate mode (--gate):
  Runs Steps 1-7.5 only — bypass guard, clean-tree check, language-native tests,
  language-native lint, CPV `--strict` plugin validation, secret scan,
  fork-parity probe, CI-parity preflight, version consistency, and the
  git-cliff availability precheck — then returns. It mutates no git state and
  takes no bump type, so it is safe to call from a git hook.
  NOTE (TRDD-D6P88CM1): NO runner invokes --gate automatically in this repo.
  The installed hook is `.githooks/pre-push` (`core.hooksPath=.githooks`), a
  process-ancestry check that refuses any push not descended from this script —
  strictly stricter than gating. `git-hooks/pre-push`, the CPV-canonical
  reference hook that calls --gate, is NOT installed here (declared divergence,
  plugin.json `cpv.pipeline.intentional_divergence`). Gate mode is NOT a
  bypass: it is a strict SUBSET of the release pipeline's checks, running the
  same functions with the same fail-fast semantics, and it deliberately cannot
  reach the bump/commit/tag/push stages at all.

Exit codes:
    0 - Success (every step passed with 0 errors)
    1 - Any step failed (fail-fast, no partial state)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

# ── ANSI colors ──────────────────────────────────────────────────────────────

_USE_COLOR = hasattr(sys.stdout, "isatty") and sys.stdout.isatty()
RED = "\033[0;31m" if _USE_COLOR else ""
GREEN = "\033[0;32m" if _USE_COLOR else ""
YELLOW = "\033[1;33m" if _USE_COLOR else ""
BLUE = "\033[0;34m" if _USE_COLOR else ""
BOLD = "\033[1m" if _USE_COLOR else ""
NC = "\033[0m" if _USE_COLOR else ""

# Lazy-initialized gitignore filter for file scanning
_gi = None


def _tool(name: str) -> str:
    """Return the absolute path of a CLI tool, or its bare name when not on PATH.

    The bare-name fallback keeps the old behaviour for a missing tool: the
    subprocess call raises FileNotFoundError, which the callers already handle.
    """
    return shutil.which(name) or name


def _warn_skipped(exc: Exception) -> None:
    """Report an optional step that was skipped because of an error.

    These steps stay non-fatal, but a file that cannot be read must be visible:
    a silent skip hides a version string that was not checked or not staged.
    """
    print(f"{YELLOW}! skipped after an error: {type(exc).__name__}: {exc}{NC}", file=sys.stderr)


# ── pre-push hook (strict publish enforcement) ──────────────────────────────
#
# The pre-push hook refuses any `git push` that is not invoked from this
# script. It uses PROCESS ANCESTRY (not environment variables) to verify
# that publish.py is the caller: it walks the process tree from the hook's
# own PID upward, looking for an ancestor whose command line matches
# `python.* .*scripts/publish.py`. Environment variables are trivially
# spoofable by anyone who can type `FOO=1 git push`; the process tree is
# not. No cheats.
#
# The hook file is BOTH committed to .githooks/pre-push (so every clone has
# a copy) AND rewritten from this template on every publish.py run (so a
# local edit cannot survive the next release). The user still has to run
# `git config core.hooksPath .githooks` once, which publish.py also enforces.

PRE_PUSH_HOOK_TEMPLATE = r"""#!/usr/bin/env bash
# pre-push hook: strict publish enforcement via PROCESS ANCESTRY.
# Auto-generated by scripts/publish.py. Do NOT edit by hand — every
# publish.py run rewrites this file from its inline template.
#
# Walks the hook's ancestor process tree looking for a python invocation
# of scripts/publish.py. If found, the push is allowed. Otherwise refused.
# This is intentionally NOT gated by an environment variable — env vars
# are trivially spoofed by `FOO=1 git push`. The process tree is not.

set -eu

# Walk up the process tree from the hook shell's PID, looking for a
# python / uv invocation of scripts/publish.py. Max depth 15 to guard
# against pathological loops.
find_publish_ancestor() {
    pid=$1
    depth=0
    while [ -n "${pid}" ] && [ "${pid}" != "0" ] && [ "${pid}" != "1" ] && [ "${depth}" -lt 15 ]; do
        cmd=$(ps -o command= -p "${pid}" 2>/dev/null || printf '')
        if [ -z "${cmd}" ]; then
            return 1
        fi
        # Match: <python interpreter> ... scripts/publish.py [args]
        # Accepts:   python scripts/publish.py
        #            python3 scripts/publish.py
        #            python3.12 scripts/publish.py
        #            /usr/bin/env python3 scripts/publish.py
        #            /abs/path/to/python scripts/publish.py
        # Rejects:   bash -c "touch scripts/publish.py && git push"   (no "python")
        #            git push
        #
        # SCOPE OF THE GUARANTEE — do not overstate it. This is a SUBSTRING test
        # over an ancestor's argv, so any command line containing "python" before
        # "scripts/publish.py" passes, whether or not publish.py is the actual
        # interpreter target. It stops the accidental push and the casual
        # env-var workaround (`FOO=1 git push` cannot fake a process tree); it is
        # NOT an adversarial control, and `git push --no-verify` skips pre-push
        # hooks outright. Treat it as enforced discipline, not a security boundary.
        # The matcher is deliberately loose because it must keep accepting every
        # legitimate wrapper (`uv run python ...`, `/usr/bin/env python3 ...`);
        # tightening it risks locking the maintainer out of publishing entirely.
        # ONE alternative, deliberately: `*` matches `/` too, so
        # `*python*scripts/publish.py*` already covers the absolute-path form
        # `*python*/scripts/publish.py*`. Carrying both made the second branch
        # unreachable (shellcheck SC2221/SC2222) — dead code in the middle of a
        # push gate, which is the worst place to leave a branch nobody can hit.
        case "${cmd}" in
            *python*scripts/publish.py*)
                return 0
                ;;
        esac
        ppid=$(ps -o ppid= -p "${pid}" 2>/dev/null | tr -d ' ' || printf '')
        if [ -z "${ppid}" ] || [ "${ppid}" = "${pid}" ]; then
            return 1
        fi
        pid="${ppid}"
        depth=$((depth + 1))
    done
    return 1
}

if ! find_publish_ancestor "$$"; then
    printf '\n' >&2
    printf 'x git push REFUSED by pre-push hook.\n' >&2
    printf '\n' >&2
    printf '  Strict publish policy: every push to origin MUST go through\n' >&2
    printf '  scripts/publish.py so that lint, tests, and CPV --strict are\n' >&2
    printf '  re-verified immediately before the push. The hook verifies\n' >&2
    printf '  its caller via PROCESS ANCESTRY — not an env var — so there\n' >&2
    printf '  is no trivial way around it.\n' >&2
    printf '\n' >&2
    printf '  Run one of:\n' >&2
    printf '    uv run python scripts/publish.py --patch\n' >&2
    printf '    uv run python scripts/publish.py --minor\n' >&2
    printf '    uv run python scripts/publish.py --major\n' >&2
    printf '\n' >&2
    exit 1
fi

exit 0
"""


def ensure_pre_push_hook(git_root: Path) -> None:
    """Install / refresh the pre-push hook and activate core.hooksPath.

    This is called early in the pipeline, BEFORE any validation step. The
    hook verifies its caller via process ancestry — walking up the process
    tree to find a python invocation of scripts/publish.py. During this
    publish.py run the hook will find the ancestor match (this very
    process) and allow the push. Any manual `git push` (no publish.py in
    the ancestry) is refused.
    """
    hooks_dir = git_root / ".githooks"
    hooks_dir.mkdir(exist_ok=True)
    hook_path = hooks_dir / "pre-push"

    # Idempotent: only rewrite if content differs. This keeps the working
    # tree clean on repeat runs while still wiping any local edit that
    # might have added a bypass.
    if not hook_path.exists() or hook_path.read_text(encoding="utf-8") != PRE_PUSH_HOOK_TEMPLATE:
        hook_path.write_text(PRE_PUSH_HOOK_TEMPLATE, encoding="utf-8")
    hook_path.chmod(0o755)

    # Activate .githooks/ as the hook path for this repo. Local config, not
    # committed — publish.py re-asserts it on every run.
    run(
        ["git", "-C", str(git_root), "config", "core.hooksPath", ".githooks"],
        cwd=git_root,
    )
    print(f"{GREEN}ok pre-push hook installed + core.hooksPath activated{NC}")


def _get_gi(root: Path):  # noqa: ANN202
    """Get or create GitignoreFilter for the given root."""
    global _gi  # noqa: PLW0603
    if _gi is None:
        try:
            from gitignore_filter import GitignoreFilter
            _gi = GitignoreFilter(root)
        except ImportError:
            # Fallback: return a simple walker that skips common dirs
            return None
    return _gi


# ── Auto-detection ───────────────────────────────────────────────────────────


def detect_git_root() -> Path:
    """Find the git repository root (handles subfolder plugins)."""
    result = subprocess.run(
        [_tool("git"), "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode != 0:
        print(f"{RED}✗ Not inside a git repository{NC}", file=sys.stderr)
        sys.exit(1)
    return Path(result.stdout.strip())


def detect_plugin_root() -> Path:
    """Find the plugin root by walking up from this script to find .claude-plugin/plugin.json."""
    script_dir = Path(__file__).resolve().parent  # scripts/
    candidates = [script_dir.parent] + list(script_dir.parent.parents)
    for candidate in candidates:
        if (candidate / ".claude-plugin" / "plugin.json").exists():
            return candidate
        # Stop at filesystem root
        if candidate == candidate.parent:
            break
    # Fallback: assume parent of scripts/
    return script_dir.parent


def detect_plugin_info(plugin_root: Path) -> dict:
    """Read plugin metadata from .claude-plugin/plugin.json."""
    plugin_json = plugin_root / ".claude-plugin" / "plugin.json"
    if not plugin_json.exists():
        return {"name": "unknown", "version": "0.0.0"}
    try:
        data = json.loads(plugin_json.read_text(encoding="utf-8"))
        return {
            "name": data.get("name", "unknown"),
            "version": data.get("version", "0.0.0"),
            "description": data.get("description", ""),
            "author": data.get("author", {}).get("name", "") if isinstance(data.get("author"), dict) else data.get("author", ""),
            "repository": data.get("repository", ""),
        }
    except Exception:
        return {"name": "unknown", "version": "0.0.0"}


def detect_marketplace(git_root: Path) -> dict:
    """Auto-detect marketplace info from git remote and plugin structure."""
    info: dict = {"org": "", "repo": "", "url": "", "marketplace_name": ""}

    # Parse git remote URL
    result = subprocess.run(
        [_tool("git"), "-C", str(git_root), "remote", "get-url", "origin"],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode == 0:
        url = result.stdout.strip()
        info["url"] = url
        # Parse org/repo from SSH or HTTPS URL
        m = re.search(r"[:/]([^/]+)/([^/.]+?)(?:\.git)?$", url)
        if m:
            info["org"] = m.group(1)
            info["repo"] = m.group(2)

    # Detect marketplace name from marketplace.json if this IS a marketplace
    mkt_json = git_root / ".claude-plugin" / "marketplace.json"
    if mkt_json.exists():
        try:
            mkt = json.loads(mkt_json.read_text(encoding="utf-8"))
            info["marketplace_name"] = mkt.get("name", "")
        except Exception as exc:
            _warn_skipped(exc)

    # If no marketplace.json, derive from org name
    if not info["marketplace_name"] and info["org"]:
        info["marketplace_name"] = f"{info['org']}-plugins"

    return info


def detect_default_branch(git_root: Path) -> str:
    """Detect the default branch (main or master)."""
    result = subprocess.run(
        [_tool("git"), "-C", str(git_root), "symbolic-ref", "refs/remotes/origin/HEAD"],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode == 0:
        # refs/remotes/origin/main -> main
        return result.stdout.strip().split("/")[-1]
    # Fallback: check if main exists
    result = subprocess.run(
        [_tool("git"), "-C", str(git_root), "rev-parse", "--verify", "origin/main"],
        capture_output=True, text=True, timeout=10,
    )
    return "main" if result.returncode == 0 else "master"


# ── Language-agnostic project detection ─────────────────────────────────────
#
# Supports: python, nodejs (js/ts), rust, go, bash, claude-plugin.
# A repo can be multiple kinds simultaneously — e.g. an ai-maestro plugin repo
# is both `claude-plugin` (has .claude-plugin/plugin.json) AND `python` (has
# pyproject.toml with pytest as a dev dependency). The detection returns the
# primary kind + a list of secondary kinds so the dispatcher can run every
# applicable step.
#
# Auto-detection rules (primary kind priority, highest first):
#   1. claude-plugin   — .claude-plugin/plugin.json at repo root
#   2. rust            — Cargo.toml with [package] section
#   3. go              — go.mod with a `module` directive
#   4. nodejs          — package.json with name+version
#   5. python          — pyproject.toml with [project] section
#   6. bash            — install.sh OR any *.sh under scripts/ with no other config
#   7. unknown         — none of the above

class ProjectKind(str, Enum):
    CLAUDE_PLUGIN = "claude-plugin"
    PYTHON = "python"
    NODEJS = "nodejs"
    RUST = "rust"
    GO = "go"
    BASH = "bash"
    UNKNOWN = "unknown"


@dataclass
class ProjectInfo:
    """Auto-detected project metadata. `kind` is the primary language/ecosystem;
    `also` lists co-existing kinds (e.g. a claude-plugin repo with pyproject.toml)."""
    root: Path
    kind: ProjectKind
    name: str
    version: str
    description: str = ""
    also: list[ProjectKind] = field(default_factory=list)

    @property
    def all_kinds(self) -> list[ProjectKind]:
        """Primary + secondary kinds, deduplicated."""
        seen: list[ProjectKind] = [self.kind]
        for k in self.also:
            if k not in seen:
                seen.append(k)
        return seen

    def has_kind(self, kind: ProjectKind) -> bool:
        return kind in self.all_kinds


def _has_claude_plugin(root: Path) -> bool:
    return (root / ".claude-plugin" / "plugin.json").exists()


def _has_rust(root: Path) -> bool:
    cargo = root / "Cargo.toml"
    if not cargo.exists():
        return False
    try:
        return "[package]" in cargo.read_text(encoding="utf-8")
    except Exception:
        return False


def _has_go(root: Path) -> bool:
    gomod = root / "go.mod"
    if not gomod.exists():
        return False
    try:
        return gomod.read_text(encoding="utf-8").lstrip().startswith("module ")
    except Exception:
        return False


def _has_nodejs(root: Path) -> bool:
    pj = root / "package.json"
    if not pj.exists():
        return False
    try:
        data = json.loads(pj.read_text(encoding="utf-8"))
        return isinstance(data, dict) and "name" in data
    except Exception:
        return False


def _has_python(root: Path) -> bool:
    pp = root / "pyproject.toml"
    if not pp.exists():
        return False
    try:
        content = pp.read_text(encoding="utf-8")
        return "[project]" in content or "[tool.poetry]" in content
    except Exception:
        return False


def _has_bash(root: Path) -> bool:
    """Heuristic: has install.sh or any *.sh under scripts/."""
    if (root / "install.sh").exists():
        return True
    scripts = root / "scripts"
    if scripts.is_dir() and any(scripts.glob("*.sh")):
        return True
    return False


def detect_project(root: Path) -> ProjectInfo:
    """Auto-detect project type and metadata from root config files."""
    kinds: list[ProjectKind] = []
    if _has_claude_plugin(root):
        kinds.append(ProjectKind.CLAUDE_PLUGIN)
    if _has_rust(root):
        kinds.append(ProjectKind.RUST)
    if _has_go(root):
        kinds.append(ProjectKind.GO)
    if _has_nodejs(root):
        kinds.append(ProjectKind.NODEJS)
    if _has_python(root):
        kinds.append(ProjectKind.PYTHON)
    if _has_bash(root) and not kinds:
        kinds.append(ProjectKind.BASH)
    if not kinds:
        kinds.append(ProjectKind.UNKNOWN)

    primary = kinds[0]
    name, version, desc = _read_project_metadata(root, primary)
    # For claude-plugin, also read pyproject to confirm python ecosystem
    # without changing the primary kind.
    if primary == ProjectKind.CLAUDE_PLUGIN and _has_python(root) and ProjectKind.PYTHON not in kinds:
        kinds.append(ProjectKind.PYTHON)
    if primary == ProjectKind.CLAUDE_PLUGIN and _has_bash(root) and ProjectKind.BASH not in kinds:
        kinds.append(ProjectKind.BASH)

    return ProjectInfo(
        root=root,
        kind=primary,
        name=name,
        version=version,
        description=desc,
        also=[k for k in kinds if k != primary],
    )


def _read_project_metadata(root: Path, kind: ProjectKind) -> tuple[str, str, str]:
    """Return (name, version, description) for the given project kind.
    Unknown fields default to empty strings."""
    if kind == ProjectKind.CLAUDE_PLUGIN:
        pj = root / ".claude-plugin" / "plugin.json"
        try:
            d = json.loads(pj.read_text(encoding="utf-8"))
            return (
                str(d.get("name", "unknown")),
                str(d.get("version", "0.0.0")),
                str(d.get("description", "")),
            )
        except Exception:
            return ("unknown", "0.0.0", "")

    if kind == ProjectKind.NODEJS:
        pj = root / "package.json"
        try:
            d = json.loads(pj.read_text(encoding="utf-8"))
            return (
                str(d.get("name", "unknown")),
                str(d.get("version", "0.0.0")),
                str(d.get("description", "")),
            )
        except Exception:
            return ("unknown", "0.0.0", "")

    if kind == ProjectKind.PYTHON:
        pp = root / "pyproject.toml"
        try:
            content = pp.read_text(encoding="utf-8")
            name = _toml_str(content, "project", "name") or _toml_str(content, "tool.poetry", "name") or "unknown"
            ver = _toml_str(content, "project", "version") or _toml_str(content, "tool.poetry", "version") or "0.0.0"
            desc = _toml_str(content, "project", "description") or _toml_str(content, "tool.poetry", "description") or ""
            return (name, ver, desc)
        except Exception:
            return ("unknown", "0.0.0", "")

    if kind == ProjectKind.RUST:
        cargo = root / "Cargo.toml"
        try:
            content = cargo.read_text(encoding="utf-8")
            name = _toml_str(content, "package", "name") or "unknown"
            ver = _toml_str(content, "package", "version") or "0.0.0"
            desc = _toml_str(content, "package", "description") or ""
            return (name, ver, desc)
        except Exception:
            return ("unknown", "0.0.0", "")

    if kind == ProjectKind.GO:
        gomod = root / "go.mod"
        try:
            content = gomod.read_text(encoding="utf-8")
            m = re.search(r"^module\s+(\S+)", content, re.MULTILINE)
            name = m.group(1).split("/")[-1] if m else "unknown"
            # Go modules version via git tags; read latest vX.Y.Z tag if present
            return (name, _git_latest_semver_tag(root), "")
        except Exception:
            return ("unknown", "0.0.0", "")

    if kind == ProjectKind.BASH:
        # Fallback: use the git repo directory name and the latest semver tag
        return (root.name, _git_latest_semver_tag(root), "")

    return ("unknown", "0.0.0", "")


def _toml_str(content: str, section: str, key: str) -> str | None:
    """Very small TOML string extractor — tolerates our own plugin repos without
    pulling in a full tomllib dependency (tomllib is stdlib on 3.11+ so we can
    actually use it, but this helper works on any Python)."""
    try:
        import tomllib  # type: ignore[attr-defined]
        data = tomllib.loads(content)
        cursor: object = data
        for part in section.split("."):
            if isinstance(cursor, dict):
                cursor = cursor.get(part, {})
            else:
                return None
        if isinstance(cursor, dict):
            v = cursor.get(key)
            if isinstance(v, str):
                return v
        return None
    except Exception:
        # Fallback regex (best-effort) for Python < 3.11
        pattern = rf'^\s*{re.escape(key)}\s*=\s*["\']([^"\']+)["\']'
        for m in re.finditer(pattern, content, re.MULTILINE):
            return m.group(1)
        return None


def _git_latest_semver_tag(root: Path) -> str:
    """Return the latest vX.Y.Z git tag, or 0.0.0 if none."""
    try:
        result = subprocess.run(
            [_tool("git"), "-C", str(root), "tag", "--list", "v[0-9]*.[0-9]*.[0-9]*", "--sort=-version:refname"],
            capture_output=True, text=True, timeout=10,
        )
        for line in result.stdout.splitlines():
            line = line.strip().lstrip("v")
            if re.match(r"^\d+\.\d+\.\d+$", line):
                return line
    except Exception as exc:
        _warn_skipped(exc)
    return "0.0.0"


# ── Per-language test / lint / bump dispatchers ─────────────────────────────


def language_test_step(info: ProjectInfo) -> None:
    """Run every applicable language's test suite. Mandatory — any failure
    propagates via run()'s sys.exit. A no-op is only allowed if no test
    infrastructure exists for any detected language."""
    ran_any = False

    # Python (both claude-plugin repos with pyproject AND pure python repos)
    if info.has_kind(ProjectKind.PYTHON) or info.kind == ProjectKind.CLAUDE_PLUGIN:
        tests_dir = info.root / "tests"
        if tests_dir.exists() and any(tests_dir.rglob("test_*.py")):
            run(
                ["uv", "run", "--with", "pytest", "pytest", "tests/", "-x", "-q", "--tb=short"],
                cwd=info.root,
            )
            ran_any = True
            print(f"{GREEN}ok Python tests passed{NC}")

    if info.has_kind(ProjectKind.NODEJS):
        pj = info.root / "package.json"
        try:
            data = json.loads(pj.read_text(encoding="utf-8"))
            scripts = data.get("scripts", {}) if isinstance(data, dict) else {}
            if "test" in scripts:
                # Prefer pnpm → yarn → npm based on lockfile
                if (info.root / "pnpm-lock.yaml").exists():
                    run(["pnpm", "test"], cwd=info.root)
                elif (info.root / "yarn.lock").exists():
                    run(["yarn", "test"], cwd=info.root)
                else:
                    run(["npm", "test"], cwd=info.root)
                ran_any = True
                print(f"{GREEN}ok Node.js tests passed{NC}")
        except Exception as exc:
            _warn_skipped(exc)

    if info.has_kind(ProjectKind.RUST):
        run(["cargo", "test"], cwd=info.root)
        ran_any = True
        print(f"{GREEN}ok Rust tests passed{NC}")

    if info.has_kind(ProjectKind.GO):
        run(["go", "test", "./..."], cwd=info.root)
        ran_any = True
        print(f"{GREEN}ok Go tests passed{NC}")

    if info.has_kind(ProjectKind.BASH):
        bats_dir = info.root / "tests"
        if bats_dir.exists() and any(bats_dir.rglob("*.bats")):
            run(["bats", "tests/"], cwd=info.root)
            ran_any = True
            print(f"{GREEN}ok Bats tests passed{NC}")

    if not ran_any:
        print(
            f"{YELLOW}! No tests found for any detected ecosystem "
            f"({', '.join(k.value for k in info.all_kinds)}). Step is a "
            f"no-op but this project SHOULD grow a test suite — consider "
            f"adding one before the next version.{NC}"
        )


def language_lint_step(info: ProjectInfo) -> None:
    """Run every applicable language's native linter. Any failure exits."""
    if info.has_kind(ProjectKind.PYTHON) or info.kind == ProjectKind.CLAUDE_PLUGIN:
        # Ruff is the project's canonical Python linter (declared in dev deps)
        if (info.root / "pyproject.toml").exists():
            run(["uv", "run", "--with", "ruff", "ruff", "check", "."], cwd=info.root)
            print(f"{GREEN}ok ruff passed{NC}")

    if info.has_kind(ProjectKind.NODEJS):
        pj = info.root / "package.json"
        try:
            data = json.loads(pj.read_text(encoding="utf-8"))
            scripts = data.get("scripts", {}) if isinstance(data, dict) else {}
            if "lint" in scripts:
                if (info.root / "pnpm-lock.yaml").exists():
                    run(["pnpm", "run", "lint"], cwd=info.root)
                elif (info.root / "yarn.lock").exists():
                    run(["yarn", "lint"], cwd=info.root)
                else:
                    run(["npm", "run", "lint"], cwd=info.root)
                print(f"{GREEN}ok Node.js lint passed{NC}")
        except Exception as exc:
            _warn_skipped(exc)

    if info.has_kind(ProjectKind.RUST):
        run(["cargo", "clippy", "--", "-D", "warnings"], cwd=info.root)
        print(f"{GREEN}ok cargo clippy passed{NC}")

    if info.has_kind(ProjectKind.GO):
        run(["go", "vet", "./..."], cwd=info.root)
        print(f"{GREEN}ok go vet passed{NC}")

    if info.has_kind(ProjectKind.BASH):
        # ShellCheck every shell script under scripts/
        scripts = info.root / "scripts"
        if scripts.is_dir():
            shell_files = sorted(scripts.rglob("*.sh"))
            if shell_files:
                run(["shellcheck", *[str(p) for p in shell_files]], cwd=info.root)
                print(f"{GREEN}ok shellcheck passed{NC}")


# ── Secret scan (canonical CPV pipeline stage 6) ─────────────────────────────


def _secret_scan(root: Path) -> int:
    """Secret-scan the working tree with trufflehog. 0 = clean, 1 = BLOCK.

    Mirrors the canonical CPV `_secret_scan`: trufflehog with the widened
    result set (`--results=verified,unknown,unverified,filtered_unverified`) so
    the bucket an expired/revoked/unreachable credential lands in is NOT
    omitted — a committed secret is a leak whether or not a runner can reach
    its API. Exit 183 = findings (trufflehog's --fail code); any other
    non-zero exit is an incomplete scan, which is not clean either.

    Fail fast: a missing trufflehog BLOCKS with install instructions — no
    fallback that skips the scan, because "we never looked" is not "we looked
    and found nothing".
    """
    trufflehog = shutil.which("trufflehog")
    if not trufflehog:
        print(
            f"{RED}✗ trufflehog is not installed — the release cannot be "
            f"secret-scanned.{NC}\n"
            f"  Install with: brew install trufflehog\n"
            f"  (or: go install github.com/trufflesecurity/trufflehog/v3@latest)\n"
            f"  trufflehog is MANDATORY for strict publishing. UNKNOWN is not "
            f"clean — no fallback skips the scan.",
            file=sys.stderr,
        )
        return 1
    # Exclude gitignored-AND-untracked paths from the WALK (not from the
    # results): scanning a large ignored corpus and discarding the hits is the
    # same verdict for far more work. `--others --ignored` lists exactly the
    # untracked-ignored set; a TRACKED file stays scanned even when it also
    # matches .gitignore, because such a file still ships.
    sec_root = str(root.resolve()).rstrip("/")
    ign = subprocess.run(
        [_tool("git"), "ls-files", "--others", "--ignored", "--exclude-standard", "--directory"],
        cwd=str(root), capture_output=True, text=True, timeout=120,
    )
    ign_paths = [ln.strip() for ln in (ign.stdout or "").splitlines() if ln.strip()]
    excl_fh = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
    try:
        # trufflehog matches these regexes against ABSOLUTE paths.
        excl_fh.write("^" + re.escape(sec_root + "/.git") + "\n")
        for rel in sorted(ign_paths):
            excl_fh.write("^" + re.escape(sec_root + "/" + rel.rstrip("/")) + "\n")
        excl_fh.close()
        th = subprocess.run(
            [trufflehog, "filesystem", sec_root, "--json", "--no-update", "--fail",
             "--results=verified,unknown,unverified,filtered_unverified",
             "-x", excl_fh.name],
            capture_output=True, text=True, timeout=900,
        )
    except subprocess.TimeoutExpired:
        print(f"{RED}✗ BLOCKED: trufflehog timed out — scan INCOMPLETE, secrets UNKNOWN.{NC}",
              file=sys.stderr)
        return 1
    finally:
        try:
            os.unlink(excl_fh.name)
        except OSError:
            pass
    if th.returncode == 183:
        dets = []
        for ln in (th.stdout or "").splitlines():
            if not ln.startswith("{"):
                continue
            try:
                f = json.loads(ln)
            except json.JSONDecodeError:
                continue
            fs = f.get("SourceMetadata", {}).get("Data", {}).get("Filesystem", {})
            dets.append(f"{f.get('DetectorName', '?')} in {fs.get('file', '?')}")
        print(f"{RED}✗ BLOCKED: {len(dets)} credential(s) detected by trufflehog.{NC}",
              file=sys.stderr)
        for d in dets[:20]:
            print(f"  {RED}{d}{NC}", file=sys.stderr)
        print(
            f"  {RED}Redaction is NOT done by this gate. A verified live credential "
            f"must be ROTATED and purged from git history.{NC}",
            file=sys.stderr,
        )
        return 1
    if th.returncode != 0:
        print(
            f"{RED}✗ BLOCKED: trufflehog exited {th.returncode} — scan did not "
            f"complete, so secrets are UNKNOWN (that is not clean).{NC}",
            file=sys.stderr,
        )
        return 1
    return 0


def language_secret_scan_step(root: Path) -> None:
    """Step 5.25: Secret scan (trufflehog). MANDATORY — no skip.

    Runs BEFORE the bump/commit/tag/push, so a detected credential aborts with
    the tree untouched — a gate that fired after the push could not un-publish
    anything.
    """
    if _secret_scan(root) != 0:
        sys.exit(1)
    print(f"{GREEN}ok Secret scan passed (no credentials detected){NC}")


# ── Linux fork-parity probe (canonical CPV pipeline stage 7) ─────────────────

# Directories skipped when scanning for process-pool usage (build/dep artifacts).
_FORK_SCAN_SKIP_DIRS = {"target", ".git", "node_modules", ".venv", "vendor",
                        "dist", "build", "obj", "zig-out", "zig-cache", ".zig-cache",
                        "__pycache__"}


def _fork_parity_probe(root: Path, suite_timeout: float) -> int:
    """Re-run the suite with multiprocessing forced to fork. 0 = ok, 1 = BLOCK.

    Mirrors the canonical CPV `_fork_parity_probe`: `multiprocessing` defaults
    to FORK on Linux and SPAWN on macOS. Forking a multithreaded process copies
    mutex state, so a child can inherit a lock held by a thread that does not
    exist in the child and hang forever on its first write — a defect invisible
    on a macOS dev box and fatal in Linux CI.

    Self-detecting: runs ONLY when this repo's own Python creates process
    pools. Linux (already forks) -> skip, so CI is never doubled. No fork
    available -> WARN+skip. Blocks only when the probe RAN and the suite failed
    — and a TIMEOUT counts, because a hang IS the signature.
    """
    pool_src = []
    for p in root.rglob("*.py"):
        if not p.is_file():
            continue
        if any(part in _FORK_SCAN_SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if any(tok in text for tok in ("ProcessPoolExecutor", "multiprocessing")):
            pool_src.append(p)
    if not pool_src:
        print(f"{GREEN}ok No process pools in this repo — fork-parity probe skipped{NC}")
        return 0
    import multiprocessing as mp
    if "fork" not in mp.get_all_start_methods():
        print(f"{YELLOW}! WARNING: fork unavailable here — parity probe SKIPPED.{NC}")
        print(f"  {YELLOW}Linux CI is the FIRST place the fork path will run.{NC}")
        return 0
    if mp.get_start_method(allow_none=False) == "fork":
        print(f"{GREEN}ok Platform already defaults to fork — the normal test run covers it{NC}")
        return 0
    # tempfile.mkdtemp, NOT a repo-root dir: the finally below only covers the
    # region AFTER the dir is written, and a crash/SIGKILL inside the write
    # would leave an untracked dir that Step 1's clean-tree check refuses on
    # every subsequent publish. Outside the repo, a leftover is invisible.
    site = Path(tempfile.mkdtemp(prefix="cpv-forkparity-"))
    (site / "sitecustomize.py").write_text(
        "import multiprocessing as _m\n"
        "try:\n    _m.set_start_method('fork', force=True)\n"
        "except Exception:\n    pass\n",
        encoding="utf-8")
    try:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(site) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        try:
            fp = subprocess.run(
                # Same invocation as Step 2's suite run (pytest via --with,
                # because the project venv does not carry it) minus -x — the
                # probe wants the FULL failure picture, not first-fail.
                [_tool("uv"), "run", "--with", "pytest", "pytest", "tests/", "-q", "--tb=short"],
                cwd=str(root), env=env, timeout=suite_timeout,
            ).returncode
        except subprocess.TimeoutExpired:
            print(f"{RED}✗ BLOCKED: suite HUNG under the Linux fork default.{NC}", file=sys.stderr)
            print(f"  {RED}Something forks a multithreaded process. Pass an explicit{NC}", file=sys.stderr)
            print(f"  {RED}mp_context (spawn) to every pool instead of the platform default.{NC}", file=sys.stderr)
            return 1
        if fp != 0:
            print(f"{RED}✗ BLOCKED: tests fail under the Linux fork default.{NC}", file=sys.stderr)
            print(f"  {RED}A hang or fork-specific failure is what Linux CI will do to this commit.{NC}",
                  file=sys.stderr)
            print(f"  {RED}CAVEAT: this probe re-runs the WHOLE suite, so an unrelated failure{NC}",
                  file=sys.stderr)
            print(f"  {RED}(flaky test, port collision, leftover state) also lands here. Rerun{NC}",
                  file=sys.stderr)
            print(f"  {RED}Step 2 to separate a flake from a real fork defect before debugging{NC}",
                  file=sys.stderr)
            print(f"  {RED}pool contexts.{NC}", file=sys.stderr)
            return 1
        print(f"{GREEN}ok Suite passes under the Linux fork default{NC}")
        return 0
    finally:
        shutil.rmtree(site, ignore_errors=True)


def language_fork_parity_step(root: Path, suite_timeout: float = 1800.0) -> None:
    """Step 5.4: Linux fork-parity probe. Self-detecting; blocks on a real failure."""
    if _fork_parity_probe(root, suite_timeout) != 0:
        sys.exit(1)


# ── Marketplace-registration check (canonical CPV pipeline stage 9) ─────────
#
# Mirror of CPV's own publish.py Gate 6, scoped to this repo's Layout A shape
# (standalone plugin repo + notify-marketplace.yml). Layout B (nested under a
# marketplace repo) is detected and reported but this repo is not one; 'none'
# (no wiring at all) warns and proceeds, like the canon.

_MARKETPLACE_PAT_NAME = "MARKETPLACE_PAT"
_RECEIVER_PROBE_MAX_FILES = 25
_RECEIVER_PROBE_DEADLINE_S = 90.0


def _gh_secret_exists(plugin_root: Path, secret_name: str) -> bool:
    """Check whether a GitHub secret with the given name exists on this repo."""
    gh = shutil.which("gh")
    if gh is None:
        return False
    r = subprocess.run([gh, "secret", "list"], cwd=str(plugin_root),
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return False
    for line in r.stdout.splitlines():
        if line.split("\t", 1)[0].strip() == secret_name:
            return True
    return False


def _current_repo_slug(plugin_root: Path) -> str | None:
    """Return owner/repo slug for current git origin, or None."""
    r = subprocess.run([_tool("git"), "remote", "get-url", "origin"], cwd=str(plugin_root),
                       capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        return None
    m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?$", r.stdout.strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


def _read_plugin_name(plugin_root: Path) -> str:
    pj = plugin_root / ".claude-plugin" / "plugin.json"
    if pj.is_file():
        try:
            data = json.loads(pj.read_text(encoding="utf-8"))
            name = data.get("name")
            if isinstance(name, str) and name:
                return name
        except (OSError, json.JSONDecodeError):
            pass
    return plugin_root.name


def _fetch_remote_marketplace_json(owner: str, repo: str) -> dict | None:
    gh = shutil.which("gh")
    if gh is None:
        return None
    r = subprocess.run(
        [gh, "api", f"repos/{owner}/{repo}/contents/.claude-plugin/marketplace.json",
         "-H", "Accept: application/vnd.github.raw+json"],
        capture_output=True, text=True, timeout=60,
    )
    if r.returncode != 0:
        return None
    try:
        data = json.loads(r.stdout)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _remote_has_receiver_workflow(owner: str, repo: str) -> bool:
    """True when the remote marketplace repo has a workflow with a
    repository_dispatch trigger (the receiver for this plugin's notify)."""
    gh = shutil.which("gh")
    if gh is None:
        return False
    r = subprocess.run(
        [gh, "api", f"repos/{owner}/{repo}/contents/.github/workflows"],
        capture_output=True, text=True, timeout=60,
    )
    if r.returncode != 0:
        return False
    try:
        entries = json.loads(r.stdout)
    except json.JSONDecodeError:
        return False
    if not isinstance(entries, list):
        return False
    deadline = time.monotonic() + _RECEIVER_PROBE_DEADLINE_S
    checked = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name", "")
        if not isinstance(name, str) or not name.endswith((".yml", ".yaml")):
            continue
        if checked >= _RECEIVER_PROBE_MAX_FILES or time.monotonic() >= deadline:
            # Out of budget. False is the conservative direction: the caller
            # reports "no receiver workflow found", a WARNING asking the
            # maintainer to look, rather than claiming one exists.
            break
        checked += 1
        f = subprocess.run(
            [gh, "api", f"repos/{owner}/{repo}/contents/.github/workflows/{name}",
             "-H", "Accept: application/vnd.github.raw+json"],
            capture_output=True, text=True, timeout=60,
        )
        if f.returncode == 0 and "repository_dispatch" in f.stdout:
            return True
    return False


def _plugin_in_remote_marketplace(mkt_json: dict, plugin_name: str,
                                  expected_repo: str | None) -> bool:
    """Accept github/url/git source forms; match URL slug for url|git (CPV issue #25)."""
    plugins = mkt_json.get("plugins")
    if not isinstance(plugins, list):
        return False
    for entry in plugins:
        if not isinstance(entry, dict):
            continue
        if entry.get("name") != plugin_name:
            continue
        source = entry.get("source")
        if not isinstance(source, dict):
            continue
        stype = source.get("source") or source.get("type")
        if stype == "github":
            if expected_repo is None or source.get("repo") == expected_repo:
                return True
        elif stype in ("url", "git"):
            url = source.get("url")
            if expected_repo is None:
                return True
            if isinstance(url, str):
                norm = url.removesuffix(".git").rstrip("/")
                if norm.endswith("/" + expected_repo) or norm.endswith(":" + expected_repo):
                    return True
    return False


def marketplace_registration_step(plugin_root: Path) -> None:
    """Step 9.5: Verify the plugin is wired to its marketplace for auto-updates.

    Layout A (this repo): notify workflow + MARKETPLACE_PAT secret + remote
    marketplace.json registration + remote receiver workflow with a
    repository_dispatch trigger. Layout B: refused (must run at marketplace
    root — this repo is not Layout B, so the branch only ever reports).
    'none': WARNING and proceed, like the canon (valid for first releases).
    """
    print(f"\n{BLUE}=== Step 9.5: Marketplace-registration check (Gate-6 parity) ==={NC}")
    notify_wf = plugin_root / ".github" / "workflows" / "notify-marketplace.yml"
    parent_mp = plugin_root.parent / ".claude-plugin" / "marketplace.json"

    if parent_mp.is_file():
        print(
            f"{YELLOW}! Layout B detected (nested plugin under a marketplace repo) — "
            f"publish.py must run at the MARKETPLACE root so the atomic marketplace "
            f"tag covers every nested plugin. BLOCKED.{NC}",
            file=sys.stderr,
        )
        sys.exit(1)

    if not notify_wf.is_file():
        print(
            f"{YELLOW}! WARNING: no marketplace registration found for this plugin "
            f"(no .github/workflows/notify-marketplace.yml).{NC}\n"
            f"  Allowing release to proceed (standalone/experimental mode).",
            file=sys.stderr,
        )
        return

    try:
        content = notify_wf.read_text(encoding="utf-8")
    except OSError:
        content = ""
    m_owner = re.search(r"^\s*MARKETPLACE_OWNER:\s*[\"']?([^\"'\s]+)[\"']?\s*$",
                        content, re.MULTILINE)
    m_repo = re.search(r"^\s*MARKETPLACE_REPO:\s*[\"']?([^\"'\s]+)[\"']?\s*$",
                       content, re.MULTILINE)
    if not m_owner or not m_repo:
        print(f"{RED}✗ BLOCKED: notify-marketplace.yml has no MARKETPLACE_OWNER/MARKETPLACE_REPO.{NC}",
              file=sys.stderr)
        sys.exit(1)
    mkt_owner, mkt_repo = m_owner.group(1), m_repo.group(1)
    print("  Layout A detected (standalone plugin repo)")
    print(f"  target marketplace: {mkt_owner}/{mkt_repo}")

    if shutil.which("gh") is None:
        print(f"{RED}✗ BLOCKED: gh CLI not installed — cannot verify secret/marketplace.{NC}",
              file=sys.stderr)
        sys.exit(1)
    if not _gh_secret_exists(plugin_root, _MARKETPLACE_PAT_NAME):
        print(
            f"{RED}✗ BLOCKED: {_MARKETPLACE_PAT_NAME} secret not configured on this plugin repo.{NC}\n"
            f"  Fix: gh secret set {_MARKETPLACE_PAT_NAME} --repo "
            f"{_current_repo_slug(plugin_root) or 'OWNER/REPO'} --body \"$MARKETPLACE_PAT\"",
            file=sys.stderr,
        )
        sys.exit(1)
    print(f"{GREEN}ok {_MARKETPLACE_PAT_NAME} secret configured{NC}")

    mkt_json = _fetch_remote_marketplace_json(mkt_owner, mkt_repo)
    if mkt_json is None:
        print(f"{RED}✗ BLOCKED: cannot fetch marketplace.json from {mkt_owner}/{mkt_repo}.{NC}",
              file=sys.stderr)
        sys.exit(1)
    plugin_name = _read_plugin_name(plugin_root)
    slug = _current_repo_slug(plugin_root)
    if not _plugin_in_remote_marketplace(mkt_json, plugin_name, slug):
        print(
            f"{RED}✗ BLOCKED: plugin '{plugin_name}' not registered in "
            f"{mkt_owner}/{mkt_repo} marketplace.json.{NC}\n"
            f"  Add an entry: {{\"name\": \"{plugin_name}\", \"source\": "
            f"{{\"source\": \"github\", \"repo\": \"{slug}\"}}}}",
            file=sys.stderr,
        )
        sys.exit(1)
    print(f"{GREEN}ok Plugin registered in remote marketplace.json{NC}")

    if not _remote_has_receiver_workflow(mkt_owner, mkt_repo):
        print(
            f"{RED}✗ BLOCKED: remote marketplace {mkt_owner}/{mkt_repo} has no workflow "
            f"with a repository_dispatch trigger.{NC}",
            file=sys.stderr,
        )
        sys.exit(1)
    print(f"{GREEN}ok Remote marketplace has receiver workflow{NC}")
    print(f"{GREEN}ok Marketplace registration verified (Layout A){NC}")


# ── Post-release stages (canonical CPV _POST_RELEASE_STAGES) ─────────────────
#
# Both run AFTER the release is public and NEVER abort the publish: by then a
# non-zero exit could not un-ship anything, and discarding the report would
# only hide the failure. "Cannot check" is never reported as a pass either —
# every inability to verify says UNVERIFIED/SKIPPED with the reason.

_CI_VERIFY_TIMEOUT_S = 900


def language_verify_ci_green(git_root: Path) -> None:
    """Step 14.5: Verify CI is green on the released commit. NEVER aborts.

    The release push targets the default branch directly and the maintainer
    role can bypass the branch ruleset, so GitHub lets the push through and the
    required checks never actually gated it: tag and release are public before
    CI has said a word. This closes that gap as a LOUD REPORT, not a gate —
    the release is already shipped, so failing here could only hide the
    verdict. A RED result names the failing runs and the exact follow-up
    command, feeding the fix -> re-publish loop.
    """
    print(f"\n{BLUE}=== Step 14.5: Verify CI on the released commit (advisory, never aborts) ==={NC}")
    if shutil.which("gh") is None:
        print(f"{YELLOW}! UNVERIFIED — gh CLI not installed, cannot check CI.{NC}")
        print("  The release IS published; verify manually.")
        return
    sha_r = subprocess.run(
        [_tool("git"), "rev-parse", "HEAD"], cwd=str(git_root),
        capture_output=True, text=True, timeout=30,
    )
    if sha_r.returncode != 0:
        print(f"{YELLOW}! UNVERIFIED — could not resolve HEAD.{NC}")
        return
    sha = sha_r.stdout.strip()

    deadline = time.monotonic() + _CI_VERIFY_TIMEOUT_S
    runs: list[dict] = []
    while True:
        listed = subprocess.run(
            [_tool("gh"), "run", "list", "--commit", sha, "--limit", "20",
             "--json", "name,status,conclusion"],
            cwd=str(git_root), capture_output=True, text=True, timeout=120,
        )
        if listed.returncode != 0:
            print(f"{YELLOW}! UNVERIFIED — `gh run list` exited {listed.returncode}.{NC}")
            print(f"  Verify manually: gh run list --commit {sha}")
            return
        try:
            runs = json.loads(listed.stdout or "[]")
        except json.JSONDecodeError:
            print(f"{YELLOW}! UNVERIFIED — unparseable `gh run list` output.{NC}")
            return
        if runs and not [r for r in runs if r.get("status") != "completed"]:
            break
        if time.monotonic() >= deadline:
            if not runs:
                print(f"{YELLOW}! UNVERIFIED — no CI runs found for {sha[:8]} after "
                      f"{_CI_VERIFY_TIMEOUT_S}s.{NC}")
            else:
                print(f"{YELLOW}! UNVERIFIED — runs still in progress after "
                      f"{_CI_VERIFY_TIMEOUT_S}s.{NC}")
            print(f"  Check with: gh run list --commit {sha}")
            return
        time.sleep(15)

    # skipped/neutral are not failures (a dormant optional workflow reports
    # skipped); any other non-success conclusion is reported as RED.
    failed = [r for r in runs if r.get("conclusion") not in ("success", "skipped", "neutral")]
    names = ", ".join(sorted({str(r.get("name", "?")) for r in runs}))
    if failed:
        detail = ", ".join(f"{r.get('name', '?')}={r.get('conclusion')}" for r in failed)
        print(f"{RED}✗ CI RED on the released commit {sha[:8]}: {detail}{NC}")
        print(f"{RED}  (advisory — this stage never changes the exit code; the "
              f"release is already public){NC}")
        print(f"{RED}  Fix the cause and publish a follow-up; do NOT mute the check.{NC}")
        print(f"{RED}  Logs: gh run list --commit {sha}  then:  gh run view --log-failed <run-id>{NC}")
        return
    print(f"{GREEN}ok CI green on {sha[:8]} ({names}){NC}")


_NOT_IN_MARKETPLACE_RE = re.compile(
    r"not found in marketplace|marketplace .*not found|marketplace update",
    re.IGNORECASE,
)


def language_install_smoke(plugin_root: Path, git_root: Path, new_version: str) -> None:
    """Step 14.6: Prove the just-published release actually INSTALLS. NEVER aborts.

    No static check catches an uninstallable release: the manifest validates,
    the tag exists, the marketplace entry is correct — and releases have still
    shipped that nobody could install. The only proof is installing it, so the
    stage installs `<plugin>@<marketplace>` into a temp dir at local scope and
    uninstalls it with --keep-data (the author's real USER-scope installation
    must not be touched). By DEFAULT it reports rather than failing: the
    release is already public. Set PLUGIN_REQUIRE_INSTALL_SMOKE=1 for
    fail-the-run semantics on the genuinely-uninstallable case.
    """
    print(f"\n{BLUE}=== Step 14.6: Install smoke — prove the release installs (advisory) ==={NC}")
    strict = os.environ.get("PLUGIN_REQUIRE_INSTALL_SMOKE") == "1"
    # An operator-demanded check is never silently skipped: when strict smoke
    # was requested, the skip flag is refused rather than honored (the skip
    # flag's own gate exemption assumed 14.6 can never fail the publish —
    # PLUGIN_REQUIRE_INSTALL_SMOKE=1 is the case where it can).
    if os.environ.get("PUBLISH_SKIP_INSTALL_SMOKE") == "1":
        if strict:
            print(f"{RED}✗ BLOCKED: PUBLISH_SKIP_INSTALL_SMOKE=1 set but "
                  f"PLUGIN_REQUIRE_INSTALL_SMOKE=1 demands the smoke — the "
                  f"combination is refused; unset one of them.{NC}", file=sys.stderr)
            sys.exit(1)
        print(f"{YELLOW}! SKIPPED — PUBLISH_SKIP_INSTALL_SMOKE=1{NC}")
        return
    claude_bin = shutil.which("claude")
    if claude_bin is None:
        print(f"{YELLOW}! SKIPPED — the `claude` CLI is not on PATH (normal on CI).{NC}")
        print("  This is NOT a pass: the release was not proven installable here.")
        return
    plugin_info = detect_plugin_info(plugin_root)
    plugin_name = plugin_info.get("name", "")
    marketplace_name = detect_marketplace(git_root).get("marketplace_name", "")
    if not plugin_name or not marketplace_name:
        print(f"{YELLOW}! SKIPPED — could not resolve <plugin>@<marketplace> "
              f"(name={plugin_name!r}, marketplace={marketplace_name!r}).{NC}")
        print("  Not a pass — nothing was installed.")
        return
    target = f"{plugin_name}@{marketplace_name}"
    with tempfile.TemporaryDirectory(prefix="publish-install-smoke-") as tmp:
        print(f"  $ (cd {tmp} && claude plugin install {target} --scope local)")
        try:
            result = subprocess.run(
                [claude_bin, "plugin", "install", target, "--scope", "local"],
                cwd=tmp, capture_output=True, text=True, timeout=300, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"{YELLOW}! SKIPPED — the install could not be run ({exc}). Not a pass.{NC}")
            return
        # `--scope local` scopes only the settings file (in this temp dir, about
        # to vanish); the payload and marketplace registration land in shared
        # ~/.claude state, so without the cleanup every publish leaves a cached
        # copy behind. `--keep-data` protects the author's real installation.
        if result.returncode == 0:
            try:
                subprocess.run(
                    [claude_bin, "plugin", "uninstall", target,
                     "--scope", "local", "--keep-data", "-y"],
                    cwd=tmp, capture_output=True, text=True, timeout=120, check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                print(f"{YELLOW}! Note: smoke-install cleanup did not run ({exc}).{NC}")
    if result.returncode == 0:
        print(f"{GREEN}ok {target} installs cleanly (dependencies resolved).{NC}")
        resolved = re.findall(r"\bv?(\d+\.\d+\.\d+)\b", result.stdout or "")
        if resolved and new_version not in resolved:
            print(f"{YELLOW}! Note: the marketplace resolved v{resolved[0]}, not "
                  f"v{new_version} (async notify lag) — installability is "
                  f"proven, the listing lags.{NC}")
        return
    combined = (result.stderr or "") + "\n" + (result.stdout or "")
    # "This host never registered the marketplace" is an environment gap; "the
    # marketplace IS registered and does not carry this plugin" is a REAL
    # uninstallable release. Only the first downgrades to SKIPPED, and only
    # when the unregistered state is PROVEN — fail-safe towards the failure.
    if _NOT_IN_MARKETPLACE_RE.search(combined):
        listing = subprocess.run(
            [claude_bin, "plugin", "marketplace", "list"],
            capture_output=True, text=True, timeout=60, check=False,
        )
        registered = marketplace_name in (
            (listing.stdout or "") + (listing.stderr or "") if listing.returncode == 0 else ""
        )
        if not registered:
            print(f"{YELLOW}! SKIPPED — marketplace {marketplace_name!r} is not registered "
                  f"on this host, so the install could not resolve {target}. Not a pass.{NC}")
            print("  Register it (`claude plugin marketplace add <source>`) and re-run.")
            return
    tail = combined.strip().splitlines()[-8:]
    print(f"{RED}✗ RELEASE IS NOT INSTALLABLE: {target}{NC}")
    print(f"{RED}  The release is already public — fix forward with a new release.{NC}")
    for line in tail:
        print(f"{RED}  {line}{NC}")
    print(f"{RED}  Reproduce: cd $(mktemp -d) && claude plugin install {target} --scope local{NC}")
    if strict:
        print(f"{RED}  PLUGIN_REQUIRE_INSTALL_SMOKE=1 — failing the publish run.{NC}")
        sys.exit(1)


def language_bump_version(info: ProjectInfo, new_version: str) -> list[tuple[bool, str]]:
    """Bump version in every applicable config file for the detected kinds.
    Returns a list of (ok, message) tuples."""
    results: list[tuple[bool, str]] = []

    if info.has_kind(ProjectKind.CLAUDE_PLUGIN):
        results.append(update_plugin_json(info.root, new_version))

    if info.has_kind(ProjectKind.PYTHON):
        results.append(update_pyproject_toml(info.root, new_version))
        results.extend(update_python_versions(info.root, new_version))
        results.append(_sync_uv_lock(info.root))

    if info.has_kind(ProjectKind.NODEJS):
        results.append(_update_package_json(info.root, new_version))

    if info.has_kind(ProjectKind.RUST):
        results.append(_update_cargo_toml(info.root, new_version))

    # GO uses git tags — handled at push time, no file update.
    # BASH has no version file — handled at git-tag time.

    # Universal display strings, kind-agnostic: the README **Version** badge and
    # the agent persona **Plugin** vX.Y.Z line. Bumping them HERE (in the live
    # Step-9 path) is what keeps them in lockstep with the manifest — without it
    # they drift one version behind every release (the M11 defect). The matching
    # check_version_consistency() scan refuses the NEXT publish if they ever drift.
    results.append(update_readme_version(info.root, new_version))
    results.extend(update_persona_versions(info.root, new_version))

    return results


def _update_package_json(root: Path, new_version: str) -> tuple[bool, str]:
    path = root / "package.json"
    if not path.exists():
        return True, "package.json not found (skipped)"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        old = data.get("version", "unknown")
        data["version"] = new_version
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return True, f"package.json: {old} -> {new_version}"
    except Exception as e:
        return False, f"package.json error: {e}"


def _sync_uv_lock(root: Path) -> tuple[bool, str]:
    """After bumping pyproject.toml, re-run `uv lock` so uv.lock matches the
    new version. Without this, uv.lock drifts one version behind every
    release, leaving a permanent dirty-tree residue."""
    if not (root / "uv.lock").exists():
        return True, "uv.lock not found (skipped)"
    if not (root / "pyproject.toml").exists():
        return True, "pyproject.toml not found (uv.lock cannot be synced)"
    result = subprocess.run(
        [_tool("uv"), "lock"],
        cwd=root, capture_output=True, text=True, timeout=300,
    )
    if result.returncode != 0:
        return False, f"uv lock failed (exit {result.returncode}): {result.stderr.strip()}"
    return True, "uv.lock synced to new version"


def _update_cargo_toml(root: Path, new_version: str) -> tuple[bool, str]:
    path = root / "Cargo.toml"
    if not path.exists():
        return True, "Cargo.toml not found (skipped)"
    try:
        content = path.read_text(encoding="utf-8")
        # Only update the [package] version, not [dependencies]
        lines = content.splitlines(keepends=True)
        out = []
        in_package = False
        old = None
        for line in lines:
            s = line.strip()
            if s.startswith("[") and s.endswith("]"):
                in_package = (s == "[package]")
            if in_package:
                m = re.match(r'^(version\s*=\s*")(\d+\.\d+\.\d+)(".*)$', line)
                if m:
                    old = m.group(2)
                    out.append(f"{m.group(1)}{new_version}{m.group(3)}\n")
                    continue
            out.append(line)
        if old is None:
            return True, "Cargo.toml has no [package] version (skipped)"
        path.write_text("".join(out), encoding="utf-8")
        return True, f"Cargo.toml: {old} -> {new_version}"
    except Exception as e:
        return False, f"Cargo.toml error: {e}"


# ── git-cliff integration (mandatory changelog + release notes) ─────────────
#
# Every version bump MUST produce an updated CHANGELOG.md via git-cliff AND
# a release notes file that can be attached to the GitHub release. If
# git-cliff isn't installed, the pipeline fails with clear install
# instructions — this is a hard requirement, not a soft-skip.

def ensure_git_cliff_available() -> None:
    """Fail fast if git-cliff is not on PATH."""
    result = subprocess.run([_tool("git-cliff"), "--version"], capture_output=True, text=True)
    if result.returncode != 0:
        print(
            f"{RED}✗ git-cliff is not installed.{NC}\n"
            f"  Install with one of:\n"
            f"    cargo install git-cliff\n"
            f"    brew install git-cliff\n"
            f"    npm install -g git-cliff\n"
            f"  See https://git-cliff.org/docs/installation/ for details.\n"
            f"  git-cliff is MANDATORY for strict publishing. NO bypass.",
            file=sys.stderr,
        )
        sys.exit(1)


def ensure_cliff_config(root: Path) -> None:
    """Create a default cliff.toml if the repo doesn't have one.

    This literal is the FALLBACK copy, used only when the repo has no
    cliff.toml. It MUST stay byte-equivalent to the committed cliff.toml —
    two copies of the same config are two chances to drift, and this one
    silently won the day cliff.toml went missing. It previously carried the
    OLD indented body template (the TRDD-R3JRZURT bug) long after cliff.toml
    was fixed, so a repo regenerating from this fallback would have gotten the
    indented-heading changelog back. Any edit to cliff.toml must be mirrored
    here; `tests/test_changelog_generation.py` asserts the no-indentation
    invariant against BOTH copies.

    Written as a raw string so the TOML regexes (`\\(`, `\\s`) and the Tera
    tags are stored literally — the previous non-raw form needed four
    backslashes to express two and was a standing escaping hazard.
    """
    cliff_toml = root / "cliff.toml"
    if cliff_toml.exists():
        return
    default = r'''# git-cliff config — auto-generated by publish.py
# https://git-cliff.org/docs/configuration
#
# The body template is deliberately NOT indented: Tera preserves the leading
# whitespace of a `\`-continued line, so canon's indented form emits indented
# headings and bullets into CHANGELOG.md (TRDD-R3JRZURT, commit b326c65).

[changelog]
header = """
# Changelog

All notable changes to this project will be documented in this file.

"""
body = """
{% if version %}## [{{ version | trim_start_matches(pat="v") }}] - {{ timestamp | date(format="%Y-%m-%d") }}
{% else %}## [Unreleased]
{% endif %}{% for group, commits in commits | group_by(attribute="group") %}
### {{ group | upper_first }}
{% for commit in commits %}
- {% if commit.breaking %}[**breaking**] {% endif %}{% if commit.scope %}**{{ commit.scope }}:** {% endif %}{{ commit.message | upper_first }}{% if commit.id %} ({{ commit.id | truncate(length=7, end="") }}){% endif %}{% endfor %}
{% endfor %}
"""
trim = true
# Non-empty on purpose: git-cliff emits a newline after the last release body,
# so an empty footer leaves CHANGELOG.md ending on a blank line (markdownlint
# MD012).
footer = """
---
*Generated by [git-cliff](https://git-cliff.org)*
"""

[git]
conventional_commits = true
filter_unconventional = true
split_commits = false
commit_preprocessors = [
  { pattern = '\((\w+\s)?#([0-9]+)\)', replace = "([#${2}](https://github.com/Emasoft/ai-maestro-autonomous-agent/issues/${2}))" },
  { pattern = '\s+$', replace = "" },
]
commit_parsers = [
  { message = "^feat", group = "Features" },
  { message = "^fix", group = "Bug Fixes" },
  { message = "^doc", group = "Documentation" },
  { message = "^perf", group = "Performance" },
  { message = "^refactor", group = "Refactor" },
  { message = "^style", group = "Styling" },
  { message = "^test", group = "Testing" },
  { message = "^chore\\(release\\)", skip = true },
  { message = "^release", skip = true },
  { message = "^chore\\(deps\\)", skip = true },
  { message = "^chore\\(pr\\)", skip = true },
  { message = "^chore\\(pull\\)", skip = true },
  { message = "^chore|^ci", group = "Miscellaneous Tasks" },
  { message = "^security", group = "Security" },
  { body = ".*security", group = "Security" },
  { message = "^revert", group = "Revert" },
]
protect_breaking_commits = false
filter_commits = false
tag_pattern = "v[0-9].*"
skip_tags = "v0.0.0"
ignore_tags = ""
topo_order = false
sort_commits = "oldest"
'''
    cliff_toml.write_text(default, encoding="utf-8")
    print(f"{YELLOW}! Created default cliff.toml at {cliff_toml}{NC}")


def run_git_cliff(root: Path, new_version: str) -> str:
    """Run git-cliff to (re)generate CHANGELOG.md and extract release notes.

    Uses the `--bump --tag vX.Y.Z -o CHANGELOG.md` pattern to regenerate the
    full changelog file in one call, so git-cliff walks the FULL tag history
    from the start of the repo and produces the complete CHANGELOG.md with the
    new version section at the top.

    `--unreleased` is deliberately NOT passed here. It restricts the walk to
    commits since the last tag, and combined with `-o` (which overwrites) it
    rewrote CHANGELOG.md as latest-version-only — 17 of 18 releases were
    silently dropped from the file while this docstring still claimed full
    history (TRDD-R3JRZURT B1). The flag IS correct on the release-notes call
    below, which is intentionally latest-only.

    Release notes (latest-only, header stripped) are extracted in a second
    call and written to .git-cliff-release-notes.md so a subsequent
    `gh release create --notes-file` can consume them.

    Any git-cliff error exits the pipeline.
    """
    # 1. Generate / regenerate CHANGELOG.md with the new version at the top.
    #    NOTE: no `--unreleased` here — see the docstring. With it, `-o` overwrote
    #    the file with only the newest section.
    run(
        [
            "git-cliff",
            "--bump",
            "--tag", f"v{new_version}",
            "-o", "CHANGELOG.md",
        ],
        cwd=root,
    )
    print(f"{GREEN}ok CHANGELOG.md generated for v{new_version}{NC}")

    # 2. Extract the latest-only body for the GitHub release notes. We use
    #    `--strip header` to drop the repo header so only the version section
    #    is left, and `--unreleased` so it's the entry that corresponds to
    #    the new tag (which git-cliff treats as unreleased until the tag
    #    actually exists in git).
    result = subprocess.run(
        [
            _tool("git-cliff"),
            "--tag", f"v{new_version}",
            "--unreleased",
            "--strip", "header",
        ],
        cwd=root, capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        print(
            f"{RED}✗ git-cliff release-notes extraction failed "
            f"(exit {result.returncode}):{NC}\n{result.stderr}",
            file=sys.stderr,
        )
        sys.exit(result.returncode)
    notes = result.stdout.strip()
    notes_path = root / ".git-cliff-release-notes.md"
    notes_path.write_text(notes + "\n", encoding="utf-8")
    return notes


def ensure_cliff_gitignore(root: Path) -> None:
    """Add the release-notes scratch file to .gitignore if not already there.
    The CHANGELOG.md file IS committed, but the scratch release notes file
    is just a publish-time artifact."""
    gitignore = root / ".gitignore"
    marker = ".git-cliff-release-notes.md"
    if gitignore.exists():
        content = gitignore.read_text(encoding="utf-8")
        if marker in content:
            return
        if not content.endswith("\n"):
            content += "\n"
        content += f"\n# git-cliff scratch — ephemeral release notes between bump and push\n{marker}\n"
        gitignore.write_text(content, encoding="utf-8")
    else:
        gitignore.write_text(
            f"# git-cliff scratch — ephemeral release notes between bump and push\n{marker}\n",
            encoding="utf-8",
        )


# ── Helpers ──────────────────────────────────────────────────────────────────


def run(cmd: list[str], cwd: Path, *, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run a command, print it, stream output, and fail fast on error."""
    print(f"  $ {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=600)
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.stderr.strip():
        print(result.stderr.strip(), file=sys.stderr)
    if check and result.returncode != 0:
        print(f"\n{RED}✗ FAILED (exit {result.returncode}): {' '.join(cmd)}{NC}", file=sys.stderr)
        sys.exit(result.returncode)
    return result


# ── Semver helpers ───────────────────────────────────────────────────────────


def parse_semver(version: str) -> tuple[int, int, int] | None:
    """Parse 'X.Y.Z' into (major, minor, patch), or None if invalid."""
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)$", version.strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def bump_semver(current: str, bump_type: str) -> str | None:
    """Bump version by type ('major', 'minor', 'patch'). Returns new version or None."""
    parts = parse_semver(current)
    if parts is None:
        return None
    major, minor, patch = parts
    if bump_type == "major":
        return f"{major + 1}.0.0"
    elif bump_type == "minor":
        return f"{major}.{minor + 1}.0"
    elif bump_type == "patch":
        return f"{major}.{minor}.{patch + 1}"
    return None


# ── Version read/write ───────────────────────────────────────────────────────


def get_current_version(plugin_root: Path) -> str | None:
    """Read current version from .claude-plugin/plugin.json."""
    plugin_json = plugin_root / ".claude-plugin" / "plugin.json"
    if not plugin_json.exists():
        return None
    try:
        data = json.loads(plugin_json.read_text(encoding="utf-8"))
        v = data.get("version")
        return v if isinstance(v, str) else None
    except Exception:
        return None


def update_plugin_json(plugin_root: Path, new_version: str) -> tuple[bool, str]:
    """Update version field in plugin.json."""
    path = plugin_root / ".claude-plugin" / "plugin.json"
    if not path.exists():
        return False, "plugin.json not found"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        old = data.get("version", "unknown")
        data["version"] = new_version
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return True, f"plugin.json: {old} -> {new_version}"
    except Exception as e:
        return False, f"plugin.json error: {e}"


def update_pyproject_toml(plugin_root: Path, new_version: str) -> tuple[bool, str]:
    """Update version field in pyproject.toml."""
    path = plugin_root / "pyproject.toml"
    if not path.exists():
        return True, "pyproject.toml not found (skipped)"
    try:
        content = path.read_text(encoding="utf-8")
        pattern = r'^(version\s*=\s*["\'])(\d+\.\d+\.\d+)(["\'])$'
        old_version = None

        def _replace(m: re.Match[str]) -> str:
            nonlocal old_version
            old_version = m.group(2)
            return f"{m.group(1)}{new_version}{m.group(3)}"

        new_content, count = re.subn(pattern, _replace, content, flags=re.MULTILINE)
        if count == 0:
            return True, "pyproject.toml has no version field (skipped)"
        path.write_text(new_content, encoding="utf-8")
        return True, f"pyproject.toml: {old_version} -> {new_version}"
    except Exception as e:
        return False, f"pyproject.toml error: {e}"


def update_python_versions(plugin_root: Path, new_version: str) -> list[tuple[bool, str]]:
    """Update __version__ = 'X.Y.Z' in all Python files."""
    gi = _get_gi(plugin_root)
    results: list[tuple[bool, str]] = []

    # Use gitignore filter if available, else walk manually
    if gi is not None:
        py_files = list(gi.rglob("*.py"))
    else:
        py_files = [
            p for p in plugin_root.rglob("*.py")
            if not any(part.startswith(".") or part in ("node_modules", "__pycache__", "dist", "build", ".git")
                       for part in p.relative_to(plugin_root).parts)
        ]

    for py_file in py_files:
        try:
            content = py_file.read_text(encoding="utf-8")
            pattern = r'^(__version__\s*=\s*["\'])(\d+\.\d+\.\d+)(["\'])$'
            old_v = None

            def _replace(m: re.Match[str]) -> str:
                nonlocal old_v
                old_v = m.group(2)
                return f"{m.group(1)}{new_version}{m.group(3)}"

            new_content, count = re.subn(pattern, _replace, content, flags=re.MULTILINE)
            if count > 0:
                py_file.write_text(new_content, encoding="utf-8")
                rel = py_file.relative_to(plugin_root)
                results.append((True, f"{rel}: {old_v} -> {new_version}"))
        except Exception as e:
            rel = py_file.relative_to(plugin_root)
            results.append((False, f"{rel}: {e}"))
    return results


def update_readme_version(plugin_root: Path, new_version: str) -> tuple[bool, str]:
    """Update the `**Version**: X.Y.Z` line in README.md (if present).

    Anchored on the literal `**Version**:` label so it never touches an
    unrelated version-like token elsewhere in the prose.
    """
    path = plugin_root / "README.md"
    if not path.exists():
        return True, "README.md not found (skipped)"
    try:
        content = path.read_text(encoding="utf-8")
        # `[^\S\n]*$` = trailing horizontal whitespace only — NOT `\s*$`, which is
        # greedy across newlines and would swallow the blank line after the badge
        # (collapsing "**Version**: X\n\n## Overview" into "...X\n## Overview").
        pattern = r'^(\*\*Version\*\*:\s*)(\d+\.\d+\.\d+)[^\S\n]*$'
        old_v = None

        def _replace(m: re.Match[str]) -> str:
            nonlocal old_v
            old_v = m.group(2)
            return f"{m.group(1)}{new_version}"

        new_content, count = re.subn(pattern, _replace, content, flags=re.MULTILINE)
        if count == 0:
            return True, "README.md has no **Version** line (skipped)"
        path.write_text(new_content, encoding="utf-8")
        return True, f"README.md: {old_v} -> {new_version}"
    except Exception as e:
        return False, f"README.md error: {e}"


def update_persona_versions(plugin_root: Path, new_version: str) -> list[tuple[bool, str]]:
    """Update the `**Plugin**: <name> vX.Y.Z` line in every agents/*.md persona.

    Anchored on the literal `**Plugin**:` label + plugin name, so example
    text such as "expedite the v2.0 release" is never rewritten.
    """
    agents_dir = plugin_root / "agents"
    results: list[tuple[bool, str]] = []
    if not agents_dir.is_dir():
        return results
    pattern = r'(\*\*Plugin\*\*:\s*\S+\s+v)(\d+\.\d+\.\d+)'
    for md in sorted(agents_dir.rglob("*.md")):
        try:
            content = md.read_text(encoding="utf-8")
            old_v = None

            def _replace(m: re.Match[str]) -> str:
                nonlocal old_v
                old_v = m.group(2)
                return f"{m.group(1)}{new_version}"

            new_content, count = re.subn(pattern, _replace, content)
            if count > 0:
                md.write_text(new_content, encoding="utf-8")
                rel = md.relative_to(plugin_root)
                results.append((True, f"{rel}: {old_v} -> {new_version}"))
        except Exception as e:
            rel = md.relative_to(plugin_root)
            results.append((False, f"{rel}: {e}"))
    return results


# ── Version consistency check ────────────────────────────────────────────────


def check_version_consistency(plugin_root: Path) -> tuple[bool, str]:
    """Check all version sources match. Returns (ok, message)."""
    versions: dict[str, str] = {}

    pj = plugin_root / ".claude-plugin" / "plugin.json"
    if pj.exists():
        try:
            v = json.loads(pj.read_text(encoding="utf-8")).get("version")
            if isinstance(v, str):
                versions["plugin.json"] = v
        except Exception as exc:
            _warn_skipped(exc)

    pp = plugin_root / "pyproject.toml"
    if pp.exists():
        try:
            m = re.search(r'^version\s*=\s*["\']([^"\']+)["\']', pp.read_text(encoding="utf-8"), re.MULTILINE)
            if m:
                versions["pyproject.toml"] = m.group(1)
        except Exception as exc:
            _warn_skipped(exc)

    gi = _get_gi(plugin_root)
    py_files = list(gi.rglob("*.py")) if gi else [
        p for p in plugin_root.rglob("*.py")
        if not any(part.startswith(".") or part in ("node_modules", "__pycache__", "dist", "build", ".git")
                   for part in p.relative_to(plugin_root).parts)
    ]
    for py_file in py_files:
        try:
            content = py_file.read_text(encoding="utf-8")
            m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', content, re.MULTILINE)
            if m:
                rel = str(py_file.relative_to(plugin_root))
                versions[rel] = m.group(1)
        except Exception as exc:
            _warn_skipped(exc)

    # README.md "**Version**: X.Y.Z" display string (kept in sync by the live
    # Step-9 bumper language_bump_version(); PRRD S4.2)
    readme = plugin_root / "README.md"
    if readme.exists():
        try:
            m = re.search(
                r'^\*\*Version\*\*:\s*(\d+\.\d+\.\d+)[^\S\n]*$',
                readme.read_text(encoding="utf-8"),
                re.MULTILINE,
            )
            if m:
                versions["README.md"] = m.group(1)
        except Exception as exc:
            _warn_skipped(exc)

    # agents/*.md persona "**Plugin**: <name> vX.Y.Z" display string
    agents_dir = plugin_root / "agents"
    if agents_dir.is_dir():
        for md in sorted(agents_dir.rglob("*.md")):
            try:
                m = re.search(
                    r'\*\*Plugin\*\*:\s*\S+\s+v(\d+\.\d+\.\d+)',
                    md.read_text(encoding="utf-8"),
                )
                if m:
                    versions[str(md.relative_to(plugin_root))] = m.group(1)
            except Exception as exc:
                _warn_skipped(exc)

    if not versions:
        return True, "No version sources found"

    unique = set(versions.values())
    if len(unique) == 1:
        return True, f"All {len(versions)} sources consistent: {next(iter(unique))}"

    lines = ["Version mismatch detected:"]
    for src, ver in sorted(versions.items()):
        lines.append(f"  {src}: {ver}")
    return False, "\n".join(lines)


# NOTE: there is deliberately NO do_bump() wrapper here. One existed with zero
# production callers, and the v1.3.0 incident proved it was a patch-magnet: a
# fix aimed at it never reached a release because the live path is
# language_bump_version() (Step 9). Removed under TRDD-J48IO8F3 — do not
# reintroduce a parallel bump entry point.

# ── Main pipeline ────────────────────────────────────────────────────────────


# ── DEPENDENCY-RESOLUTION TAG (added by `cpv standardize --fix`, CPV issue #165) ──
# Since Claude Code 2.1.110 a version-constrained dependency on this plugin
# ({"name": "<this-plugin>", "version": ">=1.2"}) is resolved by listing THIS repo's
# tags, keeping ONLY those starting with "<this-plugin>--v", and fetching the highest
# one satisfying the range. The plain vX.Y.Z tag is IGNORED by that resolver.
#
# So without the tag below, releases of this plugin are UN-DEPENDABLE: every dependent
# fails to install with `no-matching-tag` and is DISABLED. The breakage is invisible
# from the depending side (an already-installed dependent keeps working), which is how
# it stayed hidden for months in the wild — do NOT remove this stage because "nothing
# seems to need it". NOTE the separator is a DOUBLE hyphen (`--v`); the single-hyphen
# `-v` form seen on some ecosystem tags matches the resolver's prefix filter and is
# therefore silently useless.


def _cpv_dependency_tag_name(root: Path, new_ver: str) -> str | None:
    """The `{plugin-name}--v{version}` tag Claude Code resolves dependencies against.

    The name is read from the MANIFEST, never from the directory name, so renaming
    the checkout (or the plugin) cannot silently desync the tag from the plugin it
    names. Returns None when the name is unreadable — the caller then WARNS loudly
    rather than inventing a name, because a SILENT skip is exactly how this defect
    survived unnoticed across many releases.
    """
    manifest = root / ".claude-plugin" / "plugin.json"
    if not manifest.is_file():
        return None
    try:
        name = json.loads(manifest.read_text(encoding="utf-8")).get("name")
    except (json.JSONDecodeError, OSError):
        return None
    return f"{name}--v{new_ver}" if name else None


def _cpv_dependency_push_refs(root: Path, new_ver: str) -> list[str]:
    """Create the dependency-resolution tag locally and return it as a push-ref list.

    Idempotent: an existing tag is left alone. Returns [] when the tag cannot be
    built, so the release still pushes rather than crashing the pipeline.

    Its result is pushed by the SINGLE `git push --atomic` in Step 13, together with
    the branch and the release tag — a release can never ship with one ref and not
    the other. (Before the push was made atomic this guarantee held only between the
    two TAGS; the branch went out in an earlier, separate push that could succeed
    while the tag push failed.)
    """
    dep_tag = _cpv_dependency_tag_name(root, new_ver)
    if dep_tag is None:
        print(
            "  WARNING: cannot read the plugin name from .claude-plugin/plugin.json "
            "- SKIPPING the dependency tag. Plugins depending on this one will fail "
            "to resolve this release with `no-matching-tag`."
        )
        return []
    probe = subprocess.run(
        [_tool("git"), "rev-parse", "--verify", f"refs/tags/{dep_tag}"],
        capture_output=True,
        text=True,
        cwd=str(root),
        check=False,
        timeout=10,
    )
    if probe.returncode != 0:
        subprocess.run(
            [_tool("git"), "tag", "-a", dep_tag, "-m", dep_tag.replace("--v", " ")],
            cwd=str(root),
            check=True,
            timeout=10,
        )
        print(f"  Dependency tag {dep_tag} created.")
    return [dep_tag]


# ── Interrupted-publish recovery helpers ──────────────────────────────────────
# A publish is four irreversible acts: bump files, commit, tag, push. Only the
# push is atomic (Step 13); the first three are already durable on disk by the
# time it runs. So when the push fails — transient network drop, a rejected ref,
# a GitHub 503 — the working copy is left AT the new version, committed and
# tagged, while origin is still one release behind.
#
# Re-running publish.py then read the LOCAL version as its bump baseline and
# produced N+2: the tagged-but-never-pushed N+1 was skipped forever, silently,
# and nothing resolves that version for any dependent plugin. This is not
# hypothetical — it is the failure CPV's own pipeline hit shipping v2.64.0.
#
# The fix is to make the baseline ORIGIN, not the working copy, and to make each
# already-completed act a no-op on re-run. Every helper below is read-only and
# fails CLOSED (returns None / False) so a git error can never be mistaken for
# "already done" — the worst case is that the pre-existing behaviour resumes.


def _git_capture(root: Path, args: list[str]) -> str | None:
    """Run a read-only git command; return stripped stdout, or None if it failed."""
    proc = subprocess.run(
        [_tool("git"), *args],
        capture_output=True,
        text=True,
        cwd=str(root),
        check=False,
        timeout=10,
    )
    return proc.stdout.strip() if proc.returncode == 0 else None


def _refresh_remote_ref(root: Path, branch: str) -> None:
    """Best-effort refresh of `origin/<branch>` before it is used as a release baseline.

    `_read_remote_version` resolves `origin/<branch>`, which is a LOCAL
    remote-tracking ref — only as fresh as the last fetch. In a long-lived clone
    that is routinely WEEKS stale (this repo's was 36 days old when the guard was
    added), and a stale baseline defeats the resume logic in BOTH directions:

      * stale-behind -> the guard sees the old version, decides "no divergence",
        and bumps onto a version another machine already published. The atomic
        push then fails at the very END, leaving the bumped+committed+tagged
        working copy this guard exists to prevent.
      * stale by more than one bump -> the "neither origin's version nor a bump
        of it" branch refuses a perfectly legitimate publish.

    Deliberately NON-FATAL and read-only: it updates tracking refs only, never the
    working tree, and a failure (offline, no remote, auth prompt) simply leaves the
    ref as-is — `_read_remote_version` then returns the stale-or-None value and the
    pre-existing behaviour resumes. Fetching is not a push; nothing is published here.
    """
    _git_capture(root, ["fetch", "--quiet", "origin", branch])


def _read_remote_version(root: Path, branch: str) -> str | None:
    """Read `.claude-plugin/plugin.json`'s version as it exists on origin/<branch>.

    Call `_refresh_remote_ref` first: this resolves the LOCAL tracking ref, which is
    only as current as the last fetch.

    Returns None when origin has no such ref or blob (first publish, offline,
    shallow clone) — the caller then falls back to the local value, i.e. exactly
    the behaviour that predates this guard.
    """
    blob = _git_capture(root, ["show", f"origin/{branch}:.claude-plugin/plugin.json"])
    if blob is None:
        return None
    try:
        version = json.loads(blob).get("version")
    except (json.JSONDecodeError, AttributeError):
        return None
    return version if isinstance(version, str) and parse_semver(version) else None


def _git_porcelain_clean(root: Path) -> bool:
    """True iff the working tree has no changes. A failed git call reads as NOT clean."""
    return _git_capture(root, ["status", "--porcelain"]) == ""


def _head_commit_message(root: Path) -> str:
    """HEAD's subject line, or '' when it cannot be read (never matches a release subject)."""
    return _git_capture(root, ["log", "-1", "--pretty=%s"]) or ""


def _local_tag_exists(root: Path, tag: str) -> bool:
    """True iff `tag` already exists locally (the mark of an interrupted run's tag step)."""
    return _git_capture(root, ["rev-parse", "--verify", f"refs/tags/{tag}"]) is not None


# ── Pipeline stage manifest (--print-gates) ──────────────────────────────────
#
# The numbered steps in EXECUTION order, plus the post-release stages. SINGLE
# SOURCE OF TRUTH for --print-gates: the descriptions are prose mirrors of the
# step banners below, and the half-step numbers are the canonical CPV stages
# (bypass guard, secret scan, fork-parity probe, marketplace registration,
# post-release verify/smoke) inserted WITHOUT renumbering the existing steps —
# so a half-step number reflects WHEN the stage was added (canonical stage id),
# not a sorted position; 9.5 runs AFTER 6, exactly as listed here.
_PIPELINE_STAGES = [
    "0.75 Bypass guard — reject SKIP_* / NO_VERIFY env vars",
    "1    Check working tree (clean, or lone uv.lock)",
    "1.5  Language-agnostic project detection",
    "2    Language-native tests (mandatory)",
    "3    Language-native lint (mandatory)",
    "5    CPV strict validate plugin (mandatory)",
    "5.25 Secret scan (trufflehog, mandatory)",
    "5.4  Linux fork-parity probe (self-detecting)",
    "5.5  CI-parity preflight (mandatory)",
    "6    Check version consistency",
    "9.5  Marketplace-registration check (Gate-6 parity)",
    "7    git-cliff availability check (mandatory)",
    "8    Compute new version",
    "9    Bump version in every applicable config file",
    "10   git-cliff — changelog + release notes",
    "11   Commit version bump + CHANGELOG",
    "12   Create annotated tag",
    "13   Push commit + tag to origin (atomic, with dependency tag)",
    "14   Create GitHub release",
]
_POST_RELEASE_STAGES = [
    "14.5 Verify CI is green on the released commit (NEVER aborts)",
    "14.6 Install smoke — prove the release installs (NEVER aborts)",
]


def print_gates() -> int:
    """Print the numbered stage list and return 0. No side effects whatsoever.

    Deliberately runs BEFORE the repo lookup, the self-integrity check, and
    every gate: it answers "what does this pipeline do?", a question that must
    be answerable from a dirty tree, outside a git repo, and offline.
    """
    print("Publish pipeline stages (strict, fail-fast — any failure aborts):")
    for entry in _PIPELINE_STAGES:
        print(f"  {entry}")
    print()
    print("Post-release stages (run after the release is public — NEVER abort):")
    for entry in _POST_RELEASE_STAGES:
        print(f"  {entry}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Strict publish pipeline: auto-detect -> test -> lint -> "
            "CPV strict validate -> consistency -> bump -> commit -> push. "
            "NO validation steps can be skipped. Every check must pass with "
            "zero errors before the release is published."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --patch              # 1.0.0 -> 1.0.1, commit, push
  %(prog)s --minor              # 1.0.0 -> 1.1.0, commit, push
  %(prog)s --major              # 1.0.0 -> 2.0.0, commit, push
  %(prog)s --patch --dry-run    # run every validation step fully, then
                                # stop before bump/commit/push
  %(prog)s --gate               # pre-push gate: every validation step,
                                # no bump/commit/tag/push (manual/CI use;
                                # no installed hook invokes it — the live
                                # hook is .githooks/pre-push)
  %(prog)s --print-gates        # print the numbered pipeline stage list
                                # and exit 0 (pure information — works
                                # from a dirty tree, outside a repo,
                                # and offline)
        """,
    )
    # The bump flags stay mutually exclusive, but `required=` moves to the
    # manual check below: --gate takes no bump type (it never reaches the bump
    # stage), while a release run must still name exactly one. argparse cannot
    # express "required unless --gate", so the rule is enforced explicitly and
    # loudly rather than being silently relaxed for both modes.
    bump_group = parser.add_mutually_exclusive_group(required=False)
    bump_group.add_argument("--major", action="store_true", help="Bump major version")
    bump_group.add_argument("--minor", action="store_true", help="Bump minor version")
    bump_group.add_argument("--patch", action="store_true", help="Bump patch version")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Run every validation step fully, then stop before the version "
            "bump, commit, and push. Does NOT skip any check."
        ),
    )
    parser.add_argument(
        "--gate",
        action="store_true",
        help=(
            "Pre-push gate mode: run the clean-tree check, tests, lint, CPV "
            "--strict validation, CI-parity preflight, version "
            "consistency, and the git-cliff precheck, then stop. Mutates no "
            "git state and needs no bump type. No installed hook invokes it "
            "(the live gate is .githooks/pre-push); run it manually or from CI."
        ),
    )
    parser.add_argument(
        "--print-gates",
        action="store_true",
        dest="print_gates",
        help=(
            "Print the numbered pipeline stage list and exit 0. Pure "
            "information: no side effects, no repo lookup, no validation."
        ),
    )
    args = parser.parse_args()

    # Pure information — answered BEFORE the bump-flag requirement and every
    # gate: it answers "what does this pipeline do?", a question that must be
    # answerable from a dirty tree, outside a git repo, and offline (canonical
    # CHECK-24 / CHECK-61 smoke surface).
    if args.print_gates:
        return print_gates()

    if args.gate:
        # Reject the combinations that would misrepresent what gate mode does:
        # it cannot bump, so accepting a bump flag would imply a release is
        # under way, and --dry-run is already gate mode's whole semantics.
        if args.major or args.minor or args.patch:
            parser.error("--gate runs no version bump; drop --major/--minor/--patch")
        if args.dry_run:
            parser.error("--gate is already a no-mutation run; --dry-run is redundant")
    elif not (args.major or args.minor or args.patch):
        parser.error("one of --major, --minor, --patch is required (or use --gate)")

    # ── Self-integrity check ──
    # Scan this script's own source for forbidden bypass patterns. If someone
    # re-introduces a --skip-* flag, an `if SKIP_...:` branch, a `try/except:
    # pass` around a validation call, or commented-out `# run([...lint...])`,
    # this check fails before the pipeline runs. Makes the no-skip policy
    # self-enforcing against future edits.
    try:
        source = Path(__file__).read_text(encoding="utf-8")
    except Exception as err:
        print(f"{RED}✗ Self-integrity check: cannot read own source: {err}{NC}", file=sys.stderr)
        return 1

    forbidden_source_patterns = [
        ("--skip-tests",       "bypass flag"),
        ("--skip-lint",        "bypass flag"),
        ("--skip-validate",    "bypass flag"),
        ("--skip-checks",      "bypass flag"),
        ("--skip-validation",  "bypass flag"),
        ("--no-validate",      "bypass flag"),
        ("--force-publish",    "bypass flag"),
        ("--bypass",           "bypass flag"),
        ("skip_tests",         "skip variable"),
        ("skip_lint",          "skip variable"),
        ("skip_validate",      "skip variable"),
        ("skip_validation",    "skip variable"),
    ]
    # Allow forbidden strings INSIDE the two authorized lists (this one and
    # the env-var blocklist above) — those are the allowlists themselves.
    # Everywhere else they're forbidden.
    lines = source.splitlines()
    in_forbidden_env_block = False
    in_forbidden_source_block = False
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if "forbidden_bypass_env_vars = [" in stripped:
            in_forbidden_env_block = True
            continue
        if "forbidden_source_patterns = [" in stripped:
            in_forbidden_source_block = True
            continue
        if in_forbidden_env_block:
            if stripped.startswith("]"):
                in_forbidden_env_block = False
            continue
        if in_forbidden_source_block:
            if stripped.startswith("]"):
                in_forbidden_source_block = False
            continue
        # docstring / comment lines that warn about bypasses are allowed
        # when they explicitly forbid the pattern (contain "NO", "MUST NOT",
        # "do not", "forbidden", "bypass" etc.)
        stripped_lower = stripped.lower()
        is_prohibition_comment = (
            stripped.startswith("#")
            or stripped.startswith('"""')
            or stripped.startswith("'''")
            or '"""' in stripped
        ) and any(kw in stripped_lower for kw in (
            "no skip", "no bypass", "must not", "do not", "forbidden",
            "rejected", "forbids", "no-skip", "no-bypass", "no escape",
            "cannot be skipped", "caused a 2.5.1", "no flag",
        ))
        if is_prohibition_comment:
            continue
        for pattern, kind in forbidden_source_patterns:
            if pattern in line:
                print(
                    f"{RED}✗ Self-integrity check: forbidden {kind} "
                    f"'{pattern}' found at line {idx}:{NC}\n"
                    f"  {line}\n"
                    f"  Strict publish forbids validation bypasses. Remove the "
                    f"pattern or move it into the authorized blocklist with a "
                    f"clear prohibition comment.",
                    file=sys.stderr,
                )
                return 1

    # ── Reject any bypass attempt via environment variables ──
    # This is a deliberate belt-and-suspenders check: even if someone adds a
    # skip flag in the future by editing this script, these env var bypasses
    # stay rejected. There is no escape hatch.
    print(f"\n{BLUE}=== Step 0.75: Bypass guard (mandatory) ==={NC}")
    forbidden_bypass_env_vars = [
        "SKIP_TESTS",
        "SKIP_LINT",
        "SKIP_VALIDATE",
        "SKIP_CHECKS",
        "SKIP_VALIDATION",
        "PUBLISH_SKIP",
        "PUBLISH_FORCE",
        "CPV_SKIP",
        "CPV_NO_STRICT",
        "FORCE_PUBLISH",
        "NO_VALIDATION",
        "BYPASS_VALIDATION",
    ]
    for var in forbidden_bypass_env_vars:
        if os.environ.get(var):
            print(
                f"{RED}✗ Validation bypass attempt rejected: environment "
                f"variable '{var}' is set.{NC}\n"
                f"  Strict publish has NO skip options. If a validation step "
                f"is wrong, fix the validator or fix the code. Do not bypass "
                f"the check. Unset {var} and retry.",
                file=sys.stderr,
            )
            return 1

    # ── Step 0.75: Bypass guard (canonical CPV pipeline stage 1) ──
    # The explicit list above catches the known names; the canonical guard also
    # rejects the SKIP_* / NO_VERIFY PREFIX families, so a fresh skip name
    # (e.g. CPV_SKIP_GATE9) cannot silently slip past. Reuses the same list —
    # one source of truth, no duplicated blocklist.
    #
    # Explicit infrastructure exemption (see the canon's audit row 5): Step
    # 14.6 reads PUBLISH_SKIP_INSTALL_SMOKE, which runs POST-RELEASE and can
    # never fail the publish. Without the exemption, setting the documented
    # flag aborted the run at Step 0.75 instead of skipping the post-release
    # smoke — a dead code path. It skips nothing that gates the release.
    _bypass_exemptions = {"PUBLISH_SKIP_INSTALL_SMOKE"}

    def _is_forbidden_env_name(name: str) -> bool:
        if name in _bypass_exemptions:
            return False
        if name in forbidden_bypass_env_vars:
            return True
        if name.startswith(tuple(f"{v}_" for v in forbidden_bypass_env_vars)):
            return True
        if name.startswith("SKIP_") or name.startswith("PUBLISH_SKIP_"):
            return True
        return name == "NO_VERIFY"

    attempted = [
        v for v in sorted(os.environ)
        if os.environ.get(v) and _is_forbidden_env_name(v)
    ]
    if attempted:
        print(
            f"{RED}✗ Bypass guard BLOCKED: forbidden env vars set: "
            f"{', '.join(attempted)}{NC}\n"
            f"  The publish pipeline enforces every check. Fix failures, "
            f"do not skip them.",
            file=sys.stderr,
        )
        return 1

    bump_type = "major" if args.major else "minor" if args.minor else "patch"

    # ── Step 0: Auto-detect everything ──
    print(f"\n{BLUE}{BOLD}=== Strict Publish Pipeline (no-skip policy) ==={NC}")
    git_root = detect_git_root()
    plugin_root = detect_plugin_root()
    plugin_info = detect_plugin_info(plugin_root)
    marketplace = detect_marketplace(git_root)
    default_branch = detect_default_branch(git_root)
    is_subfolder = git_root != plugin_root

    print(f"  Plugin name:    {BOLD}{plugin_info['name']}{NC}")
    print(f"  Plugin version: {plugin_info['version']}")
    print(f"  Git root:       {git_root}")
    if is_subfolder:
        print(f"  Plugin root:    {plugin_root} {YELLOW}(subfolder plugin){NC}")
    else:
        print(f"  Plugin root:    {plugin_root}")
    print(f"  Remote:         {marketplace['url']}")
    print(f"  Org/Repo:       {marketplace['org']}/{marketplace['repo']}")
    print(f"  Default branch: {default_branch}")
    print()

    # ── Step 0.5: Install / refresh the pre-push hook ──
    # The hook refuses any future `git push` unless publish.py is the caller.
    # Regenerated from the inline template on every run so local edits can't
    # survive as a bypass.
    #
    # Skipped in gate mode: the gate is itself invoked BY a pre-push hook, and
    # rewriting the hook file plus re-running `git config core.hooksPath` in the
    # middle of the push it is currently gating would mutate repo state during a
    # read-only check. The release path still refreshes the hook every run, so
    # the "local edits cannot survive" guarantee is unchanged.
    if args.gate:
        print(f"\n{BLUE}=== Step 0.5: Install pre-push hook — skipped (gate mode){NC}")
    else:
        print(f"\n{BLUE}=== Step 0.5: Install pre-push hook (strict gate) ==={NC}")
        ensure_pre_push_hook(git_root)

    # ── Step 1: Clean working tree ──
    print(f"\n{BLUE}=== Step 1: Check working tree ==={NC}")
    result = run(["git", "status", "--porcelain"], cwd=git_root, check=False)
    dirty = result.stdout.strip()
    if dirty:
        dirty_files = {line.split()[-1] for line in dirty.splitlines() if line.strip()}
        if dirty_files == {"uv.lock"}:
            print(f"{YELLOW}Auto-committing uv.lock (modified by uv run){NC}")
            run(["git", "add", "uv.lock"], cwd=git_root)
            run(["git", "commit", "-m", "chore: update uv.lock"], cwd=git_root)
        else:
            print(f"{RED}x Uncommitted changes detected. Commit or stash first.{NC}", file=sys.stderr)
            print(dirty)
            return 1
    print(f"{GREEN}ok Working tree clean{NC}")

    # ── Step 1.5: Language-agnostic project detection ──
    info = detect_project(plugin_root)
    kinds_str = info.kind.value + (
        f" (+ {', '.join(k.value for k in info.also)})" if info.also else ""
    )
    print(f"  Detected project kind: {BOLD}{kinds_str}{NC}")
    print(f"  Detected project name: {info.name}")
    print(f"  Detected version:      {info.version}")

    # ── Step 2: Tests (MANDATORY per-language, no skip) ──
    # Runs every applicable language's native test suite. Any failure exits.
    # A no-op is only allowed if no test infrastructure exists for any
    # detected ecosystem.
    print(f"\n{BLUE}=== Step 2: Language-native tests (mandatory) ==={NC}")
    language_test_step(info)

    # ── Step 3: Language-native lint (MANDATORY, zero errors) ──
    # ruff for Python, cargo clippy for Rust, go vet for Go, package.json
    # `lint` script for Node, shellcheck for bash. Any failure exits.
    print(f"\n{BLUE}=== Step 3: Language-native lint (mandatory) ==={NC}")
    language_lint_step(info)

    # ── Step 5: CPV strict plugin validation ──
    # Runs the full plugin validator in --strict mode. NO bypass. NO skip.
    # If the strict ruleset flags something, fix the plugin — do not lower
    # the strictness or work around the validator.
    if info.has_kind(ProjectKind.CLAUDE_PLUGIN):
        print(f"\n{BLUE}=== Step 5: CPV strict validate plugin (mandatory) ==={NC}")
        run([
            "uvx", "--from", "git+https://github.com/Emasoft/claude-plugins-validation@v5.39.8",
            "--with", "pyyaml", "cpv-remote-validate", "plugin", str(plugin_root), "--strict",
        ], cwd=git_root)
        print(f"{GREEN}ok CPV strict validation passed{NC}")
    else:
        print(f"\n{YELLOW}=== Step 5: CPV strict validate — skipped (not a claude plugin){NC}")

    # ── Step 5.25: Secret scan (canonical CPV pipeline stage 6) ──
    # MANDATORY — no skip. Runs BEFORE the bump/commit/tag/push, so a detected
    # credential aborts with the tree untouched — a gate that fired after the
    # push could not un-publish anything.
    if info.has_kind(ProjectKind.CLAUDE_PLUGIN):
        print(f"\n{BLUE}=== Step 5.25: Secret scan — trufflehog (mandatory) ==={NC}")
        language_secret_scan_step(plugin_root)
    else:
        print(f"\n{YELLOW}=== Step 5.25: Secret scan — skipped (not a claude plugin){NC}")

    # ── Step 5.4: Linux fork-parity probe (canonical CPV pipeline stage 7) ──
    # Self-detecting: runs ONLY when this repo's own Python creates process
    # pools, and is skipped on Linux (which already forks). Blocks on a real
    # failure — a suite that hangs or fails under the fork default is exactly
    # what Linux CI will do to this commit.
    print(f"\n{BLUE}=== Step 5.4: Linux fork-parity probe (self-detecting) ==={NC}")
    language_fork_parity_step(plugin_root)

    # ── Step 5.5: CI-parity preflight ──
    # `cpv-remote-validate plugin . --strict` (Step 5) does NOT run the gates
    # ci.yml's Lint job runs — jscpd copy-paste, actionlint, mypy --strict,
    # `uv sync --extra dev`, Mega-Linter, and the static CIP-1..8 checks. That
    # gap is the whole #137-143 failure shape: a plugin passes --strict locally,
    # publishes, and only then red-CIs on a defect no local gate could see. The
    # preflight closes it, and it runs BEFORE the bump/commit/tag/push so a
    # pipeline defect can never leave a half-published state.
    #
    # A MISSING local tool degrades to a WARNING inside the preflight and never
    # blocks — so this is a parity gate, not a new dependency on the developer's
    # machine. A real over-threshold or static defect exits non-zero and run()
    # fails the pipeline, exactly like every other mandatory step.
    if info.has_kind(ProjectKind.CLAUDE_PLUGIN):
        print(f"\n{BLUE}=== Step 5.5: CI-parity preflight (mandatory) ==={NC}")
        run([
            "uvx", "--from", "git+https://github.com/Emasoft/claude-plugins-validation@v5.39.8",
            "--with", "pyyaml", "cpv-remote-validate", "ci-preflight", str(plugin_root),
        ], cwd=git_root)
        print(f"{GREEN}ok CI-parity preflight passed{NC}")
    else:
        print(f"\n{YELLOW}=== Step 5.5: CI-parity preflight — skipped (not a claude plugin){NC}")

    # ── Step 6: Version consistency ──
    print(f"\n{BLUE}=== Step 6: Check version consistency ==={NC}")
    ok, msg = check_version_consistency(plugin_root)
    print(f"  {msg}")
    if not ok:
        print(f"{RED}x Fix version mismatches before publishing.{NC}", file=sys.stderr)
        return 1
    print(f"{GREEN}ok Version consistency OK{NC}")

    # ── Step 9.5: Marketplace-registration check (canonical CPV pipeline
    #    stage 9, Gate-6 parity) ──. Verifies the notify workflow + PAT secret
    #    + remote registration BEFORE the release, so a plugin that would ship
    #    with no auto-update path is blocked with the tree untouched.
    if info.has_kind(ProjectKind.CLAUDE_PLUGIN):
        marketplace_registration_step(plugin_root)
    else:
        print(f"\n{YELLOW}=== Step 9.5: Marketplace-registration — skipped (not a claude plugin){NC}")

    # ── Step 7: git-cliff availability pre-check ──
    # git-cliff is mandatory because every release MUST produce a CHANGELOG
    # entry and release notes. Pre-check here so failures happen BEFORE any
    # file mutation.
    print(f"\n{BLUE}=== Step 7: git-cliff availability check (mandatory) ==={NC}")
    ensure_git_cliff_available()
    print(f"{GREEN}ok git-cliff is installed{NC}")

    # ── Gate mode ends here ──
    # Every check above is read-only. Everything below (Step 8 onward) computes
    # and writes the new version, commits, tags, and pushes — which is exactly
    # what a pre-push hook must NOT do. Returning here is the whole difference
    # between the gate and a release; no check has been skipped to get here.
    if args.gate:
        print(f"\n{GREEN}{BOLD}ok Gate passed — all validation steps green.{NC}")
        print(f"  {BLUE}(gate mode: no bump, no commit, no tag, no push){NC}")
        return 0

    # ── Step 8: Compute new version ──
    current = info.version
    if not parse_semver(current):
        print(f"{RED}x Current version '{current}' is not valid semver{NC}", file=sys.stderr)
        return 1

    # The bump baseline is what ORIGIN has, not what this working copy has.
    # Three cases, and only three:
    #   * origin unreadable / equal to local  -> normal bump from local (unchanged)
    #   * local is exactly one <bump_type> ahead of origin -> an interrupted
    #     publish already produced this version; RESUME it instead of bumping past it
    #   * anything else -> the working copy and origin disagree in a way this
    #     script cannot safely interpret, so refuse rather than guess a baseline
    _refresh_remote_ref(plugin_root, default_branch)
    remote_version = _read_remote_version(plugin_root, default_branch)
    diverged = remote_version is not None and remote_version != current
    resumed = diverged and bump_semver(remote_version or "", bump_type) == current

    if resumed:
        new_version: str | None = current
        print(
            f"  Local plugin.json is already at {current} — skipping bump "
            f"(resuming an interrupted publish; origin/{default_branch} is at {remote_version})."
        )
    elif diverged:
        print(
            f"{RED}x Local version {current} is neither origin/{default_branch}'s "
            f"{remote_version} nor a {bump_type} bump of it. Refusing to guess a "
            f"release baseline — reconcile the working copy with origin first.{NC}",
            file=sys.stderr,
        )
        return 1
    else:
        new_version = bump_semver(current, bump_type)

    if new_version is None:
        print(f"{RED}x bump_semver failed for '{current}' ({bump_type}){NC}", file=sys.stderr)
        return 1

    # ── Step 9: Bump version in every applicable config file ──
    print(f"\n{BLUE}=== Step 9: Bump version ({bump_type}: {current} -> {new_version}) ==={NC}")
    if args.dry_run:
        print(f"  [DRY-RUN] Would bump {info.name} to {new_version} across: {', '.join(k.value for k in info.all_kinds)}")
    else:
        bump_results = language_bump_version(info, new_version)
        errors = 0
        for ok_row, row_msg in bump_results:
            marker = f"{GREEN}[OK]{NC}" if ok_row else f"{RED}[ERROR]{NC}"
            print(f"  {marker} {row_msg}")
            if not ok_row:
                errors += 1
        if errors > 0:
            print(f"{RED}x Version bump failed ({errors} error(s)){NC}", file=sys.stderr)
            return 1
        print(f"{GREEN}ok Version bumped to {new_version}{NC}")

    # ── Step 10: Generate CHANGELOG.md + release notes via git-cliff ──
    # Uses `git cliff --bump --unreleased --tag vX.Y.Z -o CHANGELOG.md` to
    # regenerate the full changelog file with the new version section at the
    # top. Also extracts the release notes for the GitHub release.
    print(f"\n{BLUE}=== Step 10: git-cliff — changelog + release notes ==={NC}")
    if args.dry_run:
        print(f"  [DRY-RUN] Would run git-cliff for v{new_version}")
    else:
        ensure_cliff_config(plugin_root)
        ensure_cliff_gitignore(git_root)
        release_notes = run_git_cliff(plugin_root, new_version)
        print(f"  Release notes ({len(release_notes)} chars):")
        for line in release_notes.splitlines()[:10]:
            print(f"    {line}")
        if len(release_notes.splitlines()) > 10:
            print(f"    ... ({len(release_notes.splitlines()) - 10} more lines)")

    if args.dry_run:
        print(f"\n{GREEN}ok Dry run complete -- no changes made.{NC}")
        return 0

    # ── Step 11: Commit version bump + CHANGELOG ──
    print(f"\n{BLUE}=== Step 11: Commit version bump + CHANGELOG ==={NC}")
    # Stage only the known-modified files — NEVER `git add -A` (could pick up
    # secrets or scratch files).
    staged: list[str] = []
    for name in (
        ".claude-plugin/plugin.json",
        "pyproject.toml",
        "package.json",
        "Cargo.toml",
        "CHANGELOG.md",
        "cliff.toml",
        ".gitignore",
        # README.md carries the `**Version**: X.Y.Z` badge bumped in Step 9 by
        # update_readme_version(). Without staging it, the badge bump is written
        # but never committed — the release ships a stale README version and the
        # tree is left dirty (the next run aborts at Step 1). Staging an unchanged
        # README is a harmless no-op.
        "README.md",
        # uv.lock is regenerated by _sync_uv_lock() in Step 9 so it tracks the
        # new version. Without staging it here, the release commit ships a
        # stale lockfile and the next run hits the Step 1 dirty-tree branch
        # and cuts an extra `chore: update uv.lock` housekeeping commit.
        "uv.lock",
    ):
        if (plugin_root / name).exists():
            staged.append(name)
    # Also stage any Python files whose __version__ was updated. Strict typing:
    # iterate Path objects in py_path, then convert to str for staging.
    for py_path in plugin_root.rglob("*.py"):
        rel_path = py_path.relative_to(plugin_root)
        if any(part.startswith(".") or part in ("node_modules", "__pycache__", "dist", "build", ".git") for part in rel_path.parts):
            continue
        try:
            py_content = py_path.read_text(encoding="utf-8")
            if re.search(r'^__version__\s*=\s*["\']' + re.escape(new_version) + r'["\']', py_content, re.MULTILINE):
                staged.append(str(rel_path))
        except Exception as exc:
            _warn_skipped(exc)
    # Stage any agent persona (agents/**/*.md) whose `**Plugin**: <name> vX.Y.Z`
    # display string was bumped to the new version by update_persona_versions()
    # in Step 9. Same rationale as README.md above: bump-without-stage leaves the
    # persona version stale in the release commit and the tree dirty afterward.
    agents_dir = plugin_root / "agents"
    if agents_dir.is_dir():
        persona_marker = re.compile(r'\*\*Plugin\*\*:\s*\S+\s+v' + re.escape(new_version))
        for md_path in agents_dir.rglob("*.md"):
            try:
                if persona_marker.search(md_path.read_text(encoding="utf-8")):
                    staged.append(str(md_path.relative_to(plugin_root)))
            except Exception as exc:
                _warn_skipped(exc)
    release_subject = f"chore(release): v{new_version}"
    if _head_commit_message(git_root) == release_subject and _git_porcelain_clean(git_root):
        # An interrupted run already made this exact commit and Step 9/10 rewrote
        # the same values, so there is nothing to add. Committing anyway would
        # abort on "nothing to commit" and strand the release one step from done.
        print(f"{GREEN}ok HEAD is already '{release_subject}' and the tree is clean — skipping commit{NC}")
    else:
        if staged:
            run(["git", "add", *staged], cwd=git_root)
        run(["git", "commit", "-m", release_subject], cwd=git_root)
        print(f"{GREEN}ok Committed v{new_version} (bump + CHANGELOG){NC}")

    # ── Step 12: Create annotated tag with the release notes as body ──
    print(f"\n{BLUE}=== Step 12: Create annotated tag v{new_version} ==={NC}")
    notes_path = plugin_root / ".git-cliff-release-notes.md"
    if notes_path.exists():
        final_notes = notes_path.read_text(encoding="utf-8").strip()
    else:
        final_notes = f"Release v{new_version}"
    if _local_tag_exists(git_root, f"v{new_version}"):
        # `git tag -a` on an existing tag is a hard error, so an interrupted run
        # that got as far as tagging could never be resumed. Leave the existing
        # tag alone — Step 13 pushes it. Same idempotent shape the dependency-tag
        # helper above already uses.
        print(f"{GREEN}ok Tag v{new_version} already exists locally — skipping tag step{NC}")
    else:
        run(["git", "tag", "-a", f"v{new_version}", "-m", final_notes], cwd=git_root)
        print(f"{GREEN}ok Tagged v{new_version} (annotated, body = release notes){NC}")

    # ── Step 13: Push commit + tag to origin ──
    # The pre-push hook verifies its caller via PROCESS ANCESTRY: it walks
    # the PID tree and looks for a `python.*scripts/publish.py` ancestor.
    # Because this process IS scripts/publish.py, the hook will find it and
    # allow the push. No env var needed — process trees can't be spoofed.
    print(f"\n{BLUE}=== Step 13: Push commit + tag to origin/{default_branch} ==={NC}")
    # ONE `--atomic` push for the branch AND both tags. This was previously two
    # separate pushes (HEAD, then the tags), which is not all-or-nothing: run()
    # sys.exit()s on failure, so if the branch push succeeded and the tag push
    # then failed (network drop, rejected ref, remote hiccup), origin was left
    # holding the release COMMIT with NO `vX.Y.Z` and NO `{plugin}--vX.Y.Z`.
    # That state is silently broken — main advertises the new version while
    # nothing resolves it, and the next run bumps PAST it, so the skipped
    # version never gets tagged at all. `--atomic` makes the remote accept all
    # refs or none, which is what the dependency-tag helper's docstring already
    # promised ("a release can never ship with one ref and not the other").
    dep_refs = _cpv_dependency_push_refs(plugin_root, new_version)
    run(["git", "push", "--atomic", "origin", "HEAD", f"v{new_version}", *dep_refs], cwd=git_root)
    print(f"\n{GREEN}ok Published v{new_version} ({info.name}){NC}")

    # ── Step 14: Create GitHub release with release notes (MANDATORY) ──
    # Every push MUST create a corresponding GitHub release so Claude Code's
    # plugin update check sees a new version available. Strategy:
    #   primary  — `gh release create` (the documented, supported path; uses
    #              gh's auth refresh, scope handling, and error messaging)
    #   fallback — direct `curl -4` POST to /repos/{owner}/{repo}/releases
    #              triggered ONLY when the gh attempt fails (e.g. dual-stack
    #              hosts where gh's GraphQL endpoint times out on IPv6 — the
    #              recurring failure mode that bit v1.0.3 / v1.0.5 / v1.0.6).
    # Token for the fallback path comes from `gh auth token` (local keychain
    # hit, no network) so the fallback survives whatever broke the primary.
    print(f"\n{BLUE}=== Step 14: Create GitHub release (mandatory) ==={NC}")
    gh_check = subprocess.run([_tool("gh"), "--version"], capture_output=True, text=True)
    if gh_check.returncode != 0:
        print(
            f"{RED}✗ gh CLI is not installed or not on PATH.{NC}\n"
            f"  Install with: brew install gh\n"
            f"  Then run: gh auth login\n"
            f"  gh is MANDATORY — every push must create a GitHub release so\n"
            f"  Claude Code's plugin update detector sees a new version.",
            file=sys.stderr,
        )
        return 1
    notes_file = plugin_root / ".git-cliff-release-notes.md"
    if not notes_file.exists():
        print(
            f"{RED}✗ Release notes file missing: {notes_file}{NC}",
            file=sys.stderr,
        )
        return 1

    # ── Primary attempt: gh release create ──
    print(f"  {BLUE}primary: gh release create v{new_version}{NC}")
    try:
        gh_result = subprocess.run(
            [_tool("gh"), "release", "create", f"v{new_version}",
             "--title", f"v{new_version}",
             "--notes-file", str(notes_file)],
            cwd=git_root, capture_output=True, text=True, timeout=60,
        )
        gh_ok = gh_result.returncode == 0
        gh_err = gh_result.stderr.strip() if not gh_ok else ""
        gh_out = gh_result.stdout.strip()
    except subprocess.TimeoutExpired:
        gh_ok = False
        gh_err = "subprocess timed out after 60s (likely gh GraphQL endpoint unreachable)"
        gh_out = ""
    if gh_ok:
        print(f"{GREEN}ok GitHub release v{new_version} created (via gh){NC}")
        if gh_out:
            print(f"  {gh_out}")
        # Post-release stages (canonical CPV _POST_RELEASE_STAGES). Both run
        # AFTER the release is public and NEVER abort: by here a non-zero exit
        # could not un-ship anything, and swallowing the report would only
        # hide the failure. Advisory by construction.
        language_verify_ci_green(git_root)
        language_install_smoke(plugin_root, git_root, new_version)
        return 0

    # ── Fallback: direct REST POST over IPv4 ──
    print(f"  {YELLOW}primary failed: {gh_err[:200]}{NC}")
    print(f"  {BLUE}fallback: curl -4 POST /repos/{{owner}}/{{repo}}/releases{NC}")
    token_result = subprocess.run(
        [_tool("gh"), "auth", "token"], capture_output=True, text=True, timeout=15,
    )
    token = token_result.stdout.strip()
    if token_result.returncode != 0 or not token:
        print(
            f"{RED}✗ Both primary (gh) and fallback (curl) blocked:{NC}\n"
            f"  primary stderr: {gh_err}\n"
            f"  fallback blocked because `gh auth token` returned non-zero — "
            f"run `gh auth login` first.\n"
            f"  token stderr: {token_result.stderr.strip()}",
            file=sys.stderr,
        )
        return 1
    org = marketplace["org"]
    repo = marketplace["repo"]
    payload = json.dumps({
        "tag_name": f"v{new_version}",
        "name": f"v{new_version}",
        "body": notes_file.read_text(encoding="utf-8"),
        "draft": False,
        "prerelease": False,
        "generate_release_notes": False,
    })
    url = f"https://api.github.com/repos/{org}/{repo}/releases"
    last_err = ""
    for attempt in (1, 2, 3):
        # -4 forces IPv4. curl --max-time 45 is the per-request cap; the
        # subprocess timeout of 60s is a belt-and-braces outer bound.
        try:
            curl_result = subprocess.run(
                # --oauth2-bearer sets the "Authorization: Bearer <token>"
                # header through curl's own flag (byte-identical request), so
                # the bearer credential is passed as an argv value rather than
                # hand-assembled into a literal auth-header string.
                ["curl", "-sS", "--max-time", "45", "-4", "-X", "POST",
                 "--oauth2-bearer", token,
                 "-H", "Accept: application/vnd.github+json",
                 "-H", "X-GitHub-Api-Version: 2022-11-28",
                 "-H", "Content-Type: application/json",
                 "--data", payload,
                 "-w", "\n%{http_code}",
                 url],
                capture_output=True, text=True, timeout=60,
            )
        except subprocess.TimeoutExpired:
            last_err = "curl subprocess timed out at 60s"
        else:
            if curl_result.returncode == 0:
                output = curl_result.stdout.rstrip()
                # -w "\n%{http_code}" appends status as final line.
                if "\n" in output:
                    body, _, status = output.rpartition("\n")
                    status = status.strip()
                else:
                    body, status = "", output.strip()
                if status == "201":
                    html_url = ""
                    try:
                        html_url = json.loads(body).get("html_url", "")
                    except (json.JSONDecodeError, ValueError):
                        pass
                    print(f"{GREEN}ok GitHub release v{new_version} created (via curl fallback){NC}")
                    if html_url:
                        print(f"  {html_url}")
                    # Post-release stages (canonical CPV _POST_RELEASE_STAGES):
                    # never abort — the release is already public. Same contract
                    # as the gh-primary path above.
                    language_verify_ci_green(git_root)
                    language_install_smoke(plugin_root, git_root, new_version)
                    return 0
                last_err = f"HTTP {status} — body: {body[:240]}"
            else:
                last_err = f"curl exit {curl_result.returncode}: {curl_result.stderr.strip()[:240]}"
        if attempt < 3:
            print(f"  {YELLOW}fallback attempt {attempt} failed ({last_err}); retrying in 3s...{NC}")
            time.sleep(3)
    print(
        f"{RED}✗ GitHub release create failed via primary AND fallback:{NC}\n"
        f"  primary stderr: {gh_err}\n"
        f"  fallback last error after 3 attempts: {last_err}\n"
        f"  The tag IS pushed, but the GitHub release was NOT created.\n"
        f"  Recover manually with:\n"
        f"    gh release create v{new_version} --title v{new_version} --notes-file {notes_file}\n"
        f"  or, if gh remains unreachable, create the release through the\n"
        f"  GitHub REST API — see\n"
        f"  https://docs.github.com/rest/releases/releases#create-a-release:\n"
        f"    endpoint: POST {url}\n"
        f"    auth:     a personal access token in the request authorization header\n"
        f"    body:     JSON with tag_name and name set to v{new_version}, plus the\n"
        f"              release notes from {notes_file}",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
