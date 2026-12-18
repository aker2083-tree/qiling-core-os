"""Deterministic synthetic long-sequence stress test; not official DejaVuBench.

Equal one-attempt budgets; identical task sequences per seed; separate stores.
An oracle is deliberately not used. Best fixed A/B is retrospective reference,
not a deployable forecast. Reports both strengths and weaknesses.
"""
from collections import defaultdict
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
import json
import random

from qiling_core_v02 import Assessment, ExperienceStore, QiLingCoreV02, Strategy, Task

SEEDS = (11, 23, 37, 41, 59)
N = 80
STRATEGIES = [Strategy("A@1", lambda _: "A"), Strategy("B@1", lambda _: "B")]


def stream(scenario, seed):
    rng = random.Random(seed)
    for i in range(N):
        scope = "default@1"
        if scenario == "stable_A":
            p_a = .85
        elif scenario == "stable_B":
            p_a = .15
        elif scenario == "drift":
            p_a = .85 if i < N // 2 else .15
        elif scenario == "noise":
            p_a = .5
        elif scenario == "two_scopes":
            scope = "group-a@1" if i % 2 == 0 else "group-b@1"
            p_a = .85 if i % 2 == 0 else .15
        else:
            raise ValueError(scenario)
        yield scope, "A" if rng.random() < p_a else "B"


def evaluate(sequence, path, enabled):
    core = QiLingCoreV02(ExperienceStore(path), history_window=12,
                         memory_enabled=enabled)
    wins = []
    for i, (scope, expected) in enumerate(sequence):
        if i and i % 20 == 0:  # simulate repeated reconstruction from disk
            core = QiLingCoreV02(ExperienceStore(path), history_window=12,
                                 memory_enabled=enabled)
        def verify(_, output):
            match = output == expected
            return Assessment(match, float(match), "match" if match else "mismatch")
        result = core.run(Task(scope, None), STRATEGIES, verify)
        wins.append(int(result.passed))
    return wins


def benchmark():
    report = {}
    with TemporaryDirectory() as tmp:
        for scenario in ("stable_A", "stable_B", "drift", "noise", "two_scopes"):
            baseline, memory, hindsight, late_baseline, late_memory = [], [], [], [], []
            for seed in SEEDS:
                seq = list(stream(scenario, seed))
                directory = Path(tmp) / f"{scenario}-{seed}"
                base = evaluate(seq, directory / "baseline.sqlite3", False)
                mem = evaluate(seq, directory / "memory.sqlite3", True)
                baseline.append(sum(base) / N)
                memory.append(sum(mem) / N)
                # Best constant label in hindsight per scope; not a fair
                # prospective method, provided only as a reference.
                groups = defaultdict(list)
                for scope, expected in seq:
                    groups[scope].append(expected)
                hindsight.append(sum(max(g.count("A"), g.count("B"))
                                     for g in groups.values()) / N)
                late_baseline.append(sum(base[N // 2:]) / (N // 2))
                late_memory.append(sum(mem[N // 2:]) / (N // 2))
            report[scenario] = {
                "attempts_each_arm": len(SEEDS) * N,
                "fixed_first_accuracy_pct": round(100 * mean(baseline), 2),
                "memory_accuracy_pct": round(100 * mean(memory), 2),
                "difference_pp": round(100 * (mean(memory) - mean(baseline)), 2),
                "memory_seed_range_pct": [round(100 * min(memory), 2),
                                          round(100 * max(memory), 2)],
                "best_fixed_hindsight_pct": round(100 * mean(hindsight), 2),
                "second_half_fixed_pct": round(100 * mean(late_baseline), 2),
                "second_half_memory_pct": round(100 * mean(late_memory), 2),
            }
    return {"seeds": list(SEEDS), "tasks_per_seed_scenario": N,
            "history_window": 12, "scenarios": report}


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2, ensure_ascii=False))
