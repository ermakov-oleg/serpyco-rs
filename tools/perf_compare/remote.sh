#!/usr/bin/env bash
# SC2029: remote commands are expanded client-side on purpose. SC2016: single quotes are literal remote/script text.
# SC2329: on_int is invoked by trap.
# shellcheck disable=SC2029,SC2016,SC2329
# Run tools/perf_compare/compare.py on an x86 Linux host over ssh and print its report.
# Usage: remote.sh [--host USER@HOST] [--base SRC] [--head SRC] [--bench-ref REF] [--python VER]
#        [--matrix FILE] [--base-build pgo|fast] [--head-build pgo|fast] [compare.py options...]
# SRC: git:<rev> (resolved locally, pushed to the host) | pypi:<version> | ci:<gh-run-id> | wheel:<host-dir>
# --matrix FILE: local node list, uploaded to the host and passed on (exit 3 = rows missing or unstable).
# --base-build/--head-build: build mode of a git side (default pgo).
# Other options (--reps N, --jobs N, --no-cache, --fast, --all, -k EXPR) go to compare.py; see its --help.
# --dry-run: resolve specs and print the compare.py command; no host access. -h, --help: this text.
# Defaults: host $PERF_HOST, base git:origin/master, head = snapshot of the working tree.
set -euo pipefail

HOST="${PERF_HOST:-}" BASE=git:origin/master HEAD_SPEC='' BENCH_REF='' PYVER=3.14 DRY=0 MATRIX=''
extra=()
while [ $# -gt 0 ]; do
    case "$1" in
        --host) HOST="${2:?}"; shift 2 ;;
        --base) BASE="${2:?}"; shift 2 ;;
        --head) HEAD_SPEC="${2:?}"; shift 2 ;;
        --bench-ref) BENCH_REF="${2:?}"; shift 2 ;;
        --python) PYVER="${2:?}"; shift 2 ;;
        --matrix) MATRIX="${2:?}"; shift 2 ;;
        --matrix=*) MATRIX="${1#--matrix=}"; shift ;;
        --dry-run) DRY=1; shift ;;
        -h | --help) sed -n '/^# Usage/,/^# Defaults/s/^# \{0,1\}//p' "$0"; exit 0 ;;
        --workdir | --repo | --run-id)
            echo "error: $1 is only for running compare.py directly on the host; remote.sh fixes the layout" >&2; exit 2 ;;
        *) extra+=("$1"); shift ;;
    esac
done
[ -z "$MATRIX" ] || [ -f "$MATRIX" ] || { echo "error: --matrix file '$MATRIX' not found" >&2; exit 2; }
[ -n "$HOST" ] || { echo "error: set PERF_HOST or pass --host USER@HOST" >&2; exit 2; }
[[ "$PYVER" =~ ^[0-9]+\.[0-9]+t?$ ]] || { echo "error: bad --python '$PYVER'" >&2; exit 2; }
case "$HEAD_SPEC" in
    pypi:* | wheel:*)
        [ -n "$BENCH_REF" ] || { echo "error: --head $HEAD_SPEC needs --bench-ref (the commit whose bench/ to run)" >&2; exit 2; } ;;
esac

SESSION=perfcmp
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10)
export GIT_SSH_COMMAND="ssh ${SSH_OPTS[*]}"
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# ssh with retries on connection failure (255) only; remote command failures are returned as-is.
host_ssh() {
    [ "$DRY" != 1 ] || return 1
    local rc=0
    for _ in 1 2 3; do
        ssh "${SSH_OPTS[@]}" "$HOST" "$@" && return 0 || rc=$?
        [ "$rc" -eq 255 ] || return "$rc"
        sleep 3
    done
    return "$rc"
}

# Single attempt, for commands reading stdin (a retry would resend a half-consumed stream).
host_ssh_once() {
    [ "$DRY" != 1 ] || return 1
    ssh "${SSH_OPTS[@]}" "$HOST" "$@"
}

# Commit of the working tree (tracked + untracked, non-ignored files of the listed paths) on top of HEAD.
snapshot() {
    local paths=() p tree
    for p in src python bench build.rs Cargo.toml Cargo.lock pyproject.toml uv.lock; do
        [ -e "$p" ] && paths+=("$p")
    done
    export GIT_INDEX_FILE="$TMP/snapshot-index"
    git read-tree HEAD
    git add -A -- "${paths[@]}"
    tree="$(git write-tree)"
    if [ "$tree" = "$(git rev-parse 'HEAD^{tree}')" ]; then
        git rev-parse HEAD
    else
        # Fixed identity and dates: an unchanged tree must give the same sha, so the host reuses its cache.
        local d
        d="$(git log -1 --format=%cI HEAD)"
        GIT_AUTHOR_NAME=perf-compare GIT_AUTHOR_EMAIL=perf-compare@localhost GIT_AUTHOR_DATE="$d" \
            GIT_COMMITTER_NAME=perf-compare GIT_COMMITTER_EMAIL=perf-compare@localhost GIT_COMMITTER_DATE="$d" \
            git -c commit.gpgsign=false commit-tree "$tree" -p HEAD -m "perf-compare working-tree snapshot"
    fi
}

push_sha() { # sha name
    if [ "$DRY" = 1 ]; then echo "(dry-run) push $1 -> refs/perf/$2" >&2; return 0; fi
    git push -fq "ssh://$HOST/~/serpyco-rs" "$1:refs/perf/$2" >&2
}

# Sets RESOLVED (SRC for compare.py) and LAST_SHA (commit it stands for, empty if none). Not run in a subshell.
resolve() { # name spec
    local name="$1" spec="$2" rev sha
    LAST_SHA='' RESOLVED=''
    case "$spec" in
        git:*)
            rev="${spec#git:}"
            sha="$(git rev-parse --verify "$rev^{commit}")" || { echo "error: cannot resolve $spec locally" >&2; exit 2; }
            echo "$name: $spec -> ${sha:0:10}" >&2
            push_sha "$sha" "$name"; LAST_SHA="$sha"; RESOLVED="git:$sha" ;;
        ci:*)
            local id="${spec#ci:}" dest="$TMP/ci-$name"
            [[ "$id" =~ ^[0-9]+$ ]] || { echo "error: bad CI run id '$id'" >&2; exit 2; }
            mkdir -p "$dest"
            local suffix=gil; [ "$PYVER" = 3.14 ] && suffix=3.14; [[ "$PYVER" == *t ]] && suffix=ft
            gh run download "$id" -n "wheels_ubuntu-latest_$suffix" -D "$dest" >&2
            sha="$(gh run view "$id" --json headSha -q .headSha)"
            git cat-file -e "$sha^{commit}" 2>/dev/null || git fetch -q origin "$sha" >&2
            echo "$name: $spec -> wheel from CI run, commit ${sha:0:10}" >&2
            push_sha "$sha" "$name"; LAST_SHA="$sha"
            [ "$DRY" = 1 ] || host_ssh_once "rm -rf ~/perfcmp/ci/$id && mkdir -p ~/perfcmp/ci/$id && tar --warning=no-unknown-keyword -C ~/perfcmp/ci/$id -xf -" \
                < <(COPYFILE_DISABLE=1 tar -C "$dest" -cf - .)
            RESOLVED="wheel:$(host_ssh 'echo $HOME' || echo '$HOME')/perfcmp/ci/$id" ;;
        pypi:* | wheel:*) echo "$name: $spec" >&2; RESOLVED="$spec" ;;
        *) echo "error: bad spec '$spec'" >&2; exit 2 ;;
    esac
}

if [ "$DRY" != 1 ]; then
    host_ssh true || { echo "error: cannot reach $HOST over ssh" >&2; exit 1; }
fi
if host_ssh "tmux has-session -t $SESSION" 2>/dev/null; then
    echo "error: a run is already active on $HOST." >&2
    echo "  attach: ssh -t $HOST tmux attach -t $SESSION" >&2
    echo "  kill:   ssh $HOST tmux kill-session -t $SESSION" >&2
    exit 1
fi

if [ "$DRY" != 1 ]; then
    echo "shipping tool to $HOST" >&2
    host_ssh_once "mkdir -p ~/perfcmp && rm -rf ~/perfcmp/tool.new && mkdir ~/perfcmp/tool.new && tar --warning=no-unknown-keyword -C ~/perfcmp/tool.new -xf -" \
        < <(COPYFILE_DISABLE=1 tar -C tools/perf_compare --exclude __pycache__ --exclude tests -cf - .)
    host_ssh "rm -rf ~/perfcmp/tool && mv ~/perfcmp/tool.new ~/perfcmp/tool"

    uv_python="$PYVER"; [[ "$PYVER" == *t ]] || uv_python="$PYVER+gil"
    want="$(shasum -a 256 tools/perf_compare/prepare_host.sh | cut -d' ' -f1)"
    have="$(host_ssh 'cat ~/.cache/perf_compare/prepared 2>/dev/null' || true)"
    if [ "$want" != "$have" ] || ! host_ssh "export PATH=\$HOME/.local/bin:\$PATH; uv python find $uv_python" >/dev/null 2>&1; then
        echo "preparing host (log: ~/perfcmp/logs/prepare.log on host)" >&2
        host_ssh 'mkdir -p ~/perfcmp/logs'
        if ! host_ssh "bash ~/perfcmp/tool/prepare_host.sh --python $PYVER >~/perfcmp/logs/prepare.log 2>&1"; then
            echo "error: host preparation failed; log tail:" >&2
            host_ssh 'tail -n 30 ~/perfcmp/logs/prepare.log' >&2 || true
            exit 1
        fi
    fi

    host_ssh 'git -C ~/serpyco-rs rev-parse --git-dir >/dev/null 2>&1 || git init -q ~/serpyco-rs'
fi

resolve base "$BASE"; base_spec="$RESOLVED"
if [ -z "$HEAD_SPEC" ]; then
    snap="$(snapshot)"
    echo "head: working tree -> ${snap:0:10} (on HEAD $(git rev-parse --short HEAD))" >&2
    push_sha "$snap" head
    head_spec="git:$snap"; head_sha="$snap"
else
    resolve head "$HEAD_SPEC"; head_spec="$RESOLVED"; head_sha="$LAST_SHA"
fi
if [ -z "$BENCH_REF" ] && [ -n "$head_sha" ]; then
    BENCH_REF="$head_sha"
elif [ -n "$BENCH_REF" ]; then
    BENCH_REF="$(git rev-parse --verify "$BENCH_REF^{commit}")"
    push_sha "$BENCH_REF" bench
fi

RUN_ID="$(date +%Y%m%d-%H%M%S)-${head_sha:0:7}"
args=(--base "$base_spec" --head "$head_spec" --run-id "$RUN_ID" --python "$PYVER")
[ -z "$BENCH_REF" ] || args+=(--bench-ref "$BENCH_REF")
# compare.py runs with cwd ~ on the host, so the local file is shipped into the run dir (basename kept for the header).
if [ -n "$MATRIX" ]; then
    matrix_name="${MATRIX##*/}"
    args+=(--matrix "~/perfcmp/runs/$RUN_ID/$matrix_name")
fi
args+=("${extra[@]}")

if [ "$DRY" = 1 ]; then
    printf 'python3 ~/perfcmp/tool/compare.py'; printf ' %q' "${args[@]}"; echo
    exit 0
fi

if [ -n "$MATRIX" ]; then
    host_ssh_once "mkdir -p ~/perfcmp/runs/$RUN_ID && cat >~/perfcmp/runs/$RUN_ID/$(printf %q "$matrix_name")" <"$MATRIX"
fi

# The command goes through a script file so tmux/ssh quoting layers cannot mangle it.
{
    echo 'export PATH="$HOME/.cargo/bin:$HOME/.local/bin:$PATH"'
    echo "mkdir -p ~/perfcmp/runs/$RUN_ID ~/perfcmp/logs/$RUN_ID"
    printf 'python3 ~/perfcmp/tool/compare.py'; printf ' %q' "${args[@]}"
    echo " 2>&1 | tee ~/perfcmp/logs/$RUN_ID/launcher.out"
    echo "rc=\${PIPESTATUS[0]}; [ -f ~/perfcmp/runs/$RUN_ID/exit_code ] || echo \"\$rc\" >~/perfcmp/runs/$RUN_ID/exit_code"
} | host_ssh_once "mkdir -p ~/perfcmp/runs/$RUN_ID && cat >~/perfcmp/runs/$RUN_ID/cmd.sh"
host_ssh "tmux new-session -d -s $SESSION 'bash ~/perfcmp/runs/$RUN_ID/cmd.sh'"
echo "started run $RUN_ID (watch: ssh -t $HOST tmux attach -t $SESSION)" >&2

on_int() {
    echo >&2
    echo "interrupted; the run continues on $HOST. Fetch the report later with:" >&2
    echo "  ssh $HOST cat ~/perfcmp/runs/$RUN_ID/report.txt" >&2
    exit 130
}
trap on_int INT TERM

start=$SECONDS
while :; do
    sleep 15
    state="$(host_ssh "if [ -f ~/perfcmp/runs/$RUN_ID/exit_code ]; then echo DONE \$(cat ~/perfcmp/runs/$RUN_ID/exit_code); elif tmux has-session -t $SESSION 2>/dev/null; then echo RUNNING; else echo GONE; fi")" || state=UNREACHABLE
    case "$state" in
        DONE*) code="${state#DONE }"; break ;;
        GONE)
            echo "error: tmux session ended without exit_code; latest log tail:" >&2
            host_ssh "f=\$(ls -t ~/perfcmp/logs/$RUN_ID/*.log ~/perfcmp/logs/$RUN_ID/launcher.out 2>/dev/null | head -n1); tail -n 30 \"\$f\"" >&2 || true
            exit 1 ;;
        *) echo "[$((SECONDS - start))s] $state" >&2 ;;
    esac
done

report="\$HOME/perfcmp/runs/$RUN_ID/report.txt"
case "$code" in
    0) host_ssh "cat $report" ;;
    3)
        echo "matrix rows missing or unstable (exit 3); report:" >&2
        host_ssh "cat $report" ;;
    *)
        [[ "$code" =~ ^[0-9]+$ ]] || code=1
        echo "run failed (exit $code); log tail:" >&2
        host_ssh "tail -n 30 ~/perfcmp/logs/$RUN_ID/launcher.out" >&2 || true
        host_ssh "cat $report 2>/dev/null" || true ;;
esac
exit "$code"
