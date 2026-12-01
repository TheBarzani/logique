# Maintained notebooks

Source notebooks keep empty outputs. Run them with `uv run --no-sync logique notebook run PATH --offline` after setup
and cache acquisition; the runner writes the executed copy and its figures to a new folder under `dump/`.

## Tutorials

| Notebook | Purpose |
| --- | --- |
| [Graph coloring](tutorials/graph_coloring.ipynb) | DIMACS through verified oracle and Grover iteration |
| [K3 illustrative example](tutorials/k3_illustrative_example.ipynb) | The paper's K3 example, from graph to circuits (replay environment) |
| [Boolean workspace](tutorials/boolean_workspace.ipynb) | Five methods, circuit contracts, and conditional workspace |

## Graph-coloring oracles

The studies of the graph-coloring oracles: the explicit cost model, the corrected comparison, and focused
studies of the XAG flow and the measurement-based pricing. Run commands and data requirements are
in the [coloring README](coloring/README.md).

| Notebook | Purpose |
| --- | --- |
| [Overview](coloring/overview.ipynb) | Everything done so far, with results, charts and circuits |
| [K3 explicit costs](coloring/k3_explicit_costs.ipynb) | K3 from predicate to explicitly decomposed circuits and their costs |
| [MCX decompositions](coloring/mcx_decompositions.ipynb) | Multi-controlled X constructions for 3 to 20 controls |
| [Corrected comparison](coloring/corrected_comparison.ipynb) | Analysis of a controlled study against the strongest baseline |
| [XAG and Belletti-Simple](coloring/xag_belletti_equivalence.ipynb) | The XAG oracle and Belletti-Simple as one construction under the edge-only predicate |
| [XAG shapes](coloring/xag_shapes/xag_shapes.ipynb) | The XAG mapping, the shapes of the final conjunction, gate scheduling and logic-network optimizations |
| [Logical-AND detector](coloring/logical_and_detector/logical_and_detector.ipynb) | Independent checks of the pairs priced by measurement-based uncomputation |
| [Phase-oracle methods](coloring/phase_oracle_methods.ipynb) | Five K3 walkthroughs and nine-graph logical and U-CX oracle charts |
| [Saha–Belletti Grover circuits](coloring/saha_belletti_grover.ipynb) | Shared configuration for Logique and Saha–Belletti, logical counts of one Grover iteration |

## Boolean functions and workspace

| Notebook | Purpose |
| --- | --- |
| [EPFL visual study](boolean/epfl_visual_study.ipynb) | Connected logic diagrams, equations, and complete EPFL exports |
| [Conditionally clean ancillae](boolean/conditionally_clean_ancillae.ipynb) | Reasoning, circuit reconstruction and verification of conditionally clean workspace |
| [Borrowed inputs in a phase oracle](boolean/borrowed_inputs_phase_oracle.ipynb) | Two borrowed inputs in a phase-flip oracle, verified exhaustively |
| [int2float workspace](boolean/int2float_conditional_workspace.ipynb) | Conditionally clean system qubits in int2float's XAG circuit |

## Notes

The phase-oracle methods study uses `configs/coloring_phase_oracle_comparison.json` and requires the synthesis,
benchmarks, visualization, and notebooks extras plus system Graphviz. Run it with `--offline --timeout 3600`; the
timeout is per cell. Set `LOGIQUE_PHASE_STUDY_SMOKE=1` for the K3-only execution check. The notebook setup documents an
explicit build using the local pinned Caterpillar submodule. Existing environment settings take priority.

The original VCGC notebook versions, including saved outputs, are retained on
[`legacy/vcgc`](https://github.com/TheBarzani/logique/tree/legacy/vcgc). The [manuscript reproduction
study](manuscript/README.md) preserves the original VCGC scripts and reference data and validates regenerated figures
and metrics.
