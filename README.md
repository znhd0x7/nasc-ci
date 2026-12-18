# NASC-CI: Noise-Adaptive Sequential Confirmation for JMH benchmarks in GitHub Actions

**Prototype.** A GitHub Action that stops noisy JMH benchmarks from raising false performance-regression
alerts. A base detector (bootstrap, threshold or t-test) flags a possible slowdown; before the check
fails, NASC re-measures the new commit and its reference in short paired batches and stops as soon as
the evidence is clear: **confirmed** (the check fails) or **dismissed as noise** (the check passes).
The statistics are those of the thesis *Reducing False Performance Regression Alerts in Continuous
Integration with Noise-Adaptive Sequential Confirmation* (BINUS University).

## Quick start

```yaml
# .github/workflows/performance.yml
on:
  push:
    branches: [main]
  pull_request:
jobs:
  nasc:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0              # NASC-CI builds the parent / base commit in its own git worktree
      - uses: actions/setup-java@v6
        with: { distribution: temurin, java-version: "21" }
      - uses: znhd0x7/nasc-ci@v1
        with:
          mode: ${{ github.event_name == 'pull_request' && 'compare' || 'history' }}
          build-command: ./gradlew --no-daemon jmhJar
          jmh-command: java -jar build/libs/*-jmh.jar
          benchmarks: "com\\.example\\.bench\\..*"
          save-history: ${{ github.event_name == 'push' }}
```

A complete example is in [`examples/nasc.yml`](examples/nasc.yml). Every run writes a job summary:
one row per benchmark (what the base detector saw, the NASC verdict, batches used, final LLR, how the
test ended) and, per confirmation, the log-likelihood ratio after every batch against the boundaries.

## How it works

1. **Measure.** The commit under test is measured with JMH: `forks` runs (default 3) of `iterations`
   iterations (default 20), grouped into blocks of 5 iterations.
2. **Detect.** The base detector compares it with the reference:
   - `history` mode (default, the thesis method): the last W = 5 stored versions of this branch;
   - `compare` mode (pull requests): the base commit, measured in the same job (window of 1).
3. **Confirm.** For every flagged benchmark NASC runs batches; one batch = one fresh run of the candidate
   and one of the reference, n_b blocks each, in alternating order (ABBA), scaled by the reference runs of
   this confirmation (fresh scale). With the paper's equation numbers:
   - s_b = sqrt(c_t² + c_w²/n_b), the noise of one run of n_b blocks (3);
   - y_k = (candidate mean − reference mean) / (level · s_b), capped at c = 3 (4);
   - Λ_k = θ/4 · (2 Σ y_j − k θ) with θ = δ_min / s_b (5);
   - stop at A = ln((1−β)/α) = +2.94 (confirmed) or B = ln(β/(1−α)) = −2.94 (dismissed) for α = β = 0.05;
     after K_max = 5 batches a one-sided level-α test on all batches decides;
   - n_b, the blocks per run, from the benchmark's noise c_w, c_t (6), at most n_max = 4; the cost of one
     confirmation is at most N_max = 2 K_max n_b blocks (7).
4. **Report.** Job summary, outputs, and a JSON report; the check fails if a slowdown is confirmed
   (`fail-on-confirmed`).

The noise profile (c_w, c_t) is estimated from the first 5 stored versions in `history` mode, or read from
`noise-profile` (CSV with `bench_id, c_w_pct, c_t_pct`). Benchmarks too noisy to confirm δ_min within
K_max batches are still confirmed with n_b = n_max and marked infeasible.

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `mode` | `history` | `history` (stored versions, the thesis method) or `compare` (base vs head in one job) |
| `jmh-command` | (required) | starts JMH in a built tree, e.g. `java -jar build/libs/*-jmh.jar`; NASC-CI appends the regex and run options |
| `jmh-args` | `-wi 10 -w 1s -r 1s -foe true` | extra JMH options for every run |
| `build-command` | empty | builds a tree (run inside it); empty = trees are already built |
| `benchmarks` | `.*` | JMH benchmark selector (regex) |
| `forks`, `iterations` | `3`, `20` | recorded runs per version and iterations per run |
| `source-dir` | `.` | tree of the commit under test |
| `head-sha`, `head-label` | `github.sha`, short SHA | commit under test |
| `base-sha`, `base-dir`, `base-label` | PR base, empty, short SHA | `compare` mode: base commit (own git worktree) or an existing tree |
| `detector` | `bootstrap` | `bootstrap` (99 %), `threshold` (p = 2 %) or `ttest` (τ = 2) |
| `alpha`, `beta` | `0.05`, `0.05` | SPRT error rates |
| `delta-min` | `0.02` | smallest relative slowdown worth an alert |
| `k-max`, `n-max`, `cap` | `5`, `4`, `3` | truncation, longest run in blocks, cap on y |
| `window` | `5` | `history` mode: W stored versions (compare mode uses 1) |
| `noise-profile` | empty | CSV with c_w, c_t per benchmark |
| `history-store` | `cache` | `cache` (Actions cache) or `file` (you persist `history-file`) |
| `history-file`, `history-key` | `nasc_history.json`, `nasc-history` | where the history lives |
| `save-history` | `true` | store this commit (use `false` on pull requests) |
| `fail-on-confirmed` | `true` | fail the check on a confirmed slowdown |
| `python-version`, `seed` | `3.12`, `1` | Python for NASC-CI; seed of the bootstrap detector |

## Outputs

`verdict` (`regression`, `pass` or `warm-up`), `flagged`, `confirmed`, `dismissed`, `report` (path of the
JSON report with every decision and batch).

## Modes and limitations

- **Prototype.** It runs end to end on GitHub-hosted runners, but it has been used on one project (the case
  study below); expect rough edges.
- **`compare` mode differs from the thesis method for threshold and t-test.** There the detectors see a
  window of **1** version (the base) instead of W = 5, so they are not the detectors evaluated in the
  thesis. The **bootstrap** detector compares with the parent in both modes and behaves exactly as in the
  thesis; use it in `compare` mode. Without `noise-profile`, compare mode uses c_w = c_t = 1 %.
- **History can be lost.** `history-store: cache` keeps the history in the GitHub Actions cache, which evicts
  entries not accessed for 7 days and keeps at most 10 GB per repository; after an eviction the history
  restarts with a warm-up of W versions. `history-store: file` avoids this if you persist the file yourself
  (commit it, or upload/download it as an artifact). A built-in artifact store is not implemented.
- **Cost.** Every confirmation adds at most 2 K_max n_b blocks per flagged benchmark; parent / base commits
  are built once per job in their own worktree.
- **Cloud runners.** CPU models differ between jobs; NASC compares candidate and reference on the same machine
  in every batch, but the base detector's history can mix machines (the summary shows the runner's CPU).

## Development

```
python -m pip install numpy pytest
python -m pytest -q tests        # SPRT unit tests + end-to-end runs with a fake JMH (needs bash)
```

## Origin of the code

`nasc_ci/` was copied from the thesis repository znhd0x7/nasc-thesis (private) at commit
`a79448a` (folder `app/nasc_ci/`, NASC-CI 0.3). The decision logic is unchanged. Changes:

- **Comments and docstrings only** in `__init__.py`, `check.py`, `confirm.py` and `noise.py`: equation numbers
  now follow the paper (s_b (3), y (4), LLR (5), n_b (6), N_max (7)).
  `scripts/check_core_identical.py <nasc-thesis>` shows that the code of every copied file is identical.
- **New:** `nasc_ci/summary.py` (job summary with per-batch LLR) and `nasc_ci/action.py` (the action driver:
  modes, worktrees, JMH calls, outputs), `action.yml`, `tests/`, `examples/`, `scripts/`.
- The thesis's equivalence tests (NASC-CI decides exactly as the simulator `src/nasc_sim.py`) pass against
  this copy: `scripts/run_thesis_tests.ps1 -Thesis <nasc-thesis>` (29 passed; the 3 case-study tests check the
  case study's own copy and are left out).

## Case study

[znhd0x7/nasc-ci-case-study](https://github.com/znhd0x7/nasc-ci-case-study/tree/nasc-case-study) runs the same
core on 15 commits of jenetics with injected slowdowns (full study: GitHub Actions run 45878011543).

## Demo

The workflow [nasc-demo](https://github.com/znhd0x7/nasc-ci-case-study/actions/workflows/nasc-demo.yml) in the case-study repository runs this action (v1) on jenetics with an injected heapSort slowdown. On AMD EPYC 7763 and Intel Xeon Platinum 8573C runners, all 3 slowed-down benchmarks were confirmed in 2 batches, and none of the 5 unchanged benchmarks raised an alert.

## Citation

If you use NASC-CI, please cite:

> Z. S. Nahdi and G. A. Karnadi, "Reducing False Performance Regression Alerts in Continuous Integration with
> Noise-Adaptive Sequential Confirmation," BINUS University, 2026.

The sequential test is Wald's SPRT: A. Wald, *Sequential Analysis*, Wiley, 1947 (and Ann. Math. Statist., 1945).

## Licence

MIT, see [LICENSE](LICENSE).
