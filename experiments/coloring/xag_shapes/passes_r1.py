"""Regime R1 for the five discovery graphs that passes.py covers in R3 only.

The unused colour codes of R1 are where the AND-reducing passes find shared logic, and Belletti-Simple costs exist for
R1 on all nine graphs, so the comparison is completed here with the same configurations and shapes as passes.py.

Run from the repository root after passes.py:
    LOGIQUE_OPTIMIZER_EXECUTABLE=... LOGIQUE_STUDY_RUN=dump/MMDDHHMMSS-xag-shapes uv run --no-sync python experiments/coloring/xag_shapes/passes_r1.py
"""

from dataclasses import replace
import time

import pandas as pd

from logique.paths import study_folder
from passes import CONFIGS, EXAMPLES, GRAPHS, ROOT, SHAPES
from logique.benchmarks.costs import clifford_t, ft_metrics, paired_relative_phase_toffolis
from logique.benchmarks.scheduling import priced_t_depth
from logique.circuits.search import logique_instance
from logique.coloring.dimacs import read_dimacs


def main():
    rows = []
    for graph in [g for g in GRAPHS if g not in EXAMPLES]:
        problem = replace(read_dimacs(ROOT / "datasets/graphs/discovery" / f"{graph}.col"), precolored={})
        for shape, (balanced, tree) in SHAPES.items():
            for config, options in CONFIGS.items():
                start = time.perf_counter()
                inst = logique_instance(problem, "xag", "R1", balanced=balanced, tree=tree, schedule=True, **options)
                seconds = time.perf_counter() - start
                oracle = inst.oracle
                ft = ft_metrics(clifford_t(paired_relative_phase_toffolis(oracle)))
                s = inst.structure
                rows.append({
                    "graph": graph, "regime": "R1", "shape": shape, "config": config,
                    "AND": s["AND"], "XOR": s["XOR"], "mult_depth": s["multiplicative_depth"],
                    "qubits": oracle.num_qubits, "t_count": int(ft["t_count"]),
                    "t_depth": priced_t_depth(oracle), "md_bound": 4 * (s["multiplicative_depth"] - 1) + 3,
                    "applied": s["scheduled"], "equivalent": s.get("optimizer_equivalent"),
                    "validation": inst.validation.get("coverage", {}).get("status"),
                    "optimizer_s": inst.timings.get("optimizer_s"),
                    "mc_reduction_s": inst.timings.get("mc_reduction_s"),
                    "synthesis_s": inst.timings.get("synthesis_s"), "schedule_s": inst.timings.get("schedule_s"),
                    "total_s": seconds,
                })
                r = rows[-1]
                print(graph, "R1", shape, config, r["AND"], r["mult_depth"], r["t_depth"], flush=True)
    table = pd.DataFrame(rows)
    assert table.loc[table.equivalent.notna(), "equivalent"].astype(bool).all()
    target = study_folder("xag-shapes") / "passes_r1.csv"
    table.to_csv(target, index=False)
    print("wrote", target)


if __name__ == "__main__":
    main()
