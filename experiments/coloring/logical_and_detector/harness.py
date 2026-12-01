"""Independent checks of the logical-AND detector (src/logique/benchmarks/logical_and.py).

Three tools, none of which reuses the detector's own reasoning to reach its verdict:

* ``classify`` re-runs the detector's decision with labels, recording *why* each pair was accepted, and asserts that
  it reproduces the library's pairs exactly.
* ``check_pairs`` is an exhaustive classical checker. Circuits made of X-type gates (X, CX, Toffoli, relative-phase
  Toffoli, doubly controlled Rx(±π)), SWAP and diagonal gates map every basis state to one basis state times a phase,
  so a pair is valid exactly when, on every input pattern,
    (1) the target holds a constant c before the compute,
    (2) it holds c ⊕ AND(controls) just before the uncompute, and
    (3) the phases the two original gates attach to the pattern multiply to 1, because the rewrite replaces both by
        phase-free gates.
  It also checks that every declared clean wire ends in |0⟩. Wires written by a non-classical gate before a pair's
  window are treated as free (an over-approximation, so a pass is still a proof).
* ``verify_branches`` runs the library's dynamic circuit on a dense random input and follows *both* outcomes of every
  mid-circuit measurement exactly (statevector projection). It checks that the two branches agree after their
  correction and that the end state equals the original circuit's.
"""

from bisect import bisect_right
from dataclasses import replace
from pathlib import Path
import math

import numpy as np
from qiskit.circuit import ControlledGate
from qiskit.quantum_info import Operator, Statevector

from logique.benchmarks import logical_and as LA

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents] if (p / "pyproject.toml").exists())


# ---------------------------------------------------------------- the study's components


def components(graph, method, regime, policy):
    """Oracle and diffusion exactly as the study prices them, with the clean wires it passes."""
    from logique.benchmarks.costs import decompose_mcx, paired_relative_phase_toffolis
    from logique.benchmarks.study import expand_oracle
    from logique.circuits.search import baseline_instance, logique_instance
    from logique.coloring.dimacs import read_dimacs

    problem = replace(read_dimacs(ROOT / "datasets/graphs/discovery" / f"{graph}.col"), precolored={})
    if method.startswith("sb_"):
        instance = baseline_instance(problem, method[3:], regime)
    else:
        instance = logique_instance(problem, method, regime)
    oracle, _ = expand_oracle(instance, policy, relative_phase=True)
    restoring = "clean_tree" if policy == "throwaway_tree" else policy
    diffusion, _ = decompose_mcx(instance.diffusion, restoring, clean_wires=instance.clean)
    oracle = paired_relative_phase_toffolis(oracle)
    diffusion = paired_relative_phase_toffolis(diffusion)
    width = instance.oracle.num_qubits
    total = max(oracle.num_qubits, diffusion.num_qubits)
    clean = [*instance.clean, *range(width, total)]
    return {"oracle": oracle, "diffusion": diffusion}, clean, instance


# ---------------------------------------------------------------- the detector's decision, labelled


def classify(circuit, clean_wires=(), restored_wires=None):
    """Re-run the detector's final decision and record the evidence behind each accepted pair.

    Evidence, strongest first:
      unchanged    the controls are not written between compute and uncompute (structural);
      last-write   the uncompute is the target's last write and the caller guarantees the target ends in |0⟩;
      simulated    the two ANDs were found equal by simulation (exhaustive or sampled, see the returned ``check``);
      held at 0/1  a target that is not known clean holds a constant shown by simulation.
    """
    pairs_lib, check, flipped_lib = LA._analyse(circuit, clean_wires, restored_wires)
    index = {q: circuit.find_bit(q).index for q in circuit.qubits}
    clean = {index[q] if not isinstance(q, int) else q for q in clean_wires}
    restored = set(clean) if restored_wires is None else {
        index[q] if not isinstance(q, int) else q for q in restored_wires
    }
    writes = {}
    for k, inst in enumerate(circuit.data):
        for q in LA._written(circuit, inst):
            writes.setdefault(q, []).append(k)

    def next_write(q, k):
        positions = writes.get(q, [])
        found = bisect_right(positions, k)
        return positions[found] if found < len(positions) else None

    def unchanged(q, start, stop):
        positions = writes.get(q, [])
        return bisect_right(positions, start) == bisect_right(positions, stop - 1)

    candidates, loose = {}, set()
    for k, inst in enumerate(circuit.data):
        gate = LA._and_gate(circuit, inst)
        if gate is None:
            continue
        j = next_write(gate[1], k)
        if j is not None and LA._and_gate(circuit, circuit.data[j]) == gate:
            candidates[k] = j
            continue
        later = writes.get(gate[1], [])
        for j in later[bisect_right(later, k):]:
            if LA._and_gate(circuit, circuit.data[j]) == gate:
                candidates[k] = j
                loose.add(k)
                break
    simulated, restored_targets, _ = LA._simulate(circuit, set(clean), candidates)
    pairs, flipped, evidence, uncomputes = {}, set(), {}, {}
    for k, inst in enumerate(circuit.data):
        gate = LA._and_gate(circuit, inst)
        if k in uncomputes:
            if not uncomputes[k]:
                clean.add(gate[1])
            continue
        if k in candidates and candidates[k] not in uncomputes:
            j = candidates[k]
            kept_structurally = all(unchanged(q, k, j) for q, _ in gate[0])
            controls_kept = kept_structurally or k in simulated
            last_write = writes[gate[1]][-1] == j and gate[1] in restored
            structural = k not in loose and gate[1] in clean and (controls_kept or last_write)
            confirmed = k in restored_targets and controls_kept
            if structural or confirmed:
                pairs[k] = j
                held_at_one = not structural and restored_targets[k] == 1
                uncomputes[j] = held_at_one
                if held_at_one:
                    flipped.add(k)
                if structural and kept_structurally:
                    evidence[k] = "unchanged"
                elif structural and last_write:
                    evidence[k] = "last-write"
                elif structural:
                    evidence[k] = "simulated"
                else:
                    evidence[k] = "held at 1" if held_at_one else "held at 0"
                clean.discard(gate[1])
                continue
        clean.difference_update(LA._written(circuit, inst))
    assert pairs == pairs_lib and flipped == flipped_lib, "classify diverged from the library"
    return pairs, flipped, evidence, check


# ---------------------------------------------------------------- exhaustive classical checker


def phase_table(operation):
    """For a monomial 3-qubit gate G: phase[in] with G|in> = phase |out>; index = q0 + 2 q1 + 4 q2."""
    matrix = Operator(operation).data
    table = np.zeros(8, dtype=complex)
    for column in range(8):
        row = int(np.argmax(np.abs(matrix[:, column])))
        assert np.isclose(abs(matrix[row, column]), 1), "not a monomial gate"
        table[column] = matrix[row, column]
    return table


def action(circuit, inst):
    """('x', [(wire, polarity)], target) | ('swap', a, b) | ('diag',) | ('reset', w) | None (non-classical)."""
    op = inst.operation
    wires = [circuit.find_bit(q).index for q in inst.qubits]
    name = op.name
    if name in ("barrier", "delay"):
        return ("diag",)
    if name in ("rccx", "rccx_dg"):
        return ("x", [(wires[0], True), (wires[1], True)], wires[2])
    if name == "x":
        return ("x", [], wires[0])
    if name == "swap":
        return ("swap", wires[0], wires[1])
    if name == "reset":
        return ("reset", wires[0])
    if isinstance(op, ControlledGate):
        base = op.base_gate
        n = op.num_ctrl_qubits
        polarity = [bool((op.ctrl_state >> i) & 1) for i in range(n)]
        if base.name == "x" or (
            base.name == "rx" and math.isclose(abs(float(base.params[0])), math.pi, abs_tol=1e-12)
        ):
            return ("x", list(zip(wires[:n], polarity)), wires[n])
        if base.name in LA._DIAGONAL:
            return ("diag",)
        return None
    if name.split("_o")[0] in LA._DIAGONAL:
        return ("diag",)
    return None


def _status_at(circuit, actions, clean, start):
    """Each wire's value at gate ``start``: 0, 1, or 'var' (depends on the input or on a non-classical gate)."""
    status = {q: 0 if q in clean else "var" for q in range(circuit.num_qubits)}
    for k, a in enumerate(actions[:start]):
        if a is None:
            for q in LA._written(circuit, circuit.data[k]):
                status[q] = "var"
        elif a[0] == "x":
            controls, t = a[1], a[2]
            if any(status[c] == "var" for c, _ in controls):
                status[t] = "var"
            elif all(status[c] == int(p) for c, p in controls) and status[t] != "var":
                status[t] ^= 1
        elif a[0] == "swap":
            status[a[1]], status[a[2]] = status[a[2]], status[a[1]]
        elif a[0] == "reset":
            status[a[1]] = 0
    return status


def check_pairs(circuit, clean_wires, pairs, flipped=(), *, max_free=24, ground_truth=False):
    """Exhaustively check every accepted pair; with ``ground_truth``, also look for valid pairs that were missed.

    A missed pair is an AND gate, used by no accepted pair, whose next identical AND on the same target satisfies
    the three conditions.

    The simulation starts just after the last non-classical gate before the pair's compute, with every wire that is
    not a known constant there taken as a free variable (an over-approximation of the reachable states, so a pass is
    a proof). Non-classical gates inside the pair make the wires they write unknown, as in the detector; a pair that
    reads an unknown wire is reported as not checkable. Pairs with the same starting point share one simulation.
    """
    n = circuit.num_qubits
    clean = {q for q in clean_wires if q < n}
    data = circuit.data
    actions = [action(circuit, inst) for inst in data]
    nonclassical = [k for k, a in enumerate(actions) if a is None]

    def start_of(k):
        before = [p for p in nonclassical if p < k]
        return before[-1] + 1 if before else 0

    watch_all = dict(pairs)
    if ground_truth:
        used = set(pairs) | set(pairs.values())
        for k, inst in enumerate(data):
            gate = LA._and_gate(circuit, inst)
            if k in used or gate is None:
                continue
            for j in range(k + 1, len(data)):
                if j not in used and LA._and_gate(circuit, data[j]) == gate:
                    watch_all[k] = j
                    break
    # Round 1: one simulation from gate 0 (it also checks that the clean wires end in |0>), with unknown wires
    # propagated. Round 2: pairs that read an unknown wire, or that round 1 could not enumerate, restart just after
    # the last non-classical gate before their compute.
    results, missed, free_counts, restoration = {}, {}, {}, None
    queue = [(0, dict(watch_all))]
    restarted = False
    while True:
        if not queue:
            if restarted:
                break
            restarted = True
            undecided = {}
            for k, j in watch_all.items():
                record = results.get(k) or missed.get(k)
                if record is None or record["status"].startswith(("not checkable", "too many")):
                    if start_of(k) > 0:
                        undecided.setdefault(start_of(k), {})[k] = j
            for s, group in sorted(undecided.items()):
                for k in group:
                    results.pop(k, None)
                    missed.pop(k, None)
                queue.append((s, group))
            if not queue:
                break
        start, watch = queue.pop(0)
        stop = max(watch.values(), default=start)
        status = _status_at(circuit, actions, clean, start)
        free = [q for q in range(n) if status[q] == "var"]
        free_counts[start] = len(free)
        if len(free) > max_free:
            for k, j in watch.items():
                if k in pairs:
                    results[k] = {"j": j, "status": f"too many free wires ({len(free)})"}
            continue
        count = 1 << len(free)
        size = max(count, 8)
        values = {}
        for position, q in enumerate(free):
            values[q] = np.packbits(((np.arange(size) >> position) & 1).astype(bool))
        for q in range(n):
            if q not in values:
                values[q] = np.full(size // 8, 255 if status[q] == 1 else 0, dtype=np.uint8)
        closing = {}
        for k, j in watch.items():
            closing.setdefault(j, []).append(k)
        stored = {}
        last = len(data) - 1 if start == 0 else stop
        for g in range(start, last + 1):
            a = actions[g]
            if g in watch or g in closing:
                controls, t = a[1], a[2]
                snapshot = ([values[c] for c, _ in controls] + [values[t]], phase_table(data[g].operation), controls)
                for k in closing.get(g, []):
                    if k not in stored:
                        continue
                    (pk_bits, pk, _), (pj_bits, pj, cj) = stored.pop(k), snapshot
                    if any(v is None for v in pk_bits + pj_bits):
                        record = {"j": watch[k], "status": "not checkable (reads a wire after a non-classical gate)"}
                    else:
                        bk = [np.unpackbits(v)[:count] for v in pk_bits]
                        bj = [np.unpackbits(v)[:count] for v in pj_bits]
                        c = int(bk[2][0])
                        constant = bool(np.all(bk[2] == c))
                        and_j = np.ones(count, dtype=np.uint8)
                        for (_, pol), bit in zip(cj, bj[:2]):
                            and_j &= bit if pol else 1 - bit
                        values_ok = constant and bool(np.all(bj[2] == (c ^ and_j)))
                        phase_ok = bool(np.allclose(pk[bk[0] + 2 * bk[1] + 4 * bk[2]] * pj[bj[0] + 2 * bj[1] + 4 * bj[2]], 1))
                        record = {
                            "j": watch[k],
                            "constant before": c if constant else None,
                            "controls equal as values": bool(np.array_equal(bk[0], bj[0]) and np.array_equal(bk[1], bj[1])),
                            "values ok": values_ok,
                            "phase ok": phase_ok,
                            "status": "valid" if values_ok and phase_ok else "INVALID",
                            "free wires": len(free),
                        }
                    if k in pairs:
                        results[k] = record
                    else:
                        missed[k] = record
                if g in watch:
                    stored[g] = snapshot
            if a is None:
                for q in LA._written(circuit, data[g]):
                    values[q] = None
                continue
            if a[0] == "diag":
                continue
            if a[0] == "swap":
                values[a[1]], values[a[2]] = values[a[2]], values[a[1]]
                continue
            if a[0] == "reset":
                values[a[1]] = np.zeros(size // 8, dtype=np.uint8)
                continue
            flip = np.full(size // 8, 255, dtype=np.uint8)
            for wire, pol in a[1]:
                flip = None if flip is None or values[wire] is None else flip & (values[wire] if pol else ~values[wire])
            values[a[2]] = None if flip is None or values[a[2]] is None else values[a[2]] ^ flip
        if start == 0 and not restarted:
            known = [q for q in clean if values[q] is not None]
            restored = all(not np.unpackbits(values[q])[:count].any() for q in known)
            # True or False when every clean wire's final value is known; None when some is not.
            restoration = restored if len(known) == len(clean) else (False if not restored else None)
    return {
        "pairs": results,
        "missed valid": {k: r for k, r in missed.items() if r["status"] == "valid"},
        "free": free_counts,
        "clean restored": restoration,
    }


def summarize(check):
    statuses = [r["status"] for r in check["pairs"].values()]
    return {
        "checked": sum(s in ("valid", "INVALID") for s in statuses),
        "valid": statuses.count("valid"),
        "INVALID": statuses.count("INVALID"),
        "not checkable": sum(s not in ("valid", "INVALID") for s in statuses),
        "missed valid": len(check["missed valid"]),
        "free wires": max(check["free"].values(), default=0),
        "clean restored": check["clean restored"],
    }


# ---------------------------------------------------------------- exact branch-by-branch simulation


def dense_input(n, clean, seed=7):
    """A dense random state on the non-clean wires and |0⟩ on the clean ones."""
    rng = np.random.default_rng(seed)
    free = [q for q in range(n) if q not in clean]
    amplitudes = rng.normal(size=1 << len(free)) + 1j * rng.normal(size=1 << len(free))
    amplitudes /= np.linalg.norm(amplitudes)
    full = np.zeros(1 << n, dtype=complex)
    idx = np.zeros(1 << len(free), dtype=np.int64)
    for position, q in enumerate(free):
        idx |= ((np.arange(1 << len(free)) >> position) & 1) << q
    full[idx] = amplitudes
    return Statevector(full)


def _project(state, qubit, outcome):
    data = state.data.copy()
    keep = ((np.arange(len(data)) >> qubit) & 1) == outcome
    data[~keep] = 0
    p = float(np.vdot(data, data).real)
    return (Statevector(data / math.sqrt(p)) if p > 1e-14 else None), p


def verify_branches(original, dynamic, clean, seed=7):
    """Follow both outcomes of every measurement of ``dynamic`` exactly and compare with ``original``.

    Each measurement is followed by its correction block; after it, the two branches must be the same state (so
    every combination of outcomes gives the same result), and the final state must equal the unitary circuit's.
    """
    n = original.num_qubits
    clean = {q for q in clean if q < n}
    start = dense_input(n, clean, seed)
    expected = start.evolve(original)
    state = start
    pending = None
    measurements = branches = 0
    worst = 0.0
    for inst in dynamic.data:
        name = inst.operation.name
        qargs = [dynamic.find_bit(q).index for q in inst.qubits]
        if name == "measure":
            outcomes = {}
            for m in (0, 1):
                projected, _ = _project(state, qargs[0], m)
                if projected is not None:
                    outcomes[m] = projected
            pending = outcomes
            measurements += 1
            continue
        if name == "if_else":
            body = inst.operation.blocks[0]
            done = []
            for m, branch in pending.items():
                if m == 1:
                    for sub in body.data:
                        branch = branch.evolve(
                            sub.operation, qargs=[qargs[body.find_bit(q).index] for q in sub.qubits]
                        )
                done.append(branch)
                branches += 1
            for other in done[1:]:
                worst = max(worst, 1 - abs(np.vdot(done[0].data, other.data)) ** 2)
            state = done[0]
            pending = None
            continue
        state = state.evolve(inst.operation, qargs=qargs)
    fidelity = abs(np.vdot(expected.data, state.data)) ** 2
    return {
        "measurements": measurements,
        "branches followed": branches,
        "worst disagreement between branches": float(worst),
        "fidelity with the unitary circuit": float(fidelity),
        "ok": worst < 1e-9 and fidelity > 1 - 1e-9,
    }


# ---------------------------------------------------------------- building once, expanding per policy


def build_instance(graph, method, regime):
    from logique.circuits.search import baseline_instance, logique_instance
    from logique.coloring.dimacs import read_dimacs

    problem = replace(read_dimacs(ROOT / "datasets/graphs/discovery" / f"{graph}.col"), precolored={})
    if method.startswith("sb_"):
        return baseline_instance(problem, method[3:], regime)
    return logique_instance(problem, method, regime)


def expand(instance, policy):
    """The study's oracle and diffusion for one MCX policy, and the clean wires it passes to the detector."""
    from logique.benchmarks.costs import decompose_mcx, paired_relative_phase_toffolis
    from logique.benchmarks.study import expand_oracle

    oracle, _ = expand_oracle(instance, policy, relative_phase=True)
    restoring = "clean_tree" if policy == "throwaway_tree" else policy
    diffusion, _ = decompose_mcx(instance.diffusion, restoring, clean_wires=instance.clean)
    oracle = paired_relative_phase_toffolis(oracle)
    diffusion = paired_relative_phase_toffolis(diffusion)
    width = instance.oracle.num_qubits
    total = max(oracle.num_qubits, diffusion.num_qubits)
    return {"oracle": oracle, "diffusion": diffusion}, [*instance.clean, *range(width, total)]


# ---------------------------------------------------------------- drawing a pair timeline

EVIDENCE_COLORS = {
    "unchanged": "#2a9d8f",
    "last-write": "#264653",
    "simulated": "#e9c46a",
    "held at 0": "#f4a261",
    "held at 1": "#e76f51",
}


def timeline(ax, circuit, pairs, evidence, *, labels=None, title=""):
    """Wires as rows, gates as columns; each accepted pair is an arc from compute to uncompute on its target."""
    n = circuit.num_qubits
    labels = labels or {q: f"q{q}" for q in range(n)}
    for q in range(n):
        ax.plot([-0.5, len(circuit.data) - 0.5], [q, q], color="#d1d5db", lw=1, zorder=0)
    for k, inst in enumerate(circuit.data):
        wires = [circuit.find_bit(x).index for x in inst.qubits]
        gate = LA._and_gate(circuit, inst)
        name = inst.operation.name
        if gate is not None:
            controls, target = gate
            ax.plot([k, k], [min(wires), max(wires)], color="#1f2937", lw=1, zorder=2)
            for c, pol in controls:
                ax.scatter(k, c, s=36, color="#1f2937" if pol else "white", edgecolor="#1f2937", zorder=3)
            ax.scatter(k, target, s=120, marker="s", color="#cbd5e1", edgecolor="#1f2937", zorder=3)
        elif len(wires) > 1:
            ax.plot([k, k], [min(wires), max(wires)], color="#6b7280", lw=1, zorder=2)
            for w in wires:
                ax.scatter(k, w, s=25, color="#6b7280", zorder=3)
        else:
            ax.text(k, wires[0], name.upper()[:2], ha="center", va="center", fontsize=7,
                    bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="#6b7280"), zorder=3)
    for k, j in pairs.items():
        target = LA._and_gate(circuit, circuit.data[k])[1]
        color = EVIDENCE_COLORS.get(evidence.get(k, ""), "#6b7280")
        xs = np.linspace(k, j, 40)
        ys = target - 0.45 * np.sin(np.linspace(0, math.pi, 40))
        ax.plot(xs, ys, color=color, lw=2.5, zorder=4)
        ax.text((k + j) / 2, target - 0.55, evidence.get(k, ""), ha="center", va="bottom", fontsize=8, color=color)
    ax.set_yticks(range(n), [labels[q] for q in range(n)])
    ax.set_xticks(range(len(circuit.data)))
    ax.set_xlabel("gate index")
    ax.set_ylim(n - 0.5, -1.2)
    ax.set_title(title, fontsize=10)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)


# ---------------------------------------------------------------- adversarial circuits


def same_sign_ccrx():
    """ccrx(+pi) twice: (-iX)(-iX) = -1 on the AND branch, a CZ that the rewrite would drop."""
    from qiskit import QuantumCircuit
    from qiskit.circuit.library import RXGate

    qc = QuantumCircuit(3)
    qc.append(RXGate(math.pi).control(2), [0, 1, 2])
    qc.append(RXGate(math.pi).control(2), [0, 1, 2])
    return qc, [2]


def toffoli_then_ccrx():
    """An exact Toffoli 'uncomputed' by ccrx(-pi): a phase +i on the AND branch survives."""
    from qiskit import QuantumCircuit
    from qiskit.circuit.library import RXGate

    qc = QuantumCircuit(3)
    qc.ccx(0, 1, 2)
    qc.append(RXGate(-math.pi).control(2), [0, 1, 2])
    return qc, [2]


def held_at_one_swap():
    """A target held at 1, a relative-phase Toffoli, the controls swapped, its inverse, the swap undone.

    The AND is symmetric, so the detector's simulation sees equal ANDs; but the relative phase of RCCX on a target
    holding 1 depends on each control separately (-1 on |a=1, b=0, t=1>).
    """
    from qiskit import QuantumCircuit
    from qiskit.circuit.library import RCCXGate

    qc = QuantumCircuit(3)
    qc.x(2)
    qc.append(RCCXGate(), [0, 1, 2])
    qc.swap(0, 1)
    qc.append(RCCXGate().inverse(), [0, 1, 2])
    qc.swap(0, 1)
    qc.x(2)
    return qc, [2]


def rare_mismatch(m=15):
    """A pair whose AND changes only when b = 1 and all m wires x are 1 (2 of 2^(m+2) inputs).

    Free wires a, b, x_1..x_m (m + 2 > 16, so the detector samples). A Toffoli chain computes r = AND(x) into clean
    helpers; a is flipped by r between compute and uncompute and flipped back after. A final Toffoli clears the
    residue b·r, so every declared clean wire truly ends in |0⟩: the caller's guarantee holds.
    """
    from qiskit import QuantumCircuit

    a, b = 0, 1
    xs = list(range(2, m + 2))
    t = m + 2
    hs = list(range(m + 3, m + 3 + m - 1))
    qc = QuantumCircuit(m + 3 + m - 1)
    qc.ccx(a, b, t)
    chain = [(xs[0], xs[1], hs[0])]
    qc.ccx(*chain[0])
    for i in range(2, m):
        chain.append((hs[i - 2], xs[i], hs[i - 1]))
        qc.ccx(*chain[-1])
    r = hs[m - 2]
    qc.cx(r, a)
    qc.ccx(a, b, t)
    qc.cx(r, a)
    qc.ccx(b, r, t)
    for gate in reversed(chain):
        qc.ccx(*gate)
    return qc, [t, *hs], {"a": a, "b": b, "x": xs, "t": t}


def controls_through_hadamards():
    """A valid pair the detector misses: a control passes through H·H (identity) and the target is reused later."""
    from qiskit import QuantumCircuit

    qc = QuantumCircuit(5)
    qc.ccx(0, 1, 4)
    qc.h(0)
    qc.h(0)
    qc.ccx(0, 1, 4)
    qc.ccx(2, 3, 4)
    qc.z(4)
    qc.ccx(2, 3, 4)
    return qc, [4]


# ---------------------------------------------------------------- prototype of the proposed fixes


def pair_phase_ok(circuit, k, j, c, same_controls):
    """F1: the two gates' phases cancel on every state the pair can meet (target c before the compute).

    With ``same_controls`` the controls hold the same values at both gates; otherwise only their AND is known to be
    equal, so every pair of control patterns with equal AND must cancel.
    """
    gk, gj = LA._and_gate(circuit, circuit.data[k]), LA._and_gate(circuit, circuit.data[j])
    pk, pj = phase_table(circuit.data[k].operation), phase_table(circuit.data[j].operation)
    order_k = [circuit.find_bit(q).index for q in circuit.data[k].qubits][:2]
    order_j = [circuit.find_bit(q).index for q in circuit.data[j].qubits][:2]
    pol_k, pol_j = dict(gk[0]), dict(gj[0])
    for a in (0, 1):
        for b in (0, 1):
            vk = {order_k[0]: a, order_k[1]: b}
            and_k = all(vk[w] == int(pol_k[w]) for w in order_k)
            for a2 in (0, 1):
                for b2 in (0, 1):
                    vj = {order_j[0]: a2, order_j[1]: b2}
                    if same_controls and vj != vk:
                        continue
                    if all(vj[w] == int(pol_j[w]) for w in order_j) != and_k:
                        continue
                    phase = pk[a + 2 * b + 4 * c] * pj[a2 + 2 * b2 + 4 * (c ^ int(and_k))]
                    if not np.isclose(phase, 1):
                        return False
    return True


def controls_unchanged(circuit, k, j):
    """True when no gate between k and j writes a control of gate k."""
    controls = [q for q, _ in LA._and_gate(circuit, circuit.data[k])[0]]
    for inst in circuit.data[k + 1 : j]:
        if set(controls) & LA._written(circuit, inst):
            return False
    return True


def fixed_pairs(circuit, clean_wires, *, max_free=24):
    """Library pairs filtered by the proposed rules.

    F1  The phases of the two gates must cancel. When the controls are untouched in between, the same control values
        are checked; otherwise any control patterns with equal AND, unless the simulation shows the controls equal as
        values (the fixed detector would compare control arrays instead of AND arrays).
    F2  A pair whose evidence is simulation needs exhaustive evidence: it is re-checked exhaustively when the free
        wires number at most ``max_free`` and dropped otherwise.
    Returns (kept, dropped with reasons).
    """
    pairs, flipped, evidence, check = classify(circuit, clean_wires)
    kept, dropped = {}, {}
    exhaustive = check == "exhaustive"
    recheck = {}

    def rechecked(k):
        if not recheck:
            recheck.update(check_pairs(circuit, clean_wires, pairs, flipped, max_free=max_free)["pairs"])
        return recheck.get(k, {})

    for k, j in pairs.items():
        c = 1 if k in flipped else 0
        same = controls_unchanged(circuit, k, j)
        if not pair_phase_ok(circuit, k, j, c, same_controls=same):
            equal_values = rechecked(k).get("controls equal as values")
            if not (equal_values and pair_phase_ok(circuit, k, j, c, same_controls=True)):
                dropped[k] = "F1: phases do not cancel"
                continue
        if evidence[k] in ("unchanged", "last-write") or exhaustive:
            kept[k] = j
            continue
        status = rechecked(k).get("status")
        if status == "valid":
            kept[k] = j
        else:
            dropped[k] = "F2: sampled evidence " + ("refuted" if status == "INVALID" else "not provable")
    return kept, dropped
