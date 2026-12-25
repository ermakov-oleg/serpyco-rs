# perf_compare

Compares two serpyco-rs builds by CPU instruction counts: every benchmark runs under CodSpeed
simulation (callgrind) on an x86_64 Linux host, driven from your laptop over ssh. Instruction counts
are deterministic, so sub-10% deltas are meaningful, unlike local wall-clock numbers.

## Host

Any x86_64 Ubuntu/Debian box reachable by ssh with passwordless sudo. `prepare_host.sh` installs build
deps, git, tmux, rustup (+ `llvm-tools`), uv, Python and the CodSpeed runner (pinned to the version CI
uses). `remote.sh` runs it automatically when it changed; it is idempotent. Note that
`codspeed setup -m simulation` replaces the system valgrind with CodSpeed's fork.

The system `python3` on the host must be >= 3.11 (`compare.py` imports `tomllib`); `prepare_host.sh` fails
with a clear message otherwise (Ubuntu 22.04 ships 3.10, use 24.04 or newer).

Select the host with `PERF_HOST=user@host` (or `--host`).

## Usage

```bash
export PERF_HOST=user@host
just perf-compare                              # origin/master vs your working tree (PGO builds)
just perf-compare --base pypi:<last tag>       # pre-release check against the published wheel
just perf-compare --head ci:<gh-run-id>        # CI wheel (artifact wheels_ubuntu-latest_{3.14,gil,ft})
just perf-compare --fast -k 'codec and dump'   # plain --release build, pytest -k selection
just perf-compare --base git:X --base-build fast --head git:X   # PGO vs non-PGO of the same commit
just perf-compare --no-cache                   # ignore cached builds and measurements
```

`--base/--head` accept `git:<rev>` (resolved locally, pushed to the host as `refs/perf/*`),
`pypi:<version>`, `ci:<run-id>` and `wheel:<host-dir>`. `--bench-ref` picks the commit whose `bench/`
is used for both sides (defaults to the head commit). `--dry-run` prints the host command only.
`--help` prints usage locally. Other options (`--reps`, `--jobs`, `--python`, `--all`) are passed to `compare.py`
(`--workdir`, `--repo`, `--run-id` are only for running it directly on the host). One run at a
time per host; the run lives in tmux session `perfcmp`, so Ctrl-C of the launcher does not stop it.

## Reading the report

A table of benchmarks whose Ir changed beyond noise: Ct and Ir for base and head with relative deltas,
sorted by |dCt|; the count of hidden within-noise rows is printed below it. Noise is max(1000 Ir, 0.1%):
that is the tolerance for both the base-vs-head delta and the Ir spread between repetitions. The 1000-Ir
floor is a blind spot of about 12% on ~8K-Ir benchmarks, and a Ct-only change with flat Ir is hidden too.
"Unstable" lists benches whose Ir spread between repetitions exceeds the tolerance (excluded from the
table), "Added"/"Removed" are benches present on one side only. The header names both results directories.
`--fast` (or `--base-build/--head-build fast` per side) builds without PGO, which is not what CI ships;
treat small deltas with care. Each bench runs in its own process with 2 repetitions, so benches cannot
influence each other and instability is visible.

The HEAD bench suite runs against both builds, so an older base may lack what a bench uses. The base side
tolerates that: modules that fail to import and benches that fail at run time are left out of base's results,
show up under "Added (head only)", and a `note:` line in the header says why. To keep the rest of a module
comparable against an older release, import the newer feature locally inside the bench that uses it;
a top-level import of a missing name makes the whole module unavailable on base. A failure on the head side
always aborts the run.

Cached wheels and results are keyed by commit, mode, Python, rustc, host fingerprint and bench content.

## Fixed node matrix

`--matrix FILE` (instead of `-k`/`--all`) measures exactly the listed pytest node ids: one per line, `#` starts a
comment (at line start or after whitespace), a trailing ` nogeo` keeps the row in the report but out of the geomean. The report lists every row with
all repetition Ir values (unstable rows are marked inline), then `geomean dIr` (stable geomean rows only, with
the row count) and the `worst` geomean row. A node listed twice is an error. Through `just perf-compare` the
local file is uploaded to the host with the run. Nodes absent from
collection or any repetition are `MISSING`, rows whose repetitions disagree are `UNSTABLE`; either makes the
exit code 3 (the report is still written). Without `--matrix`, benches marked `final_holdout` or `competitor` are deselected.

## Results on the host

Under `~/perfcmp/`: `runs/<run-id>/report.txt`, `logs/<run-id>/` (all step logs), and
`results/<key>/` with the callgrind profiles; `callgrind_annotate` on them needs CodSpeed's valgrind
(installed by `prepare_host.sh`). `--no-cache` measures in a per-run directory that is deleted when the
run ends, so no profiles are kept. To clean up caches: `rm -rf ~/perfcmp/results ~/perfcmp/wheels` (safe).
