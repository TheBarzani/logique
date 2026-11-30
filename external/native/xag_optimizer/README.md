# XAG optimizer

This C++17 executable applies logic-network optimization passes to a
structural Verilog XAG, proves the result equivalent to its input with a SAT
miter, and writes structural Verilog that the synthesis bridge then maps. It
builds against the pinned `external/mockturtle/` submodule, which is newer than
the copy vendored inside Caterpillar and provides passes that copy lacks
(balancing, SAT sweeping, window rewriting, resubstitution with don't cares).
The two executables exchange Verilog, so their mockturtle versions never meet.

```bash
git submodule update --init external/mockturtle
uv run --no-sync logique native build --source external/native/xag_optimizer
export LOGIQUE_OPTIMIZER_EXECUTABLE="$PWD/external/native/xag_optimizer/build/xag_optimizer"
```

One JSON request on stdin, `{"path": "in.v", "output": "out.v", "passes": [...]}`,
returns the AND count, XOR count, logic depth and multiplicative depth after each
pass, the SAT verdict and the time spent. A disproved equivalence is an error.
An optional `"reference": "other.v"` (same inputs and outputs) also compares the
result with that network by SAT and reports `reference_equivalent` (true, false,
or null when the solver gives up) without raising; this proves a rewritten
predicate equal to another, for example the triangle cover to the library's.

| Pass | What it does |
|---|---|
| `refactor` | Bidecomposition refactoring of fanout-free cones, as in the bridge |
| `rewrite` | 4-input cut rewriting from the complete XAG NPN database, keeping replacements that lower the AND count |
| `resub` | Resubstitution that minimizes the AND count, with don't cares in windows |
| `dc` | Satisfiability don't cares turn AND gates into XNOR gates; constant-fanin AND gates are removed |
| `fraig` | SAT sweeping: nodes proved equivalent are merged |
| `balance` | Rebalancing of associative AND and XOR chains to minimize logic levels |
| `depth` | Algebraic depth rewriting with AND gates as the only levels (multiplicative depth) |
| `linear` | Paar's heuristic on the XOR layers between AND gates; constants become output complements because the pinned Paar rejects complemented edges |
| `window` | Multi-output window rewriting, repeated until the size stops improving |

The minimum-multiplicative-complexity database rewriting is not offered here,
because mockturtle's `xag_minmc` reads an external database file; tweedledum's
flow (`synthesize(..., mc_reduction=True)`) provides that rewriting instead.
