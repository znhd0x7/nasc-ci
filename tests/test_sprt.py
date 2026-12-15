"""Unit tests of NASC's truncated SPRT (nasc_ci/confirm.py) and the run-length rule (nasc_ci/noise.py).

Equation numbers are those of the paper (v6b): s_b (3), y (4), LLR (5), n_b (6), N_max (7).
Run:  python -m pytest -q tests
"""
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nasc_ci import history  # noqa: E402
from nasc_ci.confirm import CAND_FIRST, REF_FIRST, batch_order, nasc_confirm, wald_bounds  # noqa: E402
from nasc_ci.noise import Noise, plan  # noqa: E402

S = dict(history.DEFAULT_SETTINGS)          # alpha = beta = 0.05, delta_min = 2 %, K_max = 5, n_max = 4, cap 3


def noise(c_w, c_t, n_b):
    return Noise(c_w, c_t, n_b, True, 0.0, 5, True)


def fixed(cand, ref, calls=None):
    """measure() that returns the same candidate / reference mean every batch."""
    def measure(side, n_blocks):
        if calls is not None:
            calls.append(side)
        return cand if side == "candidate" else ref
    return measure


def theta_of(nz):
    return S["delta_min"] / math.sqrt(nz.c_t ** 2 + nz.c_w ** 2 / nz.n_b)   # theta_min = delta_min / s_b (3)


def test_wald_boundaries_are_plus_minus_ln19():
    a, b = wald_bounds(0.05, 0.05)
    assert a == pytest.approx(math.log(19)) and b == pytest.approx(-math.log(19))
    assert round(a, 2) == 2.94 and round(b, 2) == -2.94


def test_clear_slowdown_reaches_alert_boundary():
    # c_w = c_t = 0.5 %, n_b = 1: s_b = 0.707 %, theta = 2.83; a 10 % slowdown gives y = 14.1, capped at
    # y_high = theta/2 + min(c, 2/3 * 2 * A / theta) = 2.80 -> LLR 1.96 after batch 1, 3.92 >= A after batch 2.
    c = nasc_confirm(fixed(1.10, 1.00), noise(0.005, 0.005, 1), 1.0, S)
    assert c.confirmed and c.ended_by == "alert boundary" and c.batches == 2
    assert c.llr[-1] >= wald_bounds(0.05, 0.05)[0] > c.llr[0]


def test_no_change_reaches_dismiss_boundary():
    # y = 0 every batch -> LLR_k = theta/4 (0 - k theta) = -k theta^2 / 4 = -2.0 k -> below B = -2.94 at k = 2
    nz = noise(0.005, 0.005, 1)
    c = nasc_confirm(fixed(1.0, 1.0), nz, 1.0, S)
    assert not c.confirmed and c.ended_by == "dismiss boundary" and c.batches == 2
    th = theta_of(nz)
    assert c.llr == pytest.approx([-k * th ** 2 / 4 for k in (1, 2)])


def test_llr_is_equation_5():
    # Lambda_k = theta/4 (2 S_k - k theta), S_k = sum of y_j (4) with y_j = (cand - ref) / (level s_b)
    nz = noise(0.05, 0.05, 4)                       # very noisy: no boundary is reached
    c = nasc_confirm(fixed(1.01, 1.00), nz, 1.0, S)
    s_b = math.sqrt(nz.c_t ** 2 + nz.c_w ** 2 / nz.n_b)
    th = S["delta_min"] / s_b
    y = 0.01 / s_b
    assert c.llr == pytest.approx([th / 4 * (2 * k * y - k * th) for k in range(1, 6)])


def test_truncation_uses_level_rule_after_k_max():
    nz = noise(0.05, 0.05, 4)
    c = nasc_confirm(fixed(1.01, 1.00), nz, 1.0, S)
    assert c.batches == S["k_max"] == 5 and c.ended_by == "level rule after K_max"
    s_b = math.sqrt(nz.c_t ** 2 + nz.c_w ** 2 / nz.n_b)
    total = 5 * 0.01 / s_b                          # 0.89 < z_0.95 sqrt(2 K_max) = 5.20 -> not confirmed
    assert not c.confirmed and total < 1.6449 * math.sqrt(10)
    big = nasc_confirm(fixed(1.06, 1.00), nz, 1.0, S)   # sum of y = 5.37 > 5.20 (stays between the boundaries)
    assert big.ended_by == "level rule after K_max" and big.confirmed


def test_cap_limits_one_outlier():
    # a 1000 % "slowdown" in one batch counts no more than y_high (Huber-style cap)
    nz = noise(0.005, 0.005, 1)
    th = theta_of(nz)
    y_high = th / 2 + min(S["cap"], 2 / 3 * 2 * wald_bounds(0.05, 0.05)[0] / th)
    c = nasc_confirm(fixed(11.0, 1.0), nz, 1.0, S)
    assert c.llr[0] == pytest.approx(th / 4 * (2 * y_high - th))


def test_abba_order_and_fresh_scale():
    calls = []
    nz = noise(0.05, 0.05, 4)
    c = nasc_confirm(fixed(1.01, 1.00, calls), nz, 123.0, S)       # ref_level is ignored with scale=fresh
    assert c.orders == [CAND_FIRST, REF_FIRST, CAND_FIRST, REF_FIRST, CAND_FIRST]
    assert calls[:4] == ["candidate", "reference", "reference", "candidate"]
    assert c.scales == pytest.approx([1.0] * 5) and c.scale == "fresh"
    assert batch_order(2, "fixed") == CAND_FIRST


def test_stored_scale_divides_by_reference_level():
    nz = noise(0.05, 0.05, 4)
    c = nasc_confirm(fixed(1.01, 1.00), nz, 2.0, {**S, "scale": "stored"})
    assert c.scales == [2.0] * 5


def test_cost_bound_equation_7():
    for cand in (1.0, 1.01, 1.10):
        nz = noise(0.02, 0.01, 3)
        c = nasc_confirm(fixed(cand, 1.0), nz, 1.0, S)
        assert c.extra_runs == 2 * c.batches and c.extra_blocks == 2 * c.batches * nz.n_b
        assert c.extra_blocks <= 2 * S["k_max"] * nz.n_b               # N_max = 2 K_max n_b (7)


def test_run_length_equation_6():
    z = 2 * 1.6448536269514722                                          # z_{1-alpha} + z_{1-beta}
    # c_t = 0: n_b = ceil(2 c_w^2 z^2 / (K_max delta^2))
    p = plan(0.015, 0.0, S)
    assert p.n_b == math.ceil(2 * 0.015 ** 2 / (5 * 0.02 ** 2 / z ** 2)) == 3 and p.feasible
    assert plan(0.001, 0.0, S).n_b == 1                                 # clipped at n_min = 1
    q = plan(0.05, 0.0, S)                                              # would need 28 blocks > n_max = 4
    assert not q.feasible and q.n_b == S["n_max"]
    assert not plan(0.001, 0.02, S).feasible                            # c_t alone too large: no room
