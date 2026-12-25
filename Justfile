set shell := ["bash", "-euo", "pipefail", "-c"]

uv := env_var_or_default("UV", "uv")
venv := env_var_or_default("UV_PROJECT_ENVIRONMENT", ".venv")

# Show available recipes
default:
    @just --list

# === Environment primitives ===

# Sync one dependency group without installing the project itself.
_sync group:
    {{uv}} sync --group {{group}} --no-install-project --inexact

# CI syncs must match uv.lock exactly.
_sync-ci group:
    {{uv}} sync --locked --group {{group}} --no-install-project

# Install a pre-built wheel into the project virtualenv created by uv sync.
_install-wheel wheel_dir="wheels":
    {{uv}} pip install --python {{venv}} --no-index --no-deps --find-links {{wheel_dir}} --only-binary serpyco-rs --reinstall serpyco-rs

# === Setup ===

# Local: install dev deps + rebuild extension via maturin
build: (_sync "dev")
    {{uv}} run --no-sync maturin develop --release

# Local: rebuild extension with PGO (needs `rustup component add llvm-tools`)
build-pgo: (_sync "dev")
    {{uv}} run --no-sync maturin develop --release --pgo

# Note: `uv sync --no-install-project` installs runtime dependencies but skips
# the project itself; `uv pip install` is required because `uv sync` would
# rebuild the project from source via its build-backend, ignoring local wheels.
# CI: install dev deps + pre-built wheel from ./wheels
install-wheel: (_sync "dev") (_install-wheel "wheels")

# === Reusable checks ===
#
# `uv run --no-sync` is mandatory here: a plain `uv run` would re-install the
# project from source as editable, overwriting the wheel set up by `install-wheel`.

_run-tests args="tests/":
    {{uv}} run --no-sync pytest -vvs {{args}}
    {{uv}} run --no-sync pytest -q tools

_run-lint mode="fix":
    cd python/serpyco_rs && {{uv}} run --no-sync ruff format {{ if mode == "check" { "--check --diff" } else { "" } }} . ../../tests ../../bench ../../tools ../../fuzz
    cd python/serpyco_rs && {{uv}} run --no-sync ruff check {{ if mode == "fix" { "--fix" } else { "" } }} . ../../tools ../../fuzz

_run-type-check:
    PYTHONPATH=python {{uv}} run --no-sync pyright python/serpyco_rs tests/test_codec_typing.py
    PYTHONPATH=python {{uv}} run --no-sync pyright --verifytypes serpyco_rs
    PYTHONPATH=python {{uv}} run --no-sync mypy python/serpyco_rs tests/test_codec_typing.py --strict --implicit-reexport --enable-incomplete-feature=TypeForm --pretty

_run-bench target="bench":
    {{uv}} run --no-sync pytest {{target}} --verbose \
        -m "not scenario" \
        --benchmark-min-time=0.5 --benchmark-max-time=1 \
        --benchmark-disable-gc --benchmark-autosave \
        --benchmark-save-data --benchmark-compare

_rust-fmt mode="fix":
    cargo fmt --all {{ if mode == "check" { "-- --check" } else { "" } }}

_rust-clippy:
    cargo clippy --all-targets --all-features -- -D warnings

# === Local entry points (rebuild then check) ===

# Run pytest
test args="tests/": build (_run-tests args)

# Format + lint Python code
lint: (_sync "lint") (_run-lint "fix")

# pyright + mypy over the source tree; no native rebuild required.
type-check: (_sync "type_check") _run-type-check

# Run benchmarks (with competitors)
bench target="bench": build (_sync "bench-compare") (_run-bench target)

# Refresh this platform in the README benchmarks: a PyPI version (default: latest) against other libraries, ~10 min
bench-report version="":
    #!/usr/bin/env bash
    set -euo pipefail
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    # An environment of its own: the wheel must not replace the local build in .venv.
    export UV_PROJECT_ENVIRONMENT="$tmp/venv"
    # One Python for every platform. uv does not auto-download for a "+gil" request, so install first.
    {{uv}} python install --no-bin 3.15
    export UV_PYTHON=3.15+gil
    {{uv}} sync --locked --group bench-compare --no-install-project
    {{uv}} pip install --python "$tmp/venv" --no-deps --only-binary serpyco-rs "serpyco-rs{{ if version == "" { "" } else { "==" + version } }}"
    PYTEST_ADDOPTS="--benchmark-storage=file://$tmp/results" "{{just_executable()}}" _run-bench bench/compare
    {{uv}} run --no-sync python bench/compare/readme.py "$tmp/results"

# cargo fmt + clippy
rust-lint: (_rust-fmt "fix") _rust-clippy

# === CI entry points (use pre-built wheel, no auto-fix) ===

ci-test args="tests/": (_sync-ci "dev") (_install-wheel "wheels") (_run-tests args)

# A crash leaves no shrunk example, so the seed is printed first: rerun with HYPOTHESIS_SEED=<seed>.

# Weekly CI: the property tests with a wide random search
ci-property-thorough: (_sync-ci "property")
    {{uv}} run --no-sync maturin develop --release
    seed="${HYPOTHESIS_SEED:-$RANDOM}"; echo "hypothesis seed: $seed"; \
    HYPOTHESIS_PROFILE=thorough {{uv}} run --no-sync python -X faulthandler -m pytest tests/test_property.py tests/test_schemathesis.py -q --hypothesis-seed="$seed"

# Fuzz the codecs under AddressSanitizer (needs nightly Rust and `cargo install cargo-fuzz`), e.g.
#   just fuzz -- -max_total_time=60
#   just fuzz fuzz/artifacts/codec/crash-<hash>
fuzz *args: (_sync "fuzz")
    #!/usr/bin/env bash
    set -euo pipefail
    python="$PWD/{{venv}}/bin/python"
    # The target embeds Python; the lock keeps the dependency versions of the wheels.
    cp Cargo.lock fuzz/Cargo.lock
    export PYO3_PYTHON="$python"
    export PYTHONHOME="$("$python" -c 'import sys; print(sys.base_prefix)')"
    export PYTHONPATH="$PWD/fuzz:$PWD/python:$("$python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
    # pymalloc would hide overflows from the sanitizer; CPython never frees some of its memory.
    export PYTHONMALLOC=malloc ASAN_OPTIONS=detect_leaks=0
    cargo +nightly fuzz run codec {{args}}

ci-test-versions +versions:
    #!/usr/bin/env bash
    set -uo pipefail
    # No -e: keep going so one run reports every broken interpreter.
    failed=()
    for v in {{versions}}; do
        echo "::group::Python $v"
        # A bare "3.14" may resolve to a free-threaded build; pin the GIL one.
        py="$v"; [[ "$v" == *t ]] || py="$v+gil"
        # uv does not auto-download for a "+gil" request, so install first.
        {{uv}} python install --no-bin "$v" && UV_PYTHON="$py" "{{just_executable()}}" ci-test || failed+=("$v")
        echo "::endgroup::"
    done
    if [ ${#failed[@]} -gt 0 ]; then
        echo "::error::Tests failed on Python: ${failed[*]}"
        exit 1
    fi

ci-lint: (_sync-ci "lint") (_run-lint "check")

ci-type-check: (_sync-ci "type_check") _run-type-check

ci-rust-fmt: (_rust-fmt "check")
ci-rust-clippy: _rust-clippy

# === Special ===

# No `ci-coverage` variant — instrumented Rust coverage requires building from source
# with `cargo-llvm-cov` env vars set, so a pre-built wheel from artifacts won't work.
# CI invokes `just coverage` directly.
# Combined Python + Rust coverage
coverage:
    #!/usr/bin/env bash
    set -euo pipefail
    command -v lcov >/dev/null || { echo "lcov required: brew/apt install lcov" >&2; exit 1; }
    command -v genhtml >/dev/null || { echo "lcov required: brew/apt install lcov" >&2; exit 1; }
    {{uv}} sync --group property --no-install-project --inexact
    mkdir -p coverage
    eval "$({{uv}} run --no-sync cargo llvm-cov show-env --release --sh)"
    {{uv}} run --no-sync cargo llvm-cov clean --workspace
    {{uv}} run --no-sync maturin develop --release
    {{uv}} run --no-sync coverage erase
    {{uv}} run --no-sync coverage run -m pytest -vvs tests/
    {{uv}} run --no-sync coverage lcov -o coverage/python.lcov
    {{uv}} run --no-sync coverage report
    {{uv}} run --no-sync cargo llvm-cov report --release --lcov --output-path coverage/rust.lcov
    lcov --add-tracefile coverage/python.lcov \
        --add-tracefile coverage/rust.lcov \
        --output-file coverage/lcov.info \
        --ignore-errors inconsistent,corrupt
    genhtml coverage/lcov.info --output-directory coverage/html \
        --title 'serpyco-rs coverage' \
        --ignore-errors inconsistent,corrupt,category
    echo "Combined: coverage/lcov.info"
    echo "HTML: coverage/html/index.html"

# Reference-count leak detection (requires debug Python build)
_run-test-rc-leaks target="bench":
    {{uv}} run --no-sync pytest {{target}} --verbose -m "not scenario" --debug-refs --debug-refs-gc

test-rc-leaks target="bench": build (_sync "bench-compare") (_run-test-rc-leaks target)

ci-test-rc-leaks target="bench": (_sync-ci "bench-compare") (_install-wheel "wheels") (_run-test-rc-leaks target)

# Setup environment for pytest-codspeed (deps only; runner is invoked via the CodSpeed action)
_bench-codespeed-setup: (_sync "codspeed")

# Assumes deps are already synced by a preceding `_bench-codespeed-setup` /
# `ci-bench-codespeed-setup` step (CodSpeed action wraps just the runner).
# Run pytest under pytest-codspeed instrumentation
bench-codespeed-run:
    {{uv}} run --no-sync pytest bench --ignore=bench/compare/test_benchmarks.py -m "not final_holdout and not competitor" --codspeed

bench-codespeed: build _bench-codespeed-setup bench-codespeed-run
ci-bench-codespeed-setup: (_sync-ci "codspeed") (_install-wheel "wheels") _compile-bytecode

# uv doesn't write .pyc on install; without this the first measured call can pay for compiling a lazy import.
_compile-bytecode:
    {{uv}} run --no-sync python -m compileall -q -j0 {{venv}}/lib bench

# Instrumented build + training, fails if an encoder method gets no profile counts (needs `rustup component add llvm-tools`).
# Rebuilds the plain release extension afterwards.
pgo-audit: (_sync "dev")
    {{uv}} run --no-sync python tools/pgo_audit.py && rc=0 || rc=$?; {{uv}} run --no-sync maturin develop --release; exit $rc

ci-pgo-audit: (_sync-ci "dev")
    {{uv}} run --no-sync python tools/pgo_audit.py

# Remove build artifacts
clean:
    rm -rf target/ coverage/ .pytest_cache/ .ruff_cache/
    find . -name '*.so' -delete
    find . -name '__pycache__' -type d -exec rm -rf {} +

# Compare two serpyco-rs builds on a remote x86 host (set PERF_HOST=user@host); see tools/perf_compare/README.md
[positional-arguments]
perf-compare *args:
    tools/perf_compare/remote.sh "$@"
