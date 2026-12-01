"""Every conjunction shape, with and without the scheduler, on the nine discovery graphs.

For each graph, regime (R3 for all nine, R1 for the four example graphs), shape (the left-deep chain of the main
study, and the balanced trees in input, rounds and timed order) and scheduling setting, the XAG flow's oracle is built
with the library (``logique_instance``), verified as the study verifies it, and priced as the study prices it
(``priced_t_depth``: paired relative phases, Clifford+T lowering). The XAG oracle has no gate with three or more
controls, so no MCX policy is involved.

Recorded per case: AND gates, multiplicative depth, qubits, T-count, priced T-depth, two lower bounds on the T-depth
(the multiplicative-depth bound 4(d - 1) + 3 and the dependency bound of the scheduler's timing model), and the times
of synthesis and scheduling. The invariants (same AND gates, qubits and T-count for every shape and setting) are
asserted.

Run from the repository root (a few minutes):; the table is written to LOGIQUE_STUDY_RUN (or a new dump folder):
    LOGIQUE_STUDY_RUN=dump/MMDDHHMMSS-xag-shapes uv run --no-sync python experiments/coloring/xag_shapes/shapes.py
"""

from dataclasses import replace
from pathlib import Path
import time

import pandas as pd

from logique.paths import study_folder

from logique.benchmarks.costs import clifford_t, ft_metrics, paired_relative_phase_toffolis
from logique.benchmarks.scheduling import priced_t_depth, schedule_order
from logique.circuits.search import logique_instance
from logique.coloring.dimacs import read_dimacs

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "pyproject.toml").exists())

GRAPHS = ["K3", "K5", "K10", "K20", "myciel3", "myciel4", "myciel5", "2-Insertions_3", "zed-city_2019"]
EXAMPLES = ["K3", "K5", "myciel3", "zed-city_2019"]
SHAPES = {"chain": (False, "input"), "input": (True, "input"), "rounds": (True, "rounds"), "timed": (True, "timed")}


def main():
    rows = []
    for graph in GRAPHS:
        problem = replace(read_dimacs(ROOT / "datasets/graphs/discovery" / f"{graph}.col"), precolored={})
        for regime in ("R3", "R1") if graph in EXAMPLES else ("R3",):
            for shape, (balanced, tree) in SHAPES.items():
                for scheduled in (False, True):
                    start = time.perf_counter()
                    inst = logique_instance(problem, "xag", regime, balanced=balanced, tree=tree, schedule=scheduled)
                    seconds = time.perf_counter() - start
                    oracle = inst.oracle
                    ft = ft_metrics(clifford_t(paired_relative_phase_toffolis(oracle)))
                    _, bound = schedule_order(oracle)
                    s = inst.structure
                    rows.append({
                        "graph": graph, "regime": regime, "shape": shape, "scheduled": scheduled,
                        "applied": s["scheduled"], "AND": s["AND"], "mult_depth": s["multiplicative_depth"],
                        "qubits": oracle.num_qubits, "t_count": int(ft["t_count"]),
                        "t_depth": priced_t_depth(oracle), "md_bound": 4 * (s["multiplicative_depth"] - 1) + 3,
                        "dependency_bound": bound, "form": inst.form,
                        "validation": inst.validation.get("coverage", {}).get("status"),
                        "synthesis_s": inst.timings.get("synthesis_s"), "schedule_s": inst.timings.get("schedule_s"),
                        "total_s": seconds,
                    })
                    print(graph, regime, shape, scheduled, rows[-1]["t_depth"], flush=True)
    table = pd.DataFrame(rows)
    for (graph, regime), group in table.groupby(["graph", "regime"]):
        for column in ("AND", "qubits", "t_count"):
            assert group[column].nunique() == 1, (graph, regime, column, group[column].unique())
    target = study_folder("xag-shapes") / "shapes.csv"
    table.to_csv(target, index=False)
    print("wrote", target)


if __name__ == "__main__":
    main()
