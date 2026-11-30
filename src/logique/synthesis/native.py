"""Explicit build and JSON process boundary for the pinned native bridge."""

import json
from pathlib import Path
import subprocess
from logique.paths import native_executable, optimizer_executable

REFERENCE_REVISION = "4c6f766cd0ffc62d37ab45edfe80c9f1eae44764"
METHODS = (
    "xag",
    "aig_bennett",
    "xag_bennett",
    "klut_bennett",
    "best_fit",
    "xag_lowt",
    "xag_fast_lowt",
    "xag_lowdepth",
    "xag_eager",
)
OPTIMIZATIONS = ("refactor", "none")
# Passes of the XAG optimizer (external/native/xag_optimizer), applied in the
# order given before the bridge maps the network.
PASSES = (
    "refactor",  # bidecomposition refactoring, as in the bridge
    "rewrite",  # 4-input cut rewriting that keeps AND-reducing replacements
    "resub",  # resubstitution minimizing the AND count, with don't cares
    "dc",  # satisfiability don't cares and constant-fanin AND removal
    "fraig",  # SAT sweeping (functional reduction)
    "balance",  # AND/XOR tree balancing for logic depth
    "depth",  # algebraic rewriting for multiplicative depth
    "linear",  # Paar resynthesis of the XOR layers between AND gates
    "window",  # multi-output window rewriting until no gain
)


def build_native(
    source: str | Path, *, build: str | Path | None = None, jobs: int = 2
) -> Path:
    """Build explicitly using local C++ sources or the pinned download fallback."""
    source = Path(source).resolve()
    build = Path(build).resolve() if build else source / "build"
    if jobs < 1:
        raise ValueError("jobs must be positive")
    subprocess.run(
        ["cmake", "-S", str(source), "-B", str(build), "-DCMAKE_BUILD_TYPE=Release"],
        check=True,
    )
    subprocess.run(["cmake", "--build", str(build), "-j", str(jobs)], check=True)
    name = "xag_optimizer" if source.name == "xag_optimizer" else "boolean_synthesis"
    return build / name


def run_native(
    path: str | Path,
    method: str,
    *,
    executable=None,
    timeout: float = 180,
    **parameters,
) -> dict:
    """Read one response; surface native diagnostics without losing context."""
    request = {"path": str(Path(path).resolve()), "method": method, **parameters}
    proc = subprocess.run(
        [str(native_executable(executable))],
        input=json.dumps(request),
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    if proc.returncode:
        raise RuntimeError(f"Native synthesis failed ({method}): {proc.stderr.strip()}")
    try:
        response = json.loads(proc.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError("Native synthesis returned invalid JSON") from error
    if not isinstance(response, dict) or "network" not in response:
        raise RuntimeError("Native synthesis returned an invalid response")
    return response


def run_optimizer(
    path: str | Path,
    output: str | Path,
    passes,
    *,
    executable=None,
    timeout: float = 600,
    reference: str | Path | None = None,
) -> dict:
    """Apply XAG passes to structural Verilog and prove the result equivalent.

    The response lists the AND and XOR counts, logic depth and multiplicative
    depth after each pass; ``equivalent`` is the SAT verdict (``None`` when the
    solver gave up), and a disproved equivalence is an error. With
    ``reference``, the result is also compared by SAT with that network (same
    inputs and outputs) and ``reference_equivalent`` reports the verdict
    without raising, so a rewritten predicate can be proved against another.
    """
    passes = list(passes)
    unknown = [name for name in passes if name not in PASSES]
    if unknown:
        raise ValueError(f"unknown passes {unknown}; choose from {PASSES}")
    request = {
        "path": str(Path(path).resolve()),
        "output": str(Path(output).resolve()),
        "passes": passes,
    }
    if reference is not None:
        request["reference"] = str(Path(reference).resolve())
    proc = subprocess.run(
        [str(optimizer_executable(executable))],
        input=json.dumps(request),
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    if proc.returncode:
        raise RuntimeError(f"XAG optimization failed: {proc.stderr.strip()}")
    try:
        response = json.loads(proc.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError("XAG optimizer returned invalid JSON") from error
    if not isinstance(response, dict) or "steps" not in response:
        raise RuntimeError("XAG optimizer returned an invalid response")
    return response
