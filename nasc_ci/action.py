"""Driver of the nasc-ci GitHub Action (new in nasc-ci; the statistics are the unchanged thesis core).

  python -m nasc_ci.action run   ...   measure, detect, confirm, write the job summary and outputs
  python -m nasc_ci.action rerun ...   one confirmation run (called by NASC through CommandRunner)

Modes
  history  (default, the thesis method) the new commit is checked against the last W stored versions
           of a history JSON that the workflow keeps between runs (Actions cache or a file).
  compare  (pull requests, demos) the base and head commits are both measured in this job and the
           head is checked against the base only (window W = 1). The bootstrap detector compares with
           the parent anyway, so it behaves as in the thesis; threshold and t-test see a window of 1.

Source trees: the head is the checked-out --source-dir; any other commit (the base in compare mode,
or a stored parent in history mode) gets its own `git worktree` in --work, built once with
--build-command. In compare mode --base-dir can point to an already prepared tree instead.
Every JMH call runs `cd <tree> && <jmh-command> '<regex>' <run options> <jmh-args> -rf json -rff <out>`.
"""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import numpy as np

from . import history, jmh, machine, noise
from .check import run_check
from .runner import CommandRunner
from .summary import counts, render, verdict_of

ACTION_VERSION = "nasc-ci action 1.0 (Dec 2026)"


def log(*a):
    print("[nasc-ci]", *a, file=sys.stderr, flush=True)


def bash(cmd, cwd=None):
    log("$", cmd if cwd is None else f"(in {cwd}) {cmd}")
    subprocess.run([os.environ.get("NASC_BASH", "bash"), "-c", cmd], cwd=cwd, check=True)


def dq(text):
    """Double quotes, understood by both sh (the runner) and cmd.exe (local tests on Windows)."""
    return "\"" + str(text) + "\""


class Trees:
    """label/commit -> built source folder, kept in <work>/trees.json so rerun calls can find it."""

    def __init__(self, work):
        self.work = Path(work)
        self.file = self.work / "trees.json"
        self.state = json.loads(self.file.read_text()) if self.file.exists() else \
            {"config": {}, "labels": {}, "revs": {}}

    @property
    def config(self):
        return self.state["config"]

    def save(self):
        self.work.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(self.state, indent=1))

    def add(self, label, rev, folder, build=True):
        folder = str(Path(folder).resolve())
        if build and self.config.get("build_command"):
            bash(self.config["build_command"], cwd=folder)
        self.state["labels"][label] = folder
        if rev:
            self.state["revs"][rev] = folder
        self.save()
        return folder

    def get(self, rev, label=None):
        """Folder of this label or commit; a new worktree of the source repository, built, if unknown."""
        if label and label in self.state["labels"]:
            return self.state["labels"][label]
        if rev in self.state["revs"]:
            return self.state["revs"][rev]
        src = self.config["source_dir"]
        folder = self.work / "trees" / rev[:12]
        if not folder.exists():
            subprocess.run(["git", "-C", src, "fetch", "--quiet", "--depth=1", "origin", rev], check=False)
            bash(f"git -C {shlex.quote(src)} worktree add --detach {shlex.quote(str(folder))} {shlex.quote(rev)}")
        return self.add(label or rev[:7], rev, folder)


def jmh_run(trees, folder, regex, run_options, out):
    cmd = (f"{trees.config['jmh_command']} {shlex.quote(regex)} {run_options} {trees.config['jmh_args']} "
           f"-rf json -rff {shlex.quote(str(out))}")
    bash(cmd, cwd=folder)
    return jmh.read(out)


def record(trees, folder, name, forks, iterations):
    out = trees.work / f"record-{name}.json"
    res = jmh_run(trees, folder, trees.config["benchmarks"], f"-f {forks} -i {iterations}", out)
    if not res:
        raise SystemExit(f"JMH wrote no results for {trees.config['benchmarks']!r} in {folder}")
    log(f"recorded {len(res)} benchmarks for {name}")
    return res


def cmd_rerun(a):
    trees = Trees(a.work)
    folder = trees.get(a.rev, a.label)
    regex = "^" + re.escape(a.benchmark) + "$"
    jmh_run(trees, folder, regex, f"-f 1 -i {a.iterations}", a.out)


def parse_sets(items):
    out = {}
    for kv in items:
        if not kv.strip():
            continue
        k, v = kv.split("=", 1)
        for kind in (int, float):
            try:
                v = kind(v)
                break
            except ValueError:
                pass
        out[k.strip()] = v
    return out


def cmd_run(a):
    work = Path(a.work).resolve()
    trees = Trees(work)
    trees.state["config"] = {"source_dir": str(Path(a.source_dir).resolve()), "build_command": a.build_command,
                             "jmh_command": a.jmh_command, "jmh_args": a.jmh_args, "benchmarks": a.benchmarks}
    trees.save()
    overrides = parse_sets(a.set)
    if a.mode == "compare":
        overrides["window"] = 1
    rerun = (f"{dq(sys.executable)} -m nasc_ci.action rerun --work {dq(work)} "
             "--rev {rev} --label {label} --benchmark \"{benchmark}\" --iterations {iterations} --out {out}")
    runner = CommandRunner(rerun)
    rng = np.random.default_rng(a.seed)
    m = machine.describe()
    head_label = a.head_label or a.head_sha[:7]

    if a.mode == "compare":
        h = history.new(overrides)
        base_label = a.base_label or a.base_sha[:7]
        if base_label == head_label:
            base_label += "-base"
        prof = noise.load_profile(a.noise_profile, h["settings"]) if a.noise_profile else None
        base_dir = trees.add(base_label, None, a.base_dir) if a.base_dir else trees.get(a.base_sha, base_label)
        head_dir = trees.add(head_label, None, a.source_dir)
        base_res = record(trees, base_dir, base_label, a.forks, a.iterations)
        head_res = record(trees, head_dir, head_label, a.forks, a.iterations)
        run_check(h, base_res, a.base_sha, base_label, runner, rng, save=True, profile=prof, machine_info=m)
        rows = run_check(h, head_res, a.head_sha, head_label, runner, rng, save=True, profile=prof, machine_info=m)
        base = (base_label, a.base_sha)
        note = ("Compare mode: head checked against the base only (W = 1); bootstrap as in the thesis, "
                "threshold and t-test differ from the thesis method (window of 1)."
                + ("" if prof else " No noise profile given: c_w = c_t = 1 % defaults."))
    else:
        h = history.load(a.history, overrides)
        prof = noise.load_profile(a.noise_profile, h["settings"]) if a.noise_profile else None
        head_dir = trees.add(head_label, a.head_sha, a.source_dir)
        head_res = record(trees, head_dir, head_label, a.forks, a.iterations)
        rows = run_check(h, head_res, a.head_sha, head_label, runner, rng, save=a.save_history,
                         profile=prof, machine_info=m)
        if a.save_history:
            history.save(h, a.history)
        base, note = None, f"History mode: {len(h['versions'])} stored versions."

    text = render(rows, h["settings"], a.mode, (head_label, a.head_sha), base, m, note)
    print(text)
    for target in [a.summary, os.environ.get("GITHUB_STEP_SUMMARY")]:
        if target:
            with open(target, "a", encoding="utf-8") as f:
                f.write(text + "\n")
            break
    report = work / "nasc-report.json"
    report.write_text(json.dumps({"tool": ACTION_VERSION, "mode": a.mode, "settings": h["settings"],
                                  "machine": m, "rows": rows}, indent=1, default=float))
    c = counts(rows)
    outputs = {"verdict": verdict_of(rows), "flagged": c["flagged"], "confirmed": c["confirmed"],
               "dismissed": c["dismissed"], "report": str(report)}
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.writelines(f"{k}={v}\n" for k, v in outputs.items())
    log("outputs:", outputs)
    return 1 if (a.fail_on_confirmed and outputs["verdict"] == "regression") else 0


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="nasc_ci.action", description=ACTION_VERSION)
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--mode", choices=["history", "compare"], default="history")
    r.add_argument("--work", default=os.path.join(os.environ.get("RUNNER_TEMP", "."), "nasc-ci"))
    r.add_argument("--source-dir", default=".")
    r.add_argument("--base-dir", default="")
    r.add_argument("--head-sha", required=True)
    r.add_argument("--base-sha", default="")
    r.add_argument("--head-label", default="")
    r.add_argument("--base-label", default="")
    r.add_argument("--build-command", default="")
    r.add_argument("--jmh-command", required=True)
    r.add_argument("--jmh-args", default="")
    r.add_argument("--benchmarks", default=".*")
    r.add_argument("--forks", type=int, default=3)
    r.add_argument("--iterations", type=int, default=20)
    r.add_argument("--noise-profile", default="")
    r.add_argument("--history", default="nasc_history.json")
    r.add_argument("--save-history", type=lambda x: x.lower() == "true", default=True)
    r.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    r.add_argument("--seed", type=int, default=1)
    r.add_argument("--summary", default="")
    r.add_argument("--fail-on-confirmed", type=lambda x: x.lower() == "true", default=True)
    q = sub.add_parser("rerun")
    for name in ["work", "rev", "label", "benchmark", "out"]:
        q.add_argument("--" + name, required=True)
    q.add_argument("--iterations", type=int, required=True)
    a = p.parse_args(argv)
    if a.command == "rerun":
        cmd_rerun(a)
        return 0
    if a.mode == "compare" and not (a.base_dir or a.base_sha):
        p.error("compare mode needs --base-sha or --base-dir")
    a.base_sha = a.base_sha or "base"
    return cmd_run(a)


if __name__ == "__main__":
    sys.exit(main())
