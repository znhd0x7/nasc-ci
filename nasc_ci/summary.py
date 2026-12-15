"""GitHub Actions job summary for one NASC-CI check (new in the nasc-ci action; not in the thesis core).

One table row per benchmark: what the base detector saw, NASC's verdict, the batches used (K), the
log-likelihood ratio (LLR, equation (5)) at the end and how the test ended; then, per confirmation,
the LLR after every batch against Wald's boundaries A and B.
"""

import math
import re

from .confirm import wald_bounds

ICON = {"confirmed": "🔴", "dismissed": "🟢", "no flag": "⚪", "warm-up": "⏳"}


def pct(x):
    return "–" if x is None else f"{x * 100:+.2f}%"


def verdict_of(rows):
    if any(r["decision"] == "confirmed" for r in rows):
        return "regression"
    if rows and all(r["decision"] == "warm-up" for r in rows):
        return "warm-up"
    return "pass"


def counts(rows):
    return {"flagged": sum(r["flagged"] for r in rows),
            "confirmed": sum(r["decision"] == "confirmed" for r in rows),
            "dismissed": sum(r["decision"] == "dismissed" for r in rows),
            "checked": sum(r["decision"] != "warm-up" for r in rows),
            "extra_blocks": sum(r["extra_blocks"] for r in rows)}


def short(name):
    """io.jenetics.internal.util.IndexSorterPerf.heapSort80 -> IndexSorterPerf.heapSort80"""
    head = name.split(" [")[0]
    tail = name[len(head):]
    return ".".join(head.split(".")[-2:]) + tail


def render(rows, settings, mode, head, base=None, machine=None, note=None):
    """rows: from check.run_check for the new version. head / base: (label, commit)."""
    s = settings
    upper, lower = wald_bounds(s["alpha"], s["beta"])
    c = counts(rows)
    v = verdict_of(rows)
    title = {"regression": f"🔴 {c['confirmed']} confirmed slowdown{'s' * (c['confirmed'] != 1)}",
             "pass": "✅ No confirmed slowdown", "warm-up": "⏳ Warm-up: history too short to check"}[v]
    out = [f"## NASC-CI performance check: {title}", ""]
    def sha(x):
        return f" ({x[:7]})" if re.fullmatch(r"[0-9a-f]{7,40}", x or "") else ""
    against = f" vs base `{base[0]}`{sha(base[1])}" if base else ""
    out.append(f"**Mode:** `{mode}` · **head** `{head[0]}`{sha(head[1])}{against} · "
               f"**base detector:** `{s['detector']}`" + (f" · **runner:** {machine.get('cpu_model')}" if machine else ""))
    out.append("")
    if c["checked"]:
        out.append(f"The base detector flagged **{c['flagged']}** of {c['checked']} benchmarks; NASC confirmed "
                   f"**{c['confirmed']}** and dismissed **{c['dismissed']}** as noise, using "
                   f"{c['extra_blocks']} extra blocks of 5 iterations.")
        out.append("")
    out += ["| Benchmark | Base detector saw | NASC verdict | Batches K | Final LLR | Ended by | Extra runs | n_b |",
            "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        conf = r["confirmation"]
        verdict = {"confirmed": "**confirmed**", "dismissed": "dismissed (noise)", "no flag": "no flag",
                   "warm-up": "warm-up"}[r["decision"]]
        k = conf["batches"] if conf else "–"
        llr = f"{conf['llr'][-1]:+.2f}" if conf else "–"
        ended = conf["ended_by"] if conf else "–"
        runs = conf["extra_runs"] if conf else 0
        out.append(f"| {ICON[r['decision']]} `{short(r['benchmark'])}` | {pct(r['detector_change'])} | {verdict} | "
                   f"{k} | {llr} | {ended} | {runs} | {r['noise']['n_b']} |")
    out.append("")
    for r in rows:
        conf = r["confirmation"]
        if not conf:
            continue
        n = r["noise"]
        s_b = math.sqrt(n["c_t"] ** 2 + n["c_w"] ** 2 / n["n_b"])
        out += [f"<details><summary>{ICON[r['decision']]} <code>{short(r['benchmark'])}</code>: "
                f"{conf['batches']} batch{'es' * (conf['batches'] != 1)}, LLR {conf['llr'][-1]:+.2f}, "
                f"{conf['ended_by']}</summary>", "",
                f"c_w = {n['c_w'] * 100:.2f}%, c_t = {n['c_t'] * 100:.2f}%, n_b = {n['n_b']}, "
                f"s_b = {s_b * 100:.2f}% (eq. 3); boundaries A = {upper:+.2f}, B = {lower:+.2f}; "
                f"change in the re-runs {pct(conf['change'])}.", "",
                "| Batch k | Order | Candidate mean | Reference mean | Cand / ref − 1 | LLR after k (eq. 5) |",
                "|---|---|---|---|---|---|"]
        for i, ((cm, rm), llr) in enumerate(zip(conf["pairs"], conf["llr"]), 1):
            order = conf["orders"][i - 1] if conf.get("orders") else ""
            mark = " ≥ A" if llr >= upper else (" ≤ B" if llr <= lower else "")
            out.append(f"| {i} | {order} | {cm:.4g} | {rm:.4g} | {pct(cm / rm - 1)} | {llr:+.3f}{mark} |")
        out += ["", "</details>", ""]
    out.append(f"<sub>NASC (truncated SPRT): α = {s['alpha']}, β = {s['beta']}, A = {upper:+.2f}, B = {lower:+.2f}, "
               f"δ_min = {s['delta_min']:.0%}, K_max = {s['k_max']}, n_max = {s['n_max']}, cap c = {s['cap']}, "
               f"scale = {s.get('scale')}, order = {s.get('order')}, window W = {s['window']}; level rule after K_max."
               + (f" {note}" if note else "") + "</sub>")
    out.append("")
    return "\n".join(out)
