"""XAG optimizer passes keep the predicate and are proved equivalent by SAT."""

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("qiskit")
pytest.importorskip("tweedledum")
from logique import ColoringProblem, encode_coloring
from logique.paths import native_executable, optimizer_executable
from logique.synthesis import synthesize
from logique.synthesis.native import PASSES, run_optimizer
from logique.verification import truth_outputs, validate
from logique.verification.classical import input_assignments

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def tools():
    try:
        native_executable()
        optimizer_executable()
    except FileNotFoundError:
        pytest.skip("Native executable or XAG optimizer not configured")


PROBLEMS = [
    ColoringProblem((1, 2, 3), ((1, 2), (2, 3), (1, 3)), 3),
    ColoringProblem((1, 2, 3), ((1, 2), (2, 3), (1, 3)), 3, {1: 0}),
    ColoringProblem((1, 2), ((1, 2),), 1),
    ColoringProblem((1,), ((1, 1),), 2),
    ColoringProblem((), (), 2),
]


@pytest.mark.parametrize("name", PASSES)
@pytest.mark.parametrize("problem", PROBLEMS)
def test_each_pass_keeps_the_predicate(problem, name):
    encoding = encode_coloring(problem, balanced=True)
    result = synthesize(encoding, "xag", passes=[name], optimization="none")
    assert result.metadata["optimizer_equivalent"] is True
    assert [s["pass"] for s in result.metadata["optimizer_steps"]] == ["input", name]
    # The bridge reads the optimized network; compare it and the circuit with
    # the independent graph predicate.
    assignments = input_assignments(encoding.input_count)
    actual = truth_outputs(result.metadata["source_network"], assignments)[0]
    expected = [
        problem.is_valid(encoding.decode(i)) for i in range(1 << encoding.input_count)
    ]
    np.testing.assert_array_equal(actual, expected)
    assert validate(result)["wrapped_restoration"]


def test_passes_reduce_ands_on_unused_color_codes(tmp_path):
    # Five colors on three bits leave three unused codes; their checks share
    # logic that 4-input rewriting and don't-care optimization find.
    vertices = tuple(range(1, 6))
    edges = tuple((u, v) for u in vertices for v in vertices if u < v)
    encoding = encode_coloring(ColoringProblem(vertices, edges, 5), balanced=True)
    source = encoding.write_verilog(tmp_path / "k5.v")
    for name in ("rewrite", "dc"):
        report = run_optimizer(source, tmp_path / f"{name}.v", [name])
        before, after = report["steps"][0], report["steps"][-1]
        assert report["equivalent"] is True
        assert after["and"] < before["and"]


def test_balancing_lowers_the_multiplicative_depth_of_a_chain(tmp_path):
    vertices = tuple(range(1, 6))
    edges = tuple((u, v) for u in vertices for v in vertices if u < v)
    encoding = encode_coloring(ColoringProblem(vertices, edges, 4))
    source = encoding.write_verilog(tmp_path / "chain.v")
    report = run_optimizer(source, tmp_path / "balanced.v", ["balance"])
    before, after = report["steps"][0], report["steps"][-1]
    assert after["and"] == before["and"]
    assert after["mult_depth"] < before["mult_depth"]


def test_optimized_study_profile_runs_the_script(tmp_path):
    import json
    from pathlib import Path

    from logique.benchmarks.study import SIZE_SCRIPT, run_study

    graph = Path(__file__).resolve().parents[1] / "datasets/graphs/discovery/K3.col"

    def study(profile):
        run = run_study(
            {
                "inputs": [str(graph)],
                "methods": ["xag"],
                "regimes": ["R1"],
                "optimization_profile": profile,
                "targets": ["logical"],
                "output": str(tmp_path / f"1130000000-{profile}"),
            }
        )
        (case,) = json.loads((run / "run.json").read_text())["cases"]
        assert case["validation"]["status"] == "exhaustive"
        return case["structure"]

    plain, optimized = study("refactor"), study("optimized")
    assert optimized["passes"] == list(SIZE_SCRIPT)
    assert optimized["optimizer_equivalent"] is True
    # K3 has one unused code per vertex; cut rewriting shares the range checks.
    assert optimized["AND"] < plain["AND"]


def test_reference_check_proves_and_disproves(tmp_path):
    # The same triangle with and without the unused-code check: the complete
    # predicate is its own reference, and dropping the range checks is caught.
    triangle = ColoringProblem((1, 2, 3), ((1, 2), (2, 3), (1, 3)), 3)
    complete = encode_coloring(triangle).write_verilog(tmp_path / "complete.v")
    padded = ColoringProblem((1, 2, 3), triangle.edges, 4)
    edges_only = encode_coloring(padded).write_verilog(tmp_path / "edges.v")
    same = run_optimizer(complete, tmp_path / "a.v", ["rewrite"], reference=complete)
    assert same["reference_equivalent"] is True
    different = run_optimizer(edges_only, tmp_path / "b.v", [], reference=complete)
    assert different["reference_equivalent"] is False
    assert "reference_equivalent" not in run_optimizer(complete, tmp_path / "c.v", [])


def test_unknown_passes_are_rejected(tmp_path):
    encoding = encode_coloring(ColoringProblem((1, 2), ((1, 2),), 2))
    with pytest.raises(ValueError, match="unknown passes"):
        synthesize(encoding, passes=["balancing"])
    with pytest.raises(ValueError, match="unknown passes"):
        run_optimizer(tmp_path / "x.v", tmp_path / "y.v", ["sweep"])
