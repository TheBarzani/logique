"""Logic-network optimization passes before mapping, on the nine discovery graphs.

For each graph, regime (R3 for all nine, R1 for the four example graphs) and conjunction shape (chain, input, rounds,
timed), the XAG flow's oracle is built with every optimization configuration below, scheduled, verified as the study
verifies it and priced as the study prices it. Each optimizer result is also proved equivalent to the encoder's
network by a SAT miter inside the optimizer.

Configurations:
  none              the bridge maps the encoder's network as read
  current           the bridge's bidecomposition refactoring (the study's setting)
  refactor          the same refactoring run by the optimizer (a consistency check against "current")
  +<pass>           refactoring, then one pass: rewrite, resub, dc, fraig, balance, depth, linear, window
  mc                tweedledum's multiplicative-complexity flow (5-input minimum-MC database), then refactoring
  size              refactor, rewrite, resub, fraig, dc, rewrite, resub (AND-count script)
  size+depth        the size script, then depth and balance

Recorded per case: AND and XOR gates, multiplicative depth, qubits, T-count, priced scheduled T-depth, the
multiplicative-depth bound 4(d - 1) + 3, the SAT verdict, the validation status and the times.

Run from the repository root with the optimizer built (about ten minutes):; the table is written to LOGIQUE_STUDY_RUN (or a new dump folder):
    LOGIQUE_OPTIMIZER_EXECUTABLE=... LOGIQUE_STUDY_RUN=dump/MMDDHHMMSS-xag-shapes uv run --no-sync python experiments/coloring/xag_shapes/passes.py
"""

from dataclasses import replace
from pathlib import Path
import time

import pandas as pd

from logique.paths import study_folder

from logique.benchmarks.costs import clifford_t, ft_metrics, paired_relative_phase_toffolis
from logique.benchmarks.scheduling import priced_t_depth
from logique.circuits.search import logique_instance
from logique.coloring.dimacs import read_dimacs

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "pyproject.toml").exists())

GRAPHS = ["K3", "K5", "K10", "K20", "myciel3", "myciel4", "myciel5", "2-Insertions_3", "zed-city_2019"]
EXAMPLES = ["K3", "K5", "myciel3", "zed-city_2019"]
SHAPES = {"chain": (False, "input"), "input": (True, "input"), "rounds": (True, "rounds"), "timed": (True, "timed")}
SINGLE = ["rewrite", "resub", "dc", "fraig", "balance", "depth", "linear", "window"]
SIZE = ["refactor", "rewrite", "resub", "fraig", "dc", "rewrite", "resub"]
CONFIGS = {
    "none": {"optimization": "none"},
    "current": {},
    "refactor": {"passes": ["refactor"], "optimization": "none"},
    **{f"+{name}": {"passes": ["refactor", name], "optimization": "none"} for name in SINGLE},
    "mc": {"mc_reduction": True},
    "size": {"passes": SIZE, "optimization": "none"},
    "size+depth": {"passes": [*SIZE, "depth", "balance"], "optimization": "none"},
}


def main():
    rows = []
    for graph in GRAPHS:
        problem = replace(read_dimacs(ROOT / "datasets/graphs/discovery" / f"{graph}.col"), precolored={})
        for regime in ("R3", "R1") if graph in EXAMPLES else ("R3",):
            for shape, (balanced, tree) in SHAPES.items():
                for config, options in CONFIGS.items():
                    start = time.perf_counter()
                    inst = logique_instance(
                        problem, "xag", regime, balanced=balanced, tree=tree, schedule=True, **options
                    )
                    seconds = time.perf_counter() - start
                    oracle = inst.oracle
                    ft = ft_metrics(clifford_t(paired_relative_phase_toffolis(oracle)))
                    s = inst.structure
                    rows.append({
                        "graph": graph, "regime": regime, "shape": shape, "config": config,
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
                    print(graph, regime, shape, config, r["AND"], r["mult_depth"], r["t_depth"], flush=True)
    table = pd.DataFrame(rows)
    target = study_folder("xag-shapes") / "passes.csv"
    table.to_csv(target, index=False)
    print("wrote", target)
    assert table.loc[table.equivalent.notna(), "equivalent"].astype(bool).all()
    # The optimizer's refactoring comes from a newer mockturtle than the bridge's; report where they differ.
    key = ["graph", "regime", "shape"]
    current = table[table.config == "current"].set_index(key)["AND"]
    optimizer = table[table.config == "refactor"].set_index(key)["AND"]
    print("refactorings differ on:", list(current[current != optimizer].index))


if __name__ == "__main__":
    main()
