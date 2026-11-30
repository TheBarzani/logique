"""Shared synthesis entry point for coloring predicates and Boolean files."""

import hashlib
from pathlib import Path
import tempfile
import time
from logique.coloring import ColoringEncoding
from logique.benchmarks.provenance import environment
from logique.circuits.records import records_to_qiskit
from .native import METHODS, OPTIMIZATIONS, PASSES, run_native, run_optimizer
from .tweedledum import (
    _network_records,
    _reduce_multiplicative_complexity,
    _xag_records,
)
from .result import SynthesisResult


def synthesize(
    source: str | Path | ColoringEncoding,
    method: str = "xag",
    *,
    k: int = 4,
    outputs=None,
    outer_cut: int = 16,
    inner_cut: int = 4,
    executable=None,
    timeout: float = 180,
    mc_reduction: bool = False,
    optimization: str = "refactor",
    passes=None,
    optimizer=None,
) -> SynthesisResult:
    """Synthesize a raw computation; oracle wrappers explicitly restore workspace.

    ``timeout`` bounds the native bridge call in seconds. ``mc_reduction``
    first rewrites the source with tweedledum's multiplicative-complexity
    flow. ``passes`` then applies XAG optimizer passes in the given order
    (``native.PASSES``; ``optimizer`` names the executable), each result proved
    equivalent to its input by SAT. ``optimization`` is the bridge's own pass:
    ``refactor`` refactors the XAG for every method except ``aig_bennett``,
    and ``none`` maps the network as read for every method.
    """
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    if optimization not in OPTIMIZATIONS:
        raise ValueError(f"optimization must be one of {OPTIMIZATIONS}")
    passes = list(passes) if passes else []
    unknown = [name for name in passes if name not in PASSES]
    if unknown:
        raise ValueError(f"unknown passes {unknown}; choose from {PASSES}")
    if isinstance(source, ColoringEncoding):
        with tempfile.TemporaryDirectory(prefix="logique-coloring-") as directory:
            path = source.write_verilog(Path(directory) / "coloring.v")
            result = synthesize(
                path,
                method,
                k=k,
                outputs=outputs,
                outer_cut=outer_cut,
                inner_cut=inner_cut,
                executable=executable,
                timeout=timeout,
                mc_reduction=mc_reduction,
                optimization=optimization,
                passes=passes,
                optimizer=optimizer,
            )
        result.metadata.update(
            source="coloring predicate",
            coloring={
                "vertices": list(source.problem.vertices),
                "edges": list(source.problem.edges),
                "colors": source.problem.colors,
                "precolored": dict(source.problem.precolored),
                "bits_per_color": source.bits_per_color,
                "input_mapping": source.input_mapping,
            },
        )
        if len(result.metadata["input_qubits"]) != source.input_count:
            raise RuntimeError("Backend changed the declared coloring input order")
        return result
    if mc_reduction:
        start = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="logique-mc-") as directory:
            reduced = _reduce_multiplicative_complexity(
                source, Path(directory) / "reduced.v"
            )
            reduction_seconds = time.perf_counter() - start
            result = synthesize(
                reduced,
                method,
                k=k,
                outputs=outputs,
                outer_cut=outer_cut,
                inner_cut=inner_cut,
                executable=executable,
                timeout=timeout,
                optimization=optimization,
                passes=passes,
                optimizer=optimizer,
            )
        result.metadata.update(
            source=str(Path(source).resolve()),
            source_sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),
            mc_reduction_seconds=reduction_seconds,
        )
        result.metadata["parameters"]["mc_reduction"] = True
        return result
    if passes:
        start = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="logique-passes-") as directory:
            optimized = Path(directory) / "optimized.v"
            report = run_optimizer(
                source, optimized, passes, executable=optimizer, timeout=timeout
            )
            optimizer_seconds = time.perf_counter() - start
            result = synthesize(
                optimized,
                method,
                k=k,
                outputs=outputs,
                outer_cut=outer_cut,
                inner_cut=inner_cut,
                executable=executable,
                timeout=timeout,
                optimization=optimization,
            )
        result.metadata.update(
            source=str(Path(source).resolve()),
            source_sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),
            optimizer_seconds=optimizer_seconds,
            optimizer_steps=report["steps"],
            optimizer_equivalent=report["equivalent"],
        )
        result.metadata["parameters"]["passes"] = passes
        return result
    params = {"k": k} if method == "klut_bennett" else {}
    if method == "best_fit":
        params.update(outer_cut=outer_cut, inner_cut=inner_cut)
    if outputs is not None:
        params["outputs"] = list(outputs)
    if optimization != "refactor":
        params["optimization"] = optimization
    start = time.perf_counter()
    md = run_native(source, method, executable=executable, timeout=timeout, **params)
    if method == "xag":
        md["gates"], md["num_qubits"] = _xag_records(md["network"])
        n, m = len(md["network"]["inputs"]), len(md["network"]["outputs"])
        md.update(
            input_qubits=list(range(n)), output_qubits=list(range(n, n + m)), steps=[]
        )
    qc = records_to_qiskit(md["gates"], md["num_qubits"])
    md.update(
        parameters=params,
        seconds=time.perf_counter() - start,
        source=str(Path(source).resolve()),
        source_sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),
        versions=environment(),
    )
    return SynthesisResult(qc, md)


def synthesize_expression(
    expression: str, variable_order: list[str], *, executable=None
) -> SynthesisResult:
    """Preserve expression-tree construction and input order for specialized XAG.

    Compile directly with tweedledum's expression frontend. The native bridge
    exports the Boolean reference for verification; it does not rebuild the XAG
    that is passed to synthesis.
    """
    from tweedledum.bool_function_compiler.bool_function import BoolFunction
    from tweedledum.classical import write_verilog

    start = time.perf_counter()
    function = BoolFunction.from_expression(expression, variable_order)
    network = function.logic_network()
    with tempfile.TemporaryDirectory(prefix="logique-expression-") as directory:
        path = Path(directory) / "expression.v"
        write_verilog(network, str(path))
        md = run_native(path, "xag", executable=executable)
        source_verilog = path.read_text()
    md["gates"], md["num_qubits"] = _network_records(network)
    n, m = network.num_pis(), network.num_pos()
    md.update(
        input_qubits=list(range(n)),
        output_qubits=list(range(n, n + m)),
        steps=[],
        parameters={"variable_order": variable_order},
        seconds=time.perf_counter() - start,
        source="Boolean expression",
        expression=expression,
        source_sha256=hashlib.sha256(source_verilog.encode()).hexdigest(),
        source_verilog=source_verilog,
        versions=environment(),
    )
    return SynthesisResult(records_to_qiskit(md["gates"], md["num_qubits"]), md)
