"""A stand-in for JMH for the end-to-end test: same command-line shape, JMH JSON output, no Java.

  python fake_jmh.py '<regex>' -f FORKS -i ITERATIONS [other JMH options ignored] -rf json -rff OUT

Run in a "source tree" folder that holds speed.json, e.g. {"demo.Bench.slow": 1.10}: that benchmark's
time per operation is multiplied by 1.10 there. Every iteration has 0.3 % random noise.
"""
import json
import os
import random
import re
import sys

BENCHMARKS = {"demo.Bench.fast": 100.0, "demo.Bench.slow": 250.0, "demo.Bench.steady": 40.0}

args = sys.argv[1:]
regex = args[0]


def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default


forks, iterations, out = int(opt("-f", 1)), int(opt("-i", 20)), opt("-rff")
speed = json.load(open("speed.json")) if os.path.exists("speed.json") else {}
rnd = random.Random()
result = []
for name, base in BENCHMARKS.items():
    if not re.search(regex, name):
        continue
    level = base * speed.get(name, 1.0)
    raw = [[level * (1 + rnd.gauss(0, 0.003)) for _ in range(iterations)] for _ in range(forks)]
    score = sum(map(sum, raw)) / (forks * iterations)
    result.append({"benchmark": name, "mode": "avgt", "params": {},
                   "primaryMetric": {"score": score, "scoreUnit": "ns/op", "rawData": raw}})
with open(out, "w") as f:
    json.dump(result, f)
