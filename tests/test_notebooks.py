"""Maintained notebook sources and isolated execution contracts."""

import ast
import json
from pathlib import Path
import pytest


def test_maintained_sources_are_unexecuted_and_parse():
    root = Path(__file__).resolve().parents[1]
    notebooks = list((root / "experiments").rglob("*.ipynb"))
    required = {
        "tutorials/graph_coloring.ipynb",
        "tutorials/boolean_workspace.ipynb",
        "tutorials/k3_illustrative_example.ipynb",
        "boolean/epfl_visual_study.ipynb",
        "coloring/saha_belletti_grover.ipynb",
        "boolean/borrowed_inputs_phase_oracle.ipynb",
        "boolean/int2float_conditional_workspace.ipynb",
        "coloring/xag_shapes/xag_shapes.ipynb",
        "coloring/logical_and_detector/logical_and_detector.ipynb",
    }
    assert required <= {
        path.relative_to(root / "experiments").as_posix() for path in notebooks
    }
    for path in notebooks:
        for cell in json.loads(path.read_text())["cells"]:
            if cell["cell_type"] == "code":
                assert cell["outputs"] == []
                assert cell["execution_count"] is None
                source = "".join(cell["source"])
                ast.parse(source)
                assert "sys.path.insert" not in source
                assert "build_native(" not in source


@pytest.mark.parametrize("explicit_output", [False, True])
def test_notebook_runner_keeps_source_and_records_failure(
    tmp_path, monkeypatch, explicit_output
):
    nbformat = pytest.importorskip("nbformat")
    pytest.importorskip("nbclient")
    from nbclient.exceptions import CellExecutionError
    from logique.benchmarks.notebooks import execute_notebook

    source = tmp_path / "example.ipynb"
    nbformat.write(
        nbformat.v4.new_notebook(
            cells=[nbformat.v4.new_code_cell("raise ValueError('expected failure')")]
        ),
        source,
    )
    original = source.read_bytes()
    monkeypatch.chdir(tmp_path)
    output = tmp_path / "run" if explicit_output else None
    with pytest.raises(CellExecutionError):
        execute_notebook(source, output=output, offline=True, workspace=tmp_path)
    if output is None:
        runs = list((tmp_path / "dump").iterdir())
        assert len(runs) == 1
        output = runs[0]
        assert output.name[:10].isdigit()
        assert output.name[10:] == "-example-notebook"
    assert source.read_bytes() == original
    manifest = json.loads((output / "run.json").read_text())
    assert manifest["status"] == "failed"
    assert manifest["run_id"] == output.name
    assert (output / "example_executed.ipynb").is_file()
