# Graph-coloring oracle studies

These notebooks study the oracles that turn a graph-coloring predicate into a circuit: the explicit cost model, the
corrected comparison of the oracle generators, and focused studies of the XAG flow and the measurement-based
pricing. Like every maintained notebook, the sources keep empty outputs, and the runner writes
executed copies and figures to `dump/`.

| Notebook | Purpose | Data |
| --- | --- | --- |
| [Overview](overview.ipynb) | Everything done so far, with results, charts and circuits, including the cheaper preparations of the valid colors | A corrected study run |
| [K3 explicit costs](k3_explicit_costs.ipynb) | K3 from predicate to explicitly decomposed circuits and their costs | None |
| [MCX decompositions](mcx_decompositions.ipynb) | Multi-controlled X constructions for 3 to 20 controls | None |
| [Corrected comparison](corrected_comparison.ipynb) | Analysis of a controlled study against the strongest baseline | A corrected study run |
| [XAG and Belletti-Simple](xag_belletti_equivalence.ipynb) | The XAG oracle and Belletti-Simple as one construction under the edge-only predicate | Optional cross-check against a study run |
| [XAG shapes](xag_shapes/xag_shapes.ipynb) | How the XAG flow builds the oracle, the four shapes of the final conjunction, the commutation-aware scheduler and the logic-network optimizations | Tables from the scripts in `xag_shapes/` |
| [Logical-AND detector](logical_and_detector/logical_and_detector.ipynb) | Three independent checkers of the pairs that measurement-based uncomputation prices, adversarial circuits, and proposed fixes | None |
| [Phase-oracle methods](phase_oracle_methods.ipynb) | Five K3 walkthroughs and nine-graph logical and U-CX oracle charts | Runs its own configuration |
| [Saha–Belletti Grover circuits](saha_belletti_grover.ipynb) | Logical counts of one Grover iteration for Logique and Saha–Belletti | Runs its own configuration |

## Running

Notebooks that analyse a study never select a run implicitly: name the folder in `LOGIQUE_STUDY_RUN`.

```bash
uv run --no-sync logique benchmark run --config configs/corrected_comparison.json
LOGIQUE_STUDY_RUN=dump/MMDDHHMMSS-corrected-study uv run --no-sync logique notebook run experiments/coloring/overview.ipynb --offline
LOGIQUE_STUDY_RUN=dump/MMDDHHMMSS-corrected-study uv run --no-sync logique notebook run experiments/coloring/corrected_comparison.ipynb --offline
LOGIQUE_STUDY_RUN=dump/MMDDHHMMSS-corrected-study uv run --no-sync logique notebook run experiments/coloring/xag_belletti_equivalence.ipynb --offline
uv run --no-sync logique notebook run experiments/coloring/k3_explicit_costs.ipynb --offline
uv run --no-sync logique notebook run experiments/coloring/mcx_decompositions.ipynb --offline
uv run --no-sync logique notebook run experiments/coloring/logical_and_detector/logical_and_detector.ipynb --offline
```

The equivalence notebook uses `LOGIQUE_STUDY_RUN` only to cross-check its numbers against the study and runs without
it.

**Studies with companion scripts.** The XAG-shapes notebook reads tables that its scripts write. Set
`LOGIQUE_STUDY_RUN` once, run the scripts (each writes into that folder, or into a new dump folder when the variable
is unset), then run the notebook with the same variable:

```bash
# XAG shapes; Section 9 needs the XAG optimizer
uv run --no-sync logique native build --source external/native/xag_optimizer
export LOGIQUE_OPTIMIZER_EXECUTABLE="$PWD/external/native/xag_optimizer/build/xag_optimizer"
export LOGIQUE_STUDY_RUN=dump/MMDDHHMMSS-xag-shapes
uv run --no-sync logique benchmark run --config configs/repriced_comparison.json
uv run --no-sync logique benchmark run --config configs/scheduled_baselines.json
uv run --no-sync python experiments/coloring/xag_shapes/shapes.py
uv run --no-sync python experiments/coloring/xag_shapes/baselines.py dump/MMDDHHMMSS-repriced-comparison dump/MMDDHHMMSS-scheduled-baselines
uv run --no-sync python experiments/coloring/xag_shapes/passes.py
uv run --no-sync python experiments/coloring/xag_shapes/passes_r1.py
uv run --no-sync logique notebook run experiments/coloring/xag_shapes/xag_shapes.ipynb --offline
```

The detector notebook loads its companion module, `harness.py`, from its own folder.
