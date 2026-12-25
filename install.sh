#!/usr/bin/env bash
set -Eeuo pipefail

REPO_URL="${SCARLETT_REPO:-https://github.com/MahanBiabani/Scarlett.git}"
REPO_BRANCH="${SCARLETT_BRANCH:-}"
INSTALL_DIR="${SCARLETT_DIR:-$HOME/Projects/Scarlett}"
VENV_NAME="Scarlett_env"
MIN_PY_MINOR=11
MIN_NODE_MAJOR=18
NVM_VERSION="v0.40.1"

USE_PROXY=0
SKIP_SYSTEM=0
SKIP_PLAYWRIGHT=0
MAKE_DESKTOP=0
SETUP_YDOTOOL=0

usage() {
  cat <<'USAGE'
Scarlett installer for Linux

Remote:  curl -fsSL https://raw.githubusercontent.com/MahanBiabani/Scarlett/main/install.sh | bash
         curl -fsSL <url> | bash -s -- --proxy --desktop
Local:   bash install.sh [options]

Options:
  --dir PATH          where to clone the repo (default: ~/Projects/Scarlett)
  --proxy             download everything through proxychains4 (off by default)
  --desktop           create a launcher script and an app-menu entry
  --skip-system       do not install system packages
  --skip-playwright   do not download the Playwright browser
  --setup-ydotool     give ydotool access to /dev/uinput (adds you to the "input" group)
  -h, --help          show this help

Environment:
  SCARLETT_REPO, SCARLETT_BRANCH, SCARLETT_DIR   repository url, branch, target directory
  PYTHON=/path/to/python                         interpreter for the virtual environment
  GEMINI_API_KEY=...                             written to backend/.env without prompting
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
  --proxy) USE_PROXY=1 ;;
  --no-proxy) USE_PROXY=0 ;;
  --desktop) MAKE_DESKTOP=1 ;;
  --skip-system) SKIP_SYSTEM=1 ;;
  --skip-playwright) SKIP_PLAYWRIGHT=1 ;;
  --setup-ydotool) SETUP_YDOTOOL=1 ;;
  --dir)
    shift
    [ $# -gt 0 ] || {
      echo "--dir needs a path" >&2; exit 2
    }
    INSTALL_DIR="$1"
    ;;
  -h | --help)
    usage; exit 0
    ;;
  *)
    echo "Unknown option: $1 (try --help)" >&2; exit 2
    ;;
  esac
  shift
done

if [ -t 1 ]; then
  C_RED=$'\033[31m'
  C_GRN=$'\033[32m'
  C_YEL=$'\033[33m'
  C_CYN=$'\033[36m'
  C_BLD=$'\033[1m'
  C_OFF=$'\033[0m'
else
  C_RED=""
  C_GRN=""
  C_YEL=""
  C_CYN=""
  C_BLD=""
  C_OFF=""
fi

step() { printf '\n%s==> %s%s\n' "$C_BLD$C_CYN" "$1" "$C_OFF"; }
ok() { printf '  %s✓%s %s\n' "$C_GRN" "$C_OFF" "$1"; }
warn() { printf '  %s!%s %s\n' "$C_YEL" "$C_OFF" "$1"; }
die() {
  printf '  %s✗ %s%s\n' "$C_RED" "$1" "$C_OFF" >&2; exit 1
}

trap 'printf "\n%s✗ Failed at line %s: %s%s\n" "$C_RED" "$LINENO" "$BASH_COMMAND" "$C_OFF" >&2' ERR

have() { command -v "$1" >/dev/null 2>&1; }

[ "$(uname -s)" = "Linux" ] || die "This script is for Linux. On Windows use install.ps1"

if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi

PX=()
PROXY_CONF=""
ROOT=""
VENV=""
PM="none"
PM_REFRESHED=0

detect_pm() {
  if have pacman; then
    PM=pacman
  elif have apt-get; then
    PM=apt
  elif have dnf; then
    PM=dnf
  elif have zypper; then
    PM=zypper
  else
    PM=none
  fi
}

is_wayland() {
  [ -n "${WAYLAND_DISPLAY:-}" ] || [ "${XDG_SESSION_TYPE:-}" = "wayland" ]
}

os_id() {
  (. /etc/os-release 2>/dev/null && echo "${ID:-unknown}") || echo unknown
}

pm_refresh() {
  [ "$PM_REFRESHED" -eq 1 ] && return 0
  case "$PM" in
  apt) $SUDO "${PX[@]}" apt-get update ;;
  zypper) $SUDO "${PX[@]}" zypper --non-interactive refresh ;;
  esac
  PM_REFRESHED=1
}

pm_install() {
  case "$PM" in
  pacman) $SUDO "${PX[@]}" pacman -S --needed --noconfirm "$@" ;;
  apt) $SUDO "${PX[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y "$@" ;;
  dnf) $SUDO "${PX[@]}" dnf install -y "$@" ;;
  zypper) $SUDO "${PX[@]}" zypper --non-interactive install --no-recommends "$@" ;;
  *) return 1 ;;
  esac
}

proxychains_pkg() {
  case "$PM" in
  apt) echo proxychains4 ;;
  pacman | dnf | zypper) echo proxychains-ng ;;
  esac
}

pm_install_optional() {
  local p
  for p in "$@"; do
    pm_install "$p" >/dev/null 2>&1 && ok "Installed $p" || warn "Could not install optional package: $p"
  done
}

need_sudo_check() {
  if [ -n "$SUDO" ] && ! have sudo; then
    die "sudo is required for system packages (run as root, install sudo, or use --skip-system)"
  fi
}

enable_rpmfusion() {
  [ "$(os_id)" = "fedora" ] || return 0
  rpm -q rpmfusion-free-release >/dev/null 2>&1 && return 0
  local rel
  rel="$(rpm -E %fedora)"
  $SUDO dnf install -y "https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-${rel}.noarch.rpm" || warn "Could not enable RPM Fusion (needed for VLC)"
}

install_base_tools() {
  step "Base tools (git, curl, proxychains)"
  local missing=()
  have git || missing+=(git)
  have curl || missing+=(curl)
  if [ "$USE_PROXY" -eq 1 ] && ! have proxychains4 && [ "$PM" != "none" ]; then
    missing+=("$(proxychains_pkg)")
  fi

  if [ "${#missing[@]}" -eq 0 ]; then
    ok "All present"
    return 0
  fi
  if [ "$SKIP_SYSTEM" -eq 1 ] || [ "$PM" = "none" ]; then
    have git || die "git is required"
    have curl || die "curl is required"
    return 0
  fi
  need_sudo_check
  pm_refresh
  pm_install "${missing[@]}" ca-certificates
  ok "Installed: ${missing[*]}"
}

find_proxy_conf() {
  local c
  for c in "${PROXYCHAINS_CONF_FILE:-}" "$PWD/proxychains.conf" "$HOME/.proxychains/proxychains.conf" /etc/proxychains.conf /etc/proxychains4.conf /etc/proxychains/proxychains.conf; do
    if [ -n "$c" ] && [ -f "$c" ]; then
      echo "$c"
      return 0
    fi
  done
  return 1
}

setup_proxy() {
  step "Proxy"
  if [ "$USE_PROXY" -eq 0 ]; then
    warn "Off, everything downloads directly (use --proxy to go through proxychains4)"
    return 0
  fi
  have proxychains4 || die "proxychains4 is not installed. Install it (pacman: proxychains-ng, apt: proxychains4) or run without --proxy"
  PROXY_CONF="$(find_proxy_conf)" || die "No proxychains config found. Create /etc/proxychains.conf or ~/.proxychains/proxychains.conf, or run without --proxy"
  PX=(env "PROXYCHAINS_CONF_FILE=$PROXY_CONF" proxychains4 -q)
  if "${PX[@]}" curl -fsS -o /dev/null --max-time 25 https://pypi.org/simple/pip/; then
    ok "All downloads go through proxychains4 ($PROXY_CONF)"
  else
    die "proxychains4 cannot reach the internet with $PROXY_CONF. Start your proxy or fix the config, or run without --proxy"
  fi
}

resolve_root() {
  step "Repository"
  local here=""
  if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  fi

  if [ -n "$here" ] && [ -f "$here/backend/server.py" ] && [ -f "$here/package.json" ]; then
    ROOT="$here"
    ok "Using the repository this script lives in: $ROOT"
  elif [ -f "$PWD/backend/server.py" ] && [ -f "$PWD/package.json" ]; then
    ROOT="$PWD"
    ok "Using the repository in the current directory: $ROOT"
  elif [ -d "$INSTALL_DIR/.git" ]; then
    ROOT="$INSTALL_DIR"
    if [ -z "$(git -C "$ROOT" status --porcelain)" ]; then
      "${PX[@]}" git -C "$ROOT" pull --ff-only && ok "Updated existing clone: $ROOT" || warn "Could not fast-forward $ROOT, continuing with what is there"
    else
      warn "Local changes in $ROOT, skipping git pull"
    fi
  else
    if [ -e "$INSTALL_DIR" ] && [ -n "$(ls -A "$INSTALL_DIR" 2>/dev/null)" ]; then
      die "$INSTALL_DIR exists and is not an empty Scarlett clone. Use --dir to pick another location"
    fi
    mkdir -p "$(dirname "$INSTALL_DIR")"
    local args=(clone)
    [ -n "$REPO_BRANCH" ] && args+=(--branch "$REPO_BRANCH")
    args+=("$REPO_URL" "$INSTALL_DIR")
    "${PX[@]}" git "${args[@]}"
    ROOT="$INSTALL_DIR"
    ok "Cloned into $ROOT"
  fi

  [ -f "$ROOT/backend/server.py" ] && [ -f "$ROOT/package.json" ] || die "$ROOT does not look like the Scarlett repository"
  VENV="$ROOT/$VENV_NAME"
}

# Optional tools for mouse/keyboard control and brightness, chosen by desktop.
install_desktop_tools() {
  local desktop="${XDG_CURRENT_DESKTOP:-}"
  pm_install_optional brightnessctl

  if ! is_wayland; then
    pm_install_optional xdotool
    return 0
  fi

  if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]; then
    pm_install_optional wlrctl wtype
    case "$PM" in
    pacman) pm_install_optional python-gobject at-spi2-core ;;
    apt) pm_install_optional python3-gi gir1.2-atspi-2.0 at-spi2-core ;;
    dnf) pm_install_optional python3-gobject at-spi2-core ;;
    zypper) pm_install_optional python3-gobject at-spi2-core typelib-1_0-Atspi-2_0 ;;
    esac
  elif [[ "$desktop" == *KDE* ]]; then
    pm_install_optional ydotool
  elif [[ "$desktop" != *GNOME* ]]; then
    pm_install_optional wlrctl wtype ydotool
  fi
}

setup_ydotool() {
  [ "$SETUP_YDOTOOL" -eq 1 ] || return 0
  step "ydotool"
  if [ "$(id -u)" -eq 0 ]; then
    warn "Run the installer as your normal user to set up ydotool"
    return 0
  fi
  have ydotool || pm_install_optional ydotool
  have ydotool || { warn "ydotool is not installed, skipping its setup"; return 0; }

  local unit="" u
  for u in ydotool.service ydotoold.service; do
    if systemctl --user cat "$u" >/dev/null 2>&1; then unit="$u"; break; fi
  done
  if [ -z "$unit" ]; then
    warn "No ydotool user service found. See 'ydotool setup' in the README"
    return 0
  fi

  if echo 'KERNEL=="uinput", MODE="0660", GROUP="input"' | $SUDO tee /etc/udev/rules.d/80-uinput.rules >/dev/null &&
    $SUDO usermod -aG input "$(id -un)" &&
    systemctl --user enable "$unit"; then
    ok "ydotool configured. Reboot before using it"
  else
    warn "ydotool setup failed. See 'ydotool setup' in the README"
  fi
}

install_system() {
  step "System packages ($PM)"
  if [ "$SKIP_SYSTEM" -eq 1 ]; then
    warn "Skipped (--skip-system)"
    return 0
  fi
  if [ "$PM" = "none" ]; then
    warn "No supported package manager found (pacman, apt, dnf, zypper)."
    warn "Install manually: python 3.$MIN_PY_MINOR+ with venv and tkinter, a C compiler, portaudio headers, libvlc, ffmpeg, nss, nodejs $MIN_NODE_MAJOR+, npm, proxychains4"
    return 0
  fi

  need_sudo_check
  pm_refresh

  case "$PM" in
  pacman)
    pm_install base-devel python tk portaudio nss vlc vlc-plugins-all
    pm_install_optional ffmpeg proxychains-ng playerctl libpulse tesseract tesseract-data-eng xdg-utils
    have node && have npm || pm_install nodejs npm
    is_wayland && pm_install_optional grim
    ;;
  apt)
    pm_install build-essential python3 python3-venv python3-dev python3-tk portaudio19-dev libvlc-dev vlc libnss3
    pm_install_optional ffmpeg proxychains4 playerctl pulseaudio-utils tesseract-ocr xdg-utils
    have node && have npm || pm_install nodejs npm
    is_wayland && pm_install_optional grim
    ;;
  dnf)
    enable_rpmfusion
    pm_install gcc gcc-c++ make python3 python3-devel python3-tkinter portaudio-devel nss
    pm_install_optional vlc ffmpeg-free proxychains-ng playerctl pulseaudio-utils tesseract xdg-utils
    have node && have npm || pm_install nodejs npm
    is_wayland && pm_install_optional grim
    ;;
  zypper)
    pm_install gcc gcc-c++ make python3 python3-devel python3-tk portaudio-devel mozilla-nss
    pm_install_optional vlc ffmpeg proxychains-ng playerctl pulseaudio-utils tesseract-ocr xdg-utils
    is_wayland && pm_install_optional grim
    ;;
  esac
  install_desktop_tools
  ok "System packages done"
}

node_ok() {
  have node && have npm || return 1
  local major
  major="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
  [ "$major" -ge "$MIN_NODE_MAJOR" ]
}

ensure_node() {
  step "Node.js"
  if [ -s "$HOME/.nvm/nvm.sh" ] && ! node_ok; then
    set +u
    . "$HOME/.nvm/nvm.sh"
    set -u
  fi
  if node_ok; then
    ok "Node $(node -v), npm $(npm -v)"
    return 0
  fi
  warn "Node.js $MIN_NODE_MAJOR+ not available, installing it with nvm into ~/.nvm"
  export NVM_DIR="$HOME/.nvm"
  if [ ! -s "$NVM_DIR/nvm.sh" ]; then
    "${PX[@]}" curl -fsSL "https://raw.githubusercontent.com/nvm-sh/nvm/$NVM_VERSION/install.sh" | PROFILE=/dev/null bash
  fi
  "${PX[@]}" bash -c '. "$NVM_DIR/nvm.sh" && nvm install 20'
  set +u
  . "$NVM_DIR/nvm.sh"
  nvm use 20 >/dev/null
  set -u
  node_ok || die "Could not get a working Node.js $MIN_NODE_MAJOR+"
  ok "Node $(node -v) installed through nvm"
  warn "nvm only affects shells that load it. The generated launcher (--desktop) loads it for you"
}

find_python() {
  local candidates=() c minor
  [ -n "${PYTHON:-}" ] && candidates+=("$PYTHON")
  candidates+=(python3.12 python3.13 python3.11 python3 python)
  for c in "${candidates[@]}"; do
    have "$c" || continue
    minor="$("$c" -c 'import sys; print(sys.version_info.minor if sys.version_info.major == 3 else 0)' 2>/dev/null || echo 0)"
    if [ "$minor" -ge "$MIN_PY_MINOR" ]; then
      command -v "$c"
      return 0
    fi
  done
  return 1
}

ensure_uv() {
  have uv && return 0
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
  have uv && return 0
  "${PX[@]}" curl -LsSf https://astral.sh/uv/install.sh | UV_NO_MODIFY_PATH=1 sh
  export PATH="$HOME/.local/bin:$PATH"
  have uv
}

setup_venv() {
  step "Python virtual environment ($VENV_NAME)"

  if [ -e "$VENV" ] && ! "$VENV/bin/python" -c 'import sys' >/dev/null 2>&1; then
    warn "Existing $VENV_NAME is broken, recreating"
    rm -rf "$VENV"
  fi

  if [ -x "$VENV/bin/python" ]; then
    ok "Reusing $VENV_NAME ($("$VENV/bin/python" --version))"
  else
    local py=""
    py="$(find_python)" || py=""
    if [ -n "$py" ] && "$py" -m venv "$VENV" >/dev/null 2>&1; then
      ok "Created $VENV_NAME with $("$VENV/bin/python" --version)"
    else
      rm -rf "$VENV"
      warn "No usable system Python 3.$MIN_PY_MINOR+ with venv support, using uv to provide Python 3.12"
      ensure_uv || die "Could not install uv. Install Python 3.$MIN_PY_MINOR+ yourself, or set PYTHON=/path/to/python"
      "${PX[@]}" uv venv --seed --python 3.12 "$VENV"
      ok "Created $VENV_NAME with $("$VENV/bin/python" --version) (managed by uv)"
    fi
  fi

  "$VENV/bin/python" -c 'import tkinter' >/dev/null 2>&1 || warn "tkinter is missing in this Python, pyautogui (X11 input) will not work"
}

pip_install() {
  if [ "$USE_PROXY" -eq 0 ] && have uv; then
    uv pip install --python "$VENV/bin/python" "$@"
  else
    "${PX[@]}" "$VENV/bin/python" -m pip install --disable-pip-version-check "$@"
  fi
}

install_python_deps() {
  step "Python dependencies"
  local req
  req="$(mktemp)"

  {
    grep -viE '^[[:space:]]*(ddgs|browser-use|browser_use)[[:space:]]*$' "$ROOT/requirements.txt" || true
    echo
    echo "paho-mqtt>=2.0"
    echo "ddgs"
    echo "browser-use>=1.0,<2"
  } >"$req"

  if { [ "$USE_PROXY" -eq 1 ] || ! have uv; } && ! "$VENV/bin/python" -m pip --version >/dev/null 2>&1; then
    "$VENV/bin/python" -m ensurepip --upgrade
  fi
  if [ "$USE_PROXY" -eq 1 ] || ! have uv; then
    "${PX[@]}" "$VENV/bin/python" -m pip install --disable-pip-version-check --upgrade pip setuptools wheel
  fi

  pip_install -r "$req"
  rm -f "$req"
  ok "Python packages installed"
}

install_playwright() {
  step "Playwright browser"
  if [ "$SKIP_PLAYWRIGHT" -eq 1 ]; then
    warn "Skipped (--skip-playwright)"
    return 0
  fi
  if "${PX[@]}" "$VENV/bin/python" -m playwright install chromium; then
    ok "Chromium installed for Playwright"
  else
    warn "Playwright browser download failed. Retry: $VENV/bin/python -m playwright install chromium"
  fi
}

setup_env_file() {
  step "backend/.env"
  local env_file="$ROOT/backend/.env"
  local example="$ROOT/backend/.env.example"
  local key="${GEMINI_API_KEY:-}"

  if [ -f "$env_file" ]; then
    ok "Already exists, left untouched"
    chmod 600 "$env_file" 2>/dev/null || true
    return 0
  fi

  [ -f "$example" ] || die "backend/.env.example is missing"

  if [ -z "$key" ] && [ -t 1 ] && [ -r /dev/tty ]; then
    read -r -p "  Gemini API key (Enter to skip): " key </dev/tty 2>/dev/null || key=""
  fi

  awk -v key="$key" '
        BEGIN { FS = "="; OFS = "=" }
        $1 == "OS" { print "OS", "Linux"; next }
        $1 == "GEMINI_API_KEY" && key != "" { print "GEMINI_API_KEY", key; next }
        { print }
    ' "$example" >"$env_file"
  chmod 600 "$env_file"

  if [ -n "$key" ]; then ok "Created with your Gemini key"; else warn "Created without a Gemini key, set GEMINI_API_KEY in backend/.env"; fi
}

extract_electron() {
  local cache="${electron_config_cache:-${ELECTRON_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/electron}}"
  "$VENV/bin/python" - "$1" "$cache" <<'PY'
import glob, json, os, platform, sys, zipfile

pkg_dir, cache = sys.argv[1], sys.argv[2]
version = json.load(open(os.path.join(pkg_dir, "package.json")))["version"]
arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower(), "x64")
zips = glob.glob(os.path.join(cache, "**", f"electron-v{version}-linux-{arch}.zip"), recursive=True)
if not zips:
    sys.exit(1)

dist = os.path.join(pkg_dir, "dist")
os.makedirs(dist, exist_ok=True)
with zipfile.ZipFile(zips[0]) as archive:
    for info in archive.infolist():
        archive.extract(info, dist)
        mode = (info.external_attr >> 16) & 0o7777
        if mode:
            os.chmod(os.path.join(dist, info.filename), mode)

typedefs = os.path.join(dist, "electron.d.ts")
if os.path.exists(typedefs):
    os.replace(typedefs, os.path.join(pkg_dir, "electron.d.ts"))
with open(os.path.join(pkg_dir, "path.txt"), "w") as handle:
    handle.write("electron")
PY
}

install_frontend() {
  step "Frontend dependencies"
  cd "$ROOT"
  if [ -f package-lock.json ]; then
    "${PX[@]}" npm ci --no-audit --no-fund || "${PX[@]}" npm install --no-audit --no-fund
  else
    "${PX[@]}" npm install --no-audit --no-fund
  fi
  local electron_dir="$ROOT/node_modules/electron"
  if [ ! -f "$electron_dir/path.txt" ]; then
    warn "Electron binary is missing (npm 12+ blocks install scripts), fetching it now"
    "${PX[@]}" node "$electron_dir/install.js" || true
  fi
  if [ ! -f "$electron_dir/path.txt" ]; then
    warn "Electron's installer exited without extracting the binary on Node $(node -v), extracting the downloaded zip directly"
    extract_electron "$electron_dir" || true
  fi
  [ -f "$electron_dir/path.txt" ] || die "Electron download failed. Check your proxy, or set ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/ and re-run"
  ok "Node packages installed"
}

create_desktop_entry() {
  step "Launcher"
  if [ "$MAKE_DESKTOP" -eq 0 ]; then
    warn "Skipped (use --desktop to create a launcher and app-menu entry)"
    return 0
  fi

  local launcher="$ROOT/launch.sh"
  cat >"$launcher" <<LAUNCH
#!/usr/bin/env bash
cd "$ROOT" || exit 1
mkdir -p logs
if [ -s "\$HOME/.nvm/nvm.sh" ]; then . "\$HOME/.nvm/nvm.sh"; fi
. "$VENV/bin/activate"
if command -v proxychains4 >/dev/null 2>&1; then
    proxychains4 -q python backend/server.py >logs/backend.log 2>&1 &
else
    python backend/server.py >logs/backend.log 2>&1 &
fi
BACKEND_PID=\$!
trap 'kill \$BACKEND_PID 2>/dev/null' EXIT INT TERM
npm run dev >logs/frontend.log 2>&1
LAUNCH
  chmod +x "$launcher"

  local apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  mkdir -p "$apps"
  local icon=""
  [ -f "$ROOT/assets/logo.png" ] && icon="Icon=$ROOT/assets/logo.png"

  cat >"$apps/scarlett.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Scarlett
Comment=Scarlett AI assistant
Exec="$launcher"
Path=$ROOT
$icon
Terminal=false
Categories=Utility;Development;
Actions=Stop;

[Desktop Action Stop]
Name=Stop Scarlett
Exec=sh -c 'pkill -f "[b]ackend/server.py"; pkill -f "[${ROOT:0:1}]${ROOT:1}/node_modules"'
DESKTOP
  chmod +x "$apps/scarlett.desktop"
  have update-desktop-database && update-desktop-database "$apps" >/dev/null 2>&1 || true
  ok "Created $launcher and $apps/scarlett.desktop"
}

verify() {
  step "Verification"
  local mods="fastapi socketio uvicorn dotenv aiohttp requests numpy cv2 mediapipe PIL mss psutil pyaudio build123d chess ddgs browser_use paho.mqtt vlc zeroconf playwright googleapiclient google_auth_oauthlib google.genai mutagen"
  [ -n "${DISPLAY:-}" ] && mods="$mods pyautogui"

  local missing
  missing="$("$VENV/bin/python" - $mods <<'PY' 2>/dev/null
import importlib, sys, warnings
warnings.filterwarnings("ignore")
bad = []
for name in sys.argv[1:]:
    try:
        importlib.import_module(name)
    except Exception as exc:
        bad.append(f"{name} ({type(exc).__name__}: {exc})")
print("\n".join(bad))
PY
  )" || true

  if [ -n "$missing" ]; then
    warn "These modules failed to import:"
    while IFS= read -r line; do printf '      %s\n' "$line"; done <<<"$missing"
  else
    ok "All Python modules import correctly"
  fi

  have proxychains4 || warn "proxychains4 not found in PATH, the backend should be started through it"
  have ffmpeg || warn "ffmpeg not found in PATH"
}

main() {
  detect_pm
  install_base_tools
  setup_proxy
  resolve_root
  install_system
  setup_ydotool
  ensure_node
  setup_venv
  install_python_deps
  install_playwright
  setup_env_file
  install_frontend
  create_desktop_entry
  verify

  printf '\n%sDone.%s Scarlett is installed in %s\n\n' "$C_BLD$C_GRN" "$C_OFF" "$ROOT"
  cat <<SUMMARY
Run it:
  cd $ROOT
  source $VENV_NAME/bin/activate            (fish: source $VENV_NAME/bin/activate.fish)
  proxychains4 python backend/server.py
  npm run dev                                (second terminal)
SUMMARY
  [ "$MAKE_DESKTOP" -eq 1 ] && printf '\nOr start it from your app menu, or run %s/launch.sh\n' "$ROOT"
  return 0
}

main
