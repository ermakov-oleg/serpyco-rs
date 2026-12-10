# perf_compare

Compares two serpyco-rs builds by CPU instruction counts: every benchmark runs under CodSpeed
simulation (callgrind) on an x86_64 Linux host, driven from your laptop over ssh. Instruction counts
are deterministic, so sub-10% deltas are meaningful, unlike local wall-clock numbers.

## Host

Any x86_64 Ubuntu/Debian box reachable by ssh with passwordless sudo. `prepare_host.sh` installs build
deps, git, tmux, rustup (+ `llvm-tools`), uv, Python and the CodSpeed runner (pinned to the version CI
uses). `remote.sh` runs it automatically when it changed; it is idempotent. Note that
`codspeed setup -m simulation` replaces the system valgrind with CodSpeed's fork.

Select the host with `PERF_HOST=user@host` (or `--host`).

## Usage

```bash
export PERF_HOST=user@host
just perf-compare                              # origin/master vs your working tree (PGO builds)
just perf-compare --base pypi:<last tag>       # pre-release check against the published wheel
just perf-compare --head ci:<gh-run-id>        # CI wheel (artifact wheels_ubuntu-latest_3.13)
just perf-compare --fast -k 'codec and dump'   # plain --release build, pytest -k selection
just perf-compare --no-cache                   # ignore cached builds and measurements
```

`--base/--head` accept `git:<rev>` (resolved locally, pushed to the host as `refs/perf/*`),
`pypi:<version>`, `ci:<run-id>` and `wheel:<host-dir>`. `--bench-ref` picks the commit whose `bench/`
is used for both sides (defaults to the head commit). `--dry-run` prints the host command only.
Other options (`--reps`, `--jobs`, `--python`, `--all`) are passed to `compare.py`. One run at a
time per host; the run lives in tmux session `perfcmp`, so Ctrl-C of the launcher does not stop it.

## Reading the report

One row per benchmark: Ct and Ir for base and head with relative deltas. "Unstable" lists benches
whose Ir differs between repetitions (excluded from the table), "Added"/"Removed" are benches present
on one side only. `--fast` builds without PGO, which is not what CI ships; treat small deltas with care.
Each bench runs in its own process with 2 repetitions, so benches cannot influence each other and
instability is visible.

## Results on the host

Under `~/perfcmp/`: `runs/<run-id>/report.txt`, `logs/<run-id>/` (all step logs), and
`results/<key>/` with the callgrind profiles, which can be opened with `callgrind_annotate`.
