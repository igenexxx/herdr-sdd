#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${HERDR_SDD_REPO_URL:-https://github.com/igenexxx/herdr-sdd.git}"
DEFAULT_HOME="${HERDR_SDD_HOME:-$HOME/.local/share/herdr-sdd}"
WIN_MOUNT="${HERDR_SDD_WIN_MOUNT_PREFIX:-/mnt}"
SKILLS=(herdr-hud herdr-orchestrate repo-context interactive-architecture-guide)
HARNESS_SKILL_MAP=(
  "$HOME/.claude:$HOME/.claude/skills"
  "$HOME/.gemini:$HOME/.gemini/config/skills"
  "$HOME/.codex:$HOME/.codex/skills"
  "$HOME/.copilot:$HOME/.copilot/skills"
  "$HOME/.cursor:$HOME/.cursor/skills"
  "$HOME/.config/opencode:$HOME/.config/opencode/skills"
  "$HOME/.hermes:$HOME/.hermes/skills"
  "$HOME/.kiro:$HOME/.kiro/skills"
  "$HOME/.pi:$HOME/.pi/agent/skills"
)

UNINSTALL=0; DRY_RUN=0; NO_MODIFY_PATH=0; NO_SIDEBAR=0
EXPLICIT_REPO_DIR=""; PLATFORM=""; REPO_DIR=""

log()  { printf '[herdr-sdd] %s\n' "$*"; }
warn() { printf '[herdr-sdd] WARN: %s\n' "$*" >&2; }
die()  { printf '[herdr-sdd] ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Usage: ./install.sh [OPTIONS]

Install or uninstall the Herdr SDD Stack (herdr-hud, herdr-orchestrate,
repo-context, interactive-architecture-guide) on macOS, WSL, or Linux.

Options:
  --uninstall        Remove managed symlinks (never deletes real directories)
  --dry-run          Print planned actions without changing the filesystem
  --no-modify-path   Do not append ~/.local/bin to shell rc files
  --no-sidebar       Skip herdr-hud setup-sidebar and Herdr integration setup
  --repo-dir <dir>   Use an explicit local herdr-sdd checkout
  -h, --help         Show this help message
EOF
}

parse_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --uninstall) UNINSTALL=1 ;;
      --dry-run) DRY_RUN=1 ;;
      --no-modify-path) NO_MODIFY_PATH=1 ;;
      --no-sidebar) NO_SIDEBAR=1 ;;
      --repo-dir) [ "$#" -ge 2 ] || die "--repo-dir requires a path"; EXPLICIT_REPO_DIR="$2"; shift ;;
      -h|--help) usage; exit 0 ;;
      *) die "Unknown option: $1 (use --help)" ;;
    esac
    shift
  done
}

run_cmd() {
  if [ "$DRY_RUN" = "1" ]; then printf '[dry-run] %s\n' "$*"; else "$@"; fi
}

detect_platform() {
  [ -n "${HERDR_SDD_PLATFORM:-}" ] && { PLATFORM="$HERDR_SDD_PLATFORM"; return; }
  case "$(uname -s)" in
    Darwin) PLATFORM="macos" ;;
    Linux)
      if [ -n "${WSL_DISTRO_NAME:-}${WSL_INTEROP:-}" ] || [ -f /proc/sys/fs/binfmt_misc/WSLInterop ] || grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null; then
        PLATFORM="wsl"
      else PLATFORM="linux"; fi ;;
    MINGW*|MSYS*|CYGWIN*) die "Native Windows shell detected. Run inside WSL instead: wsl bash ./install.sh" ;;
    *) die "Unsupported OS: $(uname -s)" ;;
  esac
}

find_native_bin() {
  local cmd="$1" rest="${PATH:-}:" dir
  while [ -n "$rest" ]; do
    dir="${rest%%:*}"
    rest="${rest#*:}"
    [ -n "$dir" ] || continue
    if [ "$PLATFORM" = "wsl" ]; then
      case "$dir" in "$WIN_MOUNT"/[a-zA-Z]|"$WIN_MOUNT"/[a-zA-Z]/*) continue ;; esac
    fi
    if [ -f "$dir/$cmd" ] && [ -x "$dir/$cmd" ]; then
      printf '%s\n' "$dir/$cmd"; return 0
    fi
  done
  return 1
}

find_windows_exe() {
  local cmd="$1" rest="${PATH:-}:" dir
  [ "$PLATFORM" = "wsl" ] || return 1
  while [ -n "$rest" ]; do
    dir="${rest%%:*}"
    rest="${rest#*:}"
    [ -n "$dir" ] || continue
    case "$dir" in "$WIN_MOUNT"/[a-zA-Z]|"$WIN_MOUNT"/[a-zA-Z]/*)
      if [ -f "$dir/$cmd.exe" ]; then printf '%s\n' "$dir/$cmd.exe"; return 0; fi
      if [ -f "$dir/$cmd" ]; then printf '%s\n' "$dir/$cmd"; return 0; fi
    ;; esac
  done
  return 1
}

resolve_repo_dir() {
  if [ -n "$EXPLICIT_REPO_DIR" ]; then
    [ -f "$EXPLICIT_REPO_DIR/skills/herdr-hud/bin/herdr-hud" ] || die "Invalid --repo-dir: $EXPLICIT_REPO_DIR"
    REPO_DIR="$(cd "$EXPLICIT_REPO_DIR" && pwd -P)"; return
  fi
  local src="${BASH_SOURCE[0]:-}"
  if [ -n "$src" ] && [ -f "$src" ]; then
    local script_dir; script_dir="$(cd "$(dirname "$src")" && pwd -P)"
    if [ -f "$script_dir/skills/herdr-hud/bin/herdr-hud" ]; then
      REPO_DIR="$script_dir"; return
    fi
  fi
  local git_bin; git_bin="$(find_native_bin git || true)"
  [ -n "$git_bin" ] || die "Native git is required to bootstrap from $REPO_URL"
  if [ -d "$DEFAULT_HOME/.git" ]; then
    log "Updating existing checkout at $DEFAULT_HOME"
    run_cmd "$git_bin" -C "$DEFAULT_HOME" pull --ff-only
  else
    log "Cloning $REPO_URL into $DEFAULT_HOME"
    run_cmd mkdir -p "$(dirname "$DEFAULT_HOME")"
    run_cmd "$git_bin" clone --depth 1 "$REPO_URL" "$DEFAULT_HOME"
  fi
  REPO_DIR="$DEFAULT_HOME"
}

check_prereqs() {
  local py_bin node_bin win_hit
  if [ "$PLATFORM" = "wsl" ]; then
    case "$REPO_DIR" in "$WIN_MOUNT"/[a-zA-Z]|"$WIN_MOUNT"/[a-zA-Z]/*)
      warn "Repo is on Windows filesystem ($REPO_DIR). Move it under ~/ inside WSL ext4 for faster git worktrees and POSIX permissions." ;; esac
  fi
  py_bin="$(find_native_bin python3 || true)"
  if [ -z "$py_bin" ]; then
    win_hit="$(find_windows_exe python3 || find_windows_exe python || true)"
    [ -n "$win_hit" ] && warn "Only Windows Python found ($win_hit); install native Python 3.10+ inside WSL (e.g. sudo apt-get install -y python3)."
    die "Native python3 >= 3.10 is required."
  fi
  "$py_bin" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || die "python3 >= 3.10 is required (found: $("$py_bin" --version 2>&1))."
  node_bin="$(find_native_bin node || true)"
  if [ -z "$node_bin" ]; then
    win_hit="$(find_windows_exe node || true)"
    [ -n "$win_hit" ] && warn "Only Windows Node found ($win_hit); install native Node.js 20+ inside WSL (e.g. nvm/fnm/nodesource)."
    die "Native node >= 20 is required."
  fi
  "$node_bin" -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 20 ? 0 : 1)' || die "node >= 20 is required (found: $("$node_bin" -v 2>&1))."
  find_native_bin git >/dev/null 2>&1 || warn "Native git not found; install git (e.g. sudo apt-get install -y git)."
}

fix_bin_permissions() {
  local bin_path="$REPO_DIR/skills/herdr-hud/bin/herdr-hud" tmp
  [ -f "$bin_path" ] || return 0
  if LC_ALL=C grep -q $'\r' "$bin_path" 2>/dev/null; then
    log "Stripping CRLF line endings from $bin_path"
    if [ "$DRY_RUN" = "0" ]; then
      tmp="$(mktemp)" && tr -d '\r' < "$bin_path" > "$tmp" && mv "$tmp" "$bin_path"
    fi
  fi
  run_cmd chmod +x "$bin_path"
}

harness_skill_dirs() {
  local pair root dir
  for pair in "${HARNESS_SKILL_MAP[@]}"; do
    root="${pair%%:*}"; dir="${pair#*:}"
    [ -d "$root" ] && printf '%s\n' "$dir"
  done
}

install_links() {
  local herdr_bin s hdir
  fix_bin_permissions
  run_cmd mkdir -p "$HOME/.local/bin" "$HOME/.agents/skills"
  run_cmd ln -sfn "$REPO_DIR/skills/herdr-hud/bin/herdr-hud" "$HOME/.local/bin/herdr-hud"
  for s in "${SKILLS[@]}"; do
    run_cmd ln -sfn "$REPO_DIR/skills/$s" "$HOME/.agents/skills/$s"
  done
  herdr_bin="$(find_native_bin herdr || true)"
  if [ -n "$herdr_bin" ] && [ ! -f "$HOME/.agents/skills/herdr/SKILL.md" ]; then
    log "Bootstrapping base herdr skill via herdr --skill"
    run_cmd mkdir -p "$HOME/.agents/skills/herdr"
    if [ "$DRY_RUN" = "0" ]; then
      "$herdr_bin" --skill > "$HOME/.agents/skills/herdr/SKILL.md" 2>/dev/null || warn "Could not export herdr --skill"
    fi
  fi
  while IFS= read -r hdir; do
    [ -n "$hdir" ] || continue
    run_cmd mkdir -p "$hdir"
    for s in "${SKILLS[@]}"; do
      run_cmd ln -sfn "$HOME/.agents/skills/$s" "$hdir/$s"
    done
    if [ -e "$HOME/.agents/skills/herdr" ] && [ ! -e "$hdir/herdr" ]; then
      run_cmd ln -sfn "$HOME/.agents/skills/herdr" "$hdir/herdr"
    fi
  done < <(harness_skill_dirs)
}

ensure_local_bin_on_path() {
  case ":$PATH:" in *":$HOME/.local/bin:"*) return 0 ;; esac
  if [ "$NO_MODIFY_PATH" = "1" ]; then
    warn "Local bin ($HOME/.local/bin) is not on PATH. Add: export PATH=\"\$HOME/.local/bin:\$PATH\""; return 0
  fi
  local rc="$HOME/.profile"
  case "${SHELL:-}" in
    */zsh) rc="$HOME/.zshrc" ;;
    */bash)
      if [ "$PLATFORM" = "macos" ] && [ -f "$HOME/.bash_profile" ] && [ ! -f "$HOME/.bashrc" ]; then
        rc="$HOME/.bash_profile"
      else
        rc="$HOME/.bashrc"
      fi ;;
  esac
  if [ -f "$rc" ] && grep -q '# >>> herdr-sdd >>>' "$rc"; then return 0; fi
  log "Adding ~/.local/bin to $rc"
  if [ "$DRY_RUN" = "1" ]; then printf '[dry-run] append PATH block to %s\n' "$rc"; return 0; fi
  printf '\n%s\n%s\n%s\n' \
    '# >>> herdr-sdd >>>' \
    "case \":\$PATH:\" in *\":\$HOME/.local/bin:\"*) ;; *) export PATH=\"\$HOME/.local/bin:\$PATH\" ;; esac" \
    '# <<< herdr-sdd <<<' >> "$rc"
}

configure_herdr() {
  local herdr_bin win_hit cfg pair cli kind
  herdr_bin="$(find_native_bin herdr || true)"
  if [ -z "$herdr_bin" ]; then
    win_hit="$(find_windows_exe herdr || true)"
    if [ -n "$win_hit" ]; then
      warn "Only Windows Herdr found ($win_hit); do not call herdr.exe from WSL. Install native Linux Herdr inside WSL: curl -fsSL https://herdr.dev/install.sh | sh"
    else
      warn "Herdr 0.9.5+ not found. Install it with: curl -fsSL https://herdr.dev/install.sh | sh"
    fi
    return 0
  fi
  [ "$NO_SIDEBAR" = "1" ] && return 0
  cfg="${XDG_CONFIG_HOME:-$HOME/.config}/herdr/config.toml"
  log "Configuring Herdr sidebar tokens in $cfg"
  run_cmd "$HOME/.local/bin/herdr-hud" setup-sidebar --config "$cfg" >/dev/null || warn "setup-sidebar exited non-zero"
  if [ "$DRY_RUN" = "0" ] && "$herdr_bin" status server >/dev/null 2>&1; then
    "$herdr_bin" server reload-config >/dev/null 2>&1 || true
  fi
  for pair in "claude:claude" "agy:antigravity-cli" "codex:codex" "copilot:copilot"; do
    cli="${pair%%:*}"; kind="${pair#*:}"
    if find_native_bin "$cli" >/dev/null 2>&1; then
      run_cmd "$herdr_bin" integration install "$kind" >/dev/null 2>&1 || true
    fi
  done
}

check_egm() {
  local claude_egm=""
  if [ -d "$HOME/.claude/plugins" ]; then
    claude_egm="$(find "$HOME/.claude/plugins" -maxdepth 3 -name 'egm' 2>/dev/null || true)"
  fi
  if [ -d "$HOME/.gemini/config/plugins/egm" ] || [ -n "$claude_egm" ] || [ -d "$HOME/.codex/plugins/egm" ]; then
    log "egm plugin detected."; return 0
  fi
  warn "egm (google/elephant-goldfish-model) not detected (required for Tier M/L spec reviews):"
  find_native_bin claude >/dev/null 2>&1 && printf '  claude plugin marketplace add google/elephant-goldfish-model && claude plugin install egm@egm\n'
  find_native_bin agy >/dev/null 2>&1 && printf '  agy plugin install https://github.com/google/elephant-goldfish-model\n'
  find_native_bin codex >/dev/null 2>&1 && printf '  codex plugin marketplace add google/elephant-goldfish-model && codex plugin add egm@egm\n'
  return 0
}

do_uninstall() {
  local s pair hdir
  local -a dirs=("$HOME/.agents/skills")
  for pair in "${HARNESS_SKILL_MAP[@]}"; do
    dirs+=("${pair#*:}")
  done
  [ -L "$HOME/.local/bin/herdr-hud" ] && run_cmd rm -f "$HOME/.local/bin/herdr-hud"
  for hdir in "${dirs[@]}"; do
    for s in "${SKILLS[@]}"; do [ -L "$hdir/$s" ] && run_cmd rm -f "$hdir/$s"; done
  done
  log "Removed managed herdr-sdd symlinks."
}

main() {
  parse_args "$@"; detect_platform
  [ "$UNINSTALL" = "1" ] && { do_uninstall; exit 0; }
  log "Installing Herdr SDD Stack (platform: $PLATFORM)"
  resolve_repo_dir
  check_prereqs
  install_links
  ensure_local_bin_on_path
  configure_herdr
  check_egm
  log "Done! Open a new shell (if PATH was updated) and run: herdr-hud --version"
}

main "$@"
