#!/usr/bin/env bash
# Idempotent, non-interactive setup of an x86_64 Ubuntu/Debian host for compare.py.
# Usage: prepare_host.sh [--python VER]...   (default: 3.13)
set -euo pipefail

# Runner version and installer hash as pinned by CodSpeedHQ/action v5.8.1 (.codspeed-runner-version,
# .codspeed-runner-installer-hashes.json); bump together with the action in .github/workflows/CI.yml.
CODSPEED_RUNNER_VERSION=5.8.1
CODSPEED_INSTALLER_SHA256=4dab0fad4ebb64d6c04effe0b15ac3dae3128ef5e80726016d14183daebbf75e

pythons=()
while [ $# -gt 0 ]; do
    case "$1" in
        --python) pythons+=("${2:?--python needs a version}"); shift 2 ;;
        *) echo "usage: $0 [--python VER]..." >&2; exit 2 ;;
    esac
done
[ ${#pythons[@]} -gt 0 ] || pythons=(3.13)

export PATH="$HOME/.cargo/bin:$HOME/.local/bin:$PATH"

if ! sudo -n true 2>/dev/null; then
    echo "error: passwordless sudo is required (sudo -n true failed)" >&2
    exit 1
fi

# compare.py runs under the system python3 and imports tomllib.
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null || {
    echo "error: system python3 >= 3.11 is required on the host (compare.py imports tomllib)" >&2
    exit 1
}

echo "== apt packages"
export DEBIAN_FRONTEND=noninteractive
sudo -n apt-get update -qq
sudo -n apt-get install -y -qq build-essential pkg-config curl ca-certificates git tmux

echo "== rust (stable + llvm-tools)"
if ! command -v rustup >/dev/null; then
    curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable
fi
rustup toolchain install stable --profile minimal -c llvm-tools
rustup default stable

echo "== uv + python"
command -v uv >/dev/null || curl -fsSL https://astral.sh/uv/install.sh | sh
for v in "${pythons[@]}"; do
    uv python install "$v"
done

echo "== codspeed runner $CODSPEED_RUNNER_VERSION"
if [ "$(codspeed --version 2>/dev/null || true)" != "codspeed-runner $CODSPEED_RUNNER_VERSION" ]; then
    installer="$(mktemp)"
    curl -fsSL --retry 3 -o "$installer" "https://codspeed.io/v$CODSPEED_RUNNER_VERSION/install.sh"
    echo "$CODSPEED_INSTALLER_SHA256  $installer" | sha256sum -c --quiet -
    bash "$installer" --quiet
    rm -f "$installer"
fi
# Installs CodSpeed's valgrind fork, replacing the system valgrind.
codspeed setup -m simulation

mkdir -p ~/.cache/perf_compare
sha256sum "$0" | cut -d' ' -f1 >~/.cache/perf_compare/prepared
echo "== host prepared"
