#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${HERDR_SDD_REPO_URL:-https://github.com/igenexxx/herdr-sdd.git}"
DEFAULT_HOME="${HERDR_SDD_HOME:-$HOME/.local/share/herdr-sdd}"
WIN_MOUNT="${HERDR_SDD_WIN_MOUNT_PREFIX:-/mnt}"
SKILLS=(herdr-hud herdr-orchestrate repo-context interactive-architecture-guide)
HARNESS_SKILL_MAP=(
  ".claude:.claude/skills"
  ".gemini:.gemini/config/skills"
  ".codex:.codex/skills"
  ".copilot:.copilot/skills"
  ".cursor:.cursor/skills"
  ".config/opencode:.config/opencode/skills"
  ".hermes:.hermes/skills"
  ".kiro:.kiro/skills"
  ".pi:.pi/agent/skills"
)

UNINSTALL=0; DRY_RUN=0; NO_MODIFY_PATH=0; NO_SIDEBAR=0; NO_PLUGIN=0
EXPLICIT_REPO_DIR=""; PLATFORM=""; REPO_DIR=""

log()  { printf '[herdr-sdd] %s\n' "$*"; }
warn() { printf '[herdr-sdd] WARN: %s\n' "$*" >&2; }
die()  { printf '[herdr-sdd] ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
  printf '%s\n' \
    "Usage: ./install.sh [OPTIONS]" "" \
    "Install or uninstall the Herdr SDD Stack (skills, herdr-hud, herdr-sdd-doctor," \
    "herdr-sdd-mcp, and native Herdr plugin) on macOS, WSL, or Linux." "" \
    "Options:" \
    "  --uninstall        Remove managed symlinks and unlink native plugin" \
    "  --dry-run          Print planned actions without changing the filesystem" \
    "  --no-modify-path   Do not append ~/.local/bin to shell rc files" \
    "  --no-sidebar       Skip herdr-hud setup-sidebar and Herdr integration upgrades" \
    "  --no-plugin        Skip linking/unlinking the native herdr-sdd Herdr plugin" \
    "  --repo-dir <dir>   Use an explicit local herdr-sdd checkout" \
    "  -h, --help         Show this help message"
}

parse_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --uninstall) UNINSTALL=1 ;;
      --dry-run) DRY_RUN=1 ;;
      --no-modify-path) NO_MODIFY_PATH=1 ;;
      --no-sidebar) NO_SIDEBAR=1 ;;
      --no-plugin) NO_PLUGIN=1 ;;
      --repo-dir) [ "$#" -ge 2 ] || die "--repo-dir requires a path"; EXPLICIT_REPO_DIR="$2"; shift ;;
      -h|--help) usage; exit 0 ;;
      *) die "Unknown option: $1 (use --help)" ;;
    esac
    shift
  done
}

run_cmd()   { if [ "$DRY_RUN" = "1" ]; then printf '[dry-run] %s\n' "$*"; else "$@"; fi; }
run_quiet() { if [ "$DRY_RUN" = "1" ]; then printf '[dry-run] %s\n' "$*"; else "$@" >/dev/null; fi; }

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
    dir="${rest%%:*}"; rest="${rest#*:}"
    [ -n "$dir" ] || continue
    if [ "$PLATFORM" = "wsl" ]; then
      case "$dir" in "$WIN_MOUNT"/[a-zA-Z]|"$WIN_MOUNT"/[a-zA-Z]/*) continue ;; esac
    fi
    if [ -f "$dir/$cmd" ] && [ -x "$dir/$cmd" ]; then printf '%s\n' "$dir/$cmd"; return 0; fi
  done
  return 1
}

find_windows_exe() {
  local cmd="$1" rest="${PATH:-}:" dir
  [ "$PLATFORM" = "wsl" ] || return 1
  while [ -n "$rest" ]; do
    dir="${rest%%:*}"; rest="${rest#*:}"
    [ -n "$dir" ] || continue
    case "$dir" in "$WIN_MOUNT"/[a-zA-Z]|"$WIN_MOUNT"/[a-zA-Z]/*)
      [ -f "$dir/$cmd.exe" ] && { printf '%s\n' "$dir/$cmd.exe"; return 0; }
      [ -f "$dir/$cmd" ] && { printf '%s\n' "$dir/$cmd"; return 0; }
    ;; esac
  done
  return 1
}

resolve_repo_dir() {
  if [ -n "$EXPLICIT_REPO_DIR" ]; then
    [ -f "$EXPLICIT_REPO_DIR/skills/herdr-hud/bin/herdr-hud" ] || die "Invalid --repo-dir: $EXPLICIT_REPO_DIR"
    REPO_DIR="$(cd "$EXPLICIT_REPO_DIR" && pwd -P)"; return
  fi
  local src="${BASH_SOURCE[0]:-}" script_dir git_bin
  if [ -n "$src" ] && [ -f "$src" ]; then
    script_dir="$(cd "$(dirname "$src")" && pwd -P)"
    [ -f "$script_dir/skills/herdr-hud/bin/herdr-hud" ] && { REPO_DIR="$script_dir"; return; }
  fi
  git_bin="$(find_native_bin git || true)"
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
  local bin_path tmp
  for bin_path in "$REPO_DIR/skills/herdr-hud/bin/herdr-hud" "$REPO_DIR/plugin/herdr-sdd-doctor" "$REPO_DIR/mcp_server/herdr-sdd-mcp"; do
    [ -f "$bin_path" ] || continue
    if LC_ALL=C grep -q $'\r' "$bin_path" 2>/dev/null; then
      log "Stripping CRLF line endings from $bin_path"
      if [ "$DRY_RUN" = "0" ]; then
        tmp="$(mktemp)" && tr -d '\r' < "$bin_path" > "$tmp" && mv "$tmp" "$bin_path"
      fi
    fi
    run_cmd chmod +x "$bin_path"
  done
}

harness_skill_dirs() {
  local pair root dir
  for pair in "${HARNESS_SKILL_MAP[@]}"; do
    root="$HOME/${pair%%:*}"; dir="$HOME/${pair#*:}"
    [ -d "$root" ] && printf '%s\n' "$dir"
  done
}

install_links() {
  local herdr_bin s hdir
  fix_bin_permissions
  run_cmd mkdir -p "$HOME/.local/bin" "$HOME/.agents/skills"
  run_cmd ln -sfn "$REPO_DIR/skills/herdr-hud/bin/herdr-hud" "$HOME/.local/bin/herdr-hud"
  if [ -f "$REPO_DIR/plugin/herdr-sdd-doctor" ]; then run_cmd ln -sfn "$REPO_DIR/plugin/herdr-sdd-doctor" "$HOME/.local/bin/herdr-sdd-doctor"; fi
  if [ -f "$REPO_DIR/mcp_server/herdr-sdd-mcp" ]; then run_cmd ln -sfn "$REPO_DIR/mcp_server/herdr-sdd-mcp" "$HOME/.local/bin/herdr-sdd-mcp"; fi
  for s in "${SKILLS[@]}"; do run_cmd ln -sfn "$REPO_DIR/skills/$s" "$HOME/.agents/skills/$s"; done
  herdr_bin="$(find_native_bin herdr || true)"
  if [ -n "$herdr_bin" ] && [ ! -f "$HOME/.agents/skills/herdr/SKILL.md" ]; then
    log "Bootstrapping base herdr skill via herdr --skill"
    run_cmd mkdir -p "$HOME/.agents/skills/herdr"
    if [ "$DRY_RUN" = "0" ]; then "$herdr_bin" --skill > "$HOME/.agents/skills/herdr/SKILL.md" 2>/dev/null || warn "Could not export herdr --skill"; fi
  fi
  while IFS= read -r hdir; do
    [ -n "$hdir" ] || continue
    run_cmd mkdir -p "$hdir"
    for s in "${SKILLS[@]}"; do run_cmd ln -sfn "$HOME/.agents/skills/$s" "$hdir/$s"; done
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
      else rc="$HOME/.bashrc"; fi ;;
  esac
  if [ -f "$rc" ] && grep -q '# >>> herdr-sdd >>>' "$rc"; then return 0; fi
  log "Adding ~/.local/bin to $rc"
  if [ "$DRY_RUN" = "1" ]; then printf '[dry-run] append PATH block to %s\n' "$rc"; return 0; fi
  printf '\n%s\n%s\n%s\n' '# >>> herdr-sdd >>>' \
    "case \":\$PATH:\" in *\":\$HOME/.local/bin:\"*) ;; *) export PATH=\"\$HOME/.local/bin:\$PATH\" ;; esac" \
    '# <<< herdr-sdd <<<' >> "$rc"
}

configure_herdr() {
  local herdr_bin py_bin win_hit cfg server_running=0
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
  if "$herdr_bin" status server >/dev/null 2>&1; then server_running=1; fi
  if [ "$NO_SIDEBAR" = "0" ]; then
    cfg="${XDG_CONFIG_HOME:-$HOME/.config}/herdr/config.toml"
    log "Configuring Herdr sidebar tokens in $cfg"
    run_quiet "$HOME/.local/bin/herdr-hud" setup-sidebar --config "$cfg" || warn "setup-sidebar exited non-zero"
    if [ "$DRY_RUN" = "0" ] && [ "$server_running" = "1" ]; then
      "$herdr_bin" server reload-config >/dev/null 2>&1 || true
    fi
    py_bin="$(find_native_bin python3 || true)"
    if [ -n "$py_bin" ] && [ -f "$REPO_DIR/plugin/doctor.py" ]; then
      log "Upgrading outdated Herdr harness integrations via doctor.py"
      run_quiet "$py_bin" "$REPO_DIR/plugin/doctor.py" --fix-integrations || warn "doctor.py --fix-integrations exited non-zero"
    fi
  fi
  if [ "$NO_PLUGIN" = "0" ] && [ -f "$REPO_DIR/herdr-plugin.toml" ]; then
    if [ "$server_running" = "1" ]; then
      log "Linking native Herdr plugin herdr-sdd from $REPO_DIR"
      if [ "$DRY_RUN" = "1" ]; then
        printf '[dry-run] %s plugin link %s\n' "$herdr_bin" "$REPO_DIR"
      elif ! "$herdr_bin" plugin link "$REPO_DIR" >/dev/null 2>&1; then
        "$herdr_bin" plugin unlink herdr-sdd >/dev/null 2>&1 || true
        "$herdr_bin" plugin link "$REPO_DIR" >/dev/null || warn "herdr plugin link failed (run manually: herdr plugin link \"$REPO_DIR\")"
      fi
    else
      warn "Herdr server not running; skipping herdr plugin link (run later: herdr plugin link \"$REPO_DIR\")."
    fi
  fi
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
  local s pair hdir herdr_bin
  local -a dirs=("$HOME/.agents/skills")
  for pair in "${HARNESS_SKILL_MAP[@]}"; do dirs+=("$HOME/${pair#*:}"); done
  [ -L "$HOME/.local/bin/herdr-hud" ] && run_cmd rm -f "$HOME/.local/bin/herdr-hud"
  [ -L "$HOME/.local/bin/herdr-sdd-doctor" ] && run_cmd rm -f "$HOME/.local/bin/herdr-sdd-doctor"
  [ -L "$HOME/.local/bin/herdr-sdd-mcp" ] && run_cmd rm -f "$HOME/.local/bin/herdr-sdd-mcp"
  for hdir in "${dirs[@]}"; do
    for s in "${SKILLS[@]}"; do [ -L "$hdir/$s" ] && run_cmd rm -f "$hdir/$s"; done
  done
  herdr_bin="$(find_native_bin herdr || true)"
  if [ "$NO_PLUGIN" = "0" ] && [ -n "$herdr_bin" ]; then
    run_quiet "$herdr_bin" plugin unlink herdr-sdd 2>/dev/null || true
  fi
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
  log "Done! Open a new shell (if PATH was updated) and run: herdr-hud --version && herdr-sdd-doctor && herdr-sdd-mcp --version"
}

main "$@"
