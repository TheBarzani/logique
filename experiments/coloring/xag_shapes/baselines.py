"""Extract the Belletti-Simple oracle costs used as the reference of the deep-dive.

Sources: two study runs, given as arguments in this order:
- an unscheduled comparison of every generator (configs/repriced_comparison.json);
- the four problem-specific generators scheduled by the same list scheduler (configs/scheduled_baselines.json).

Rows: regime, graph, MCX policy (throwaway tree and Khattar-Gidney with two clean ancillas), scheduled or not, with the
oracle's T-count, T-depth and qubits in the unitary column. Writes baselines.csv to LOGIQUE_STUDY_RUN (or a new dump
folder).

Run from the repository root:
    LOGIQUE_STUDY_RUN=dump/MMDDHHMMSS-xag-shapes uv run --no-sync python experiments/coloring/xag_shapes/baselines.py \
        dump/MMDDHHMMSS-repriced-comparison dump/MMDDHHMMSS-scheduled-baselines
"""

from pathlib import Path
import sys

import pandas as pd

from logique.paths import study_folder




def main():
    unscheduled, scheduled_run = (Path(arg) for arg in sys.argv[1:3])
    rows = []
    for scheduled, run in ((False, unscheduled), (True, scheduled_run)):
        s = pd.read_csv(run / "summary.csv", low_memory=False)
        s = s[
            (s.method == "sb_simple")
            & (s.component == "oracle")
            & (s.metric_level == "fault-tolerant")
            & s.mcx_policy.isin(["throwaway_tree", "2_clean_kg24"])
        ]
        for _, r in s.iterrows():
            rows.append({
                "graph": r.benchmark, "regime": r.regime, "policy": r.mcx_policy, "scheduled": scheduled,
                "t_count": int(r.t_count), "t_depth": int(r.t_depth), "qubits": int(r.qubits_total), "run": run.name,
            })
    target = study_folder("xag-shapes") / "baselines.csv"
    pd.DataFrame(rows).to_csv(target, index=False)
    print("wrote", target, len(rows), "rows")


if __name__ == "__main__":
    main()
