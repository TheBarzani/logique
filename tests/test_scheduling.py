"""Reordering commuting gates keeps the unitary and never deepens the circuit."""

import random

import pytest

pytest.importorskip("qiskit")

from qiskit import QuantumCircuit  # noqa: E402
from qiskit.quantum_info import Operator  # noqa: E402

from logique.benchmarks import costs  # noqa: E402
from logique.benchmarks.scheduling import (  # noqa: E402
    equal_up_to_commutation,
    mirrored_middle,
    reschedule,
    reschedule_mirrored,
    schedule_order,
)


def t_depth(circuit):
    return costs.ft_metrics(costs.clifford_t(circuit))["t_depth"]


def random_circuit(seed, width=5, gates=24):
    rng = random.Random(seed)
    qc = QuantumCircuit(width)
    for _ in range(gates):
        kind = rng.choice(["cx", "ccx", "x", "z", "t", "h", "s", "ccx", "cx"])
        wires = rng.sample(range(width), {"cx": 2, "ccx": 3}.get(kind, 1))
        getattr(qc, kind)(*wires)
    return qc


@pytest.mark.parametrize("seed", range(12))
def test_reschedule_keeps_the_unitary_and_the_gates(seed):
    circuit = random_circuit(seed)
    scheduled = reschedule(circuit)
    assert Operator(scheduled).equiv(Operator(circuit))
    assert sorted(map(str, scheduled.count_ops().items())) == sorted(
        map(str, circuit.count_ops().items())
    )
    assert t_depth(scheduled) <= t_depth(circuit)


def test_reschedule_runs_commuting_toffolis_in_parallel():
    circuit = QuantumCircuit(9)
    circuit.ccx(0, 1, 5)
    circuit.ccx(0, 2, 6)
    circuit.ccx(1, 3, 7)
    circuit.ccx(2, 4, 8)
    order, bound = schedule_order(circuit)
    scheduled = reschedule(circuit)
    # Sharing only controls, the four gates commute: two rounds instead of three.
    assert t_depth(circuit) == 3 * bound
    assert t_depth(scheduled) == 2 * bound
    assert sorted(order) == [0, 1, 2, 3]


def _mirrored_oracle(block_order):
    """Two in-place comparisons computed, joined onto the output, then undone."""
    qc = QuantumCircuit(8)
    blocks = []
    for (a, b), target in (((0, 2), 4), ((1, 3), 5)):
        block = QuantumCircuit(8)
        block.cx(a, b)
        block.ccx(b, 3 if b == 2 else 2, target)
        block.cx(a, b)
        blocks.append(block)
    for block in blocks:
        qc.compose(block, inplace=True)
    qc.ccx(4, 5, 7)
    for i in block_order:
        qc.compose(blocks[i].inverse(), inplace=True)
    return qc


@pytest.mark.parametrize("block_order", [(1, 0), (0, 1)])
def test_reschedule_mirrored_keeps_the_oracle(block_order):
    circuit = _mirrored_oracle(block_order)
    middle = mirrored_middle(circuit, 7)
    assert middle == len(circuit.data) // 2
    scheduled = reschedule_mirrored(circuit, middle)
    assert Operator(scheduled).equiv(Operator(circuit))
    assert t_depth(scheduled) <= t_depth(circuit)


def test_reschedule_mirrored_rejects_a_second_half_of_other_gates():
    circuit = _mirrored_oracle((1, 0))
    broken = circuit.copy_empty_like()
    for k, inst in enumerate(circuit.data):
        operation = inst.operation
        if k == len(circuit.data) - 1:
            broken.cz(*inst.qubits)  # replaces the last CX
            continue
        broken.append(operation, inst.qubits)
    with pytest.raises(ValueError):
        reschedule_mirrored(broken, len(broken.data) // 2)
    assert mirrored_middle(broken, 0) is None


def _shuffled(circuit, seed, swaps=60):
    """The circuit with random adjacent swaps, commuting or not."""
    rng = random.Random(seed)
    data = list(circuit.data)
    for _ in range(swaps):
        k = rng.randrange(len(data) - 1)
        data[k], data[k + 1] = data[k + 1], data[k]
    result = circuit.copy_empty_like()
    for inst in data:
        result.append(inst.operation, inst.qubits)
    return result


@pytest.mark.parametrize("seed", range(40))
def test_equal_up_to_commutation_accepts_only_equal_unitaries(seed):
    circuit = random_circuit(seed, width=4, gates=14)
    for trial in range(5):
        other = _shuffled(circuit, 100 * seed + trial, swaps=trial + 1)
        if equal_up_to_commutation(circuit, other):
            assert Operator(other).equiv(Operator(circuit))
    # A schedule of commuting swaps is always accepted.
    assert equal_up_to_commutation(circuit, reschedule(circuit))


def test_equal_up_to_commutation_cases():
    def build(*gates):
        qc = QuantumCircuit(4)
        for name, *wires in gates:
            getattr(qc, name)(*wires)
        return qc

    same_target = build(("cx", 0, 2), ("cx", 1, 2), ("ccx", 0, 1, 3), ("t", 0))
    assert equal_up_to_commutation(
        same_target, build(("cx", 1, 2), ("cx", 0, 2), ("t", 0), ("ccx", 0, 1, 3))
    )
    # Control of one gate is the target of the other: they do not commute.
    chain = build(("cx", 0, 1), ("cx", 1, 2))
    assert not equal_up_to_commutation(chain, build(("cx", 1, 2), ("cx", 0, 1)))
    # A gate without a diagonal basis keeps its place between repeated gates.
    hadamard = build(("cx", 0, 1), ("h", 1), ("cx", 0, 1))
    assert not equal_up_to_commutation(
        hadamard, build(("cx", 0, 1), ("cx", 0, 1), ("h", 1))
    )
    assert not equal_up_to_commutation(chain, build(("cx", 0, 1), ("cx", 1, 3)))


def _reordered_oracle(swap):
    """Differences of two vertex pairs joined by a Toffoli, kicked onto the output,
    then undone with the difference CNOTs in another order."""
    qc = QuantumCircuit(6)
    qc.cx(0, 2)
    qc.cx(1, 2)
    qc.cx(1, 3)
    qc.ccx(2, 3, 4)
    qc.cx(4, 5)
    qc.ccx(2, 3, 4)
    if swap == "commuting":
        qc.cx(0, 2)  # targets wire 2 like the next gate: the two commute
        qc.cx(1, 2)
        qc.cx(1, 3)
    elif swap == "non-commuting":
        qc.cx(1, 3)
        qc.cx(0, 2)
        qc.h(1)  # not the inverse of the compute block
    else:
        qc.cx(1, 3)
        qc.cx(1, 2)
        qc.cx(0, 2)
    return qc


@pytest.mark.parametrize("swap", ["exact", "commuting"])
def test_mirror_span_accepts_commuting_reorders_and_stays_exact(swap):
    from logique.circuits.search import _mirror_span

    oracle = _reordered_oracle(swap)
    span = _mirror_span(oracle)
    assert span == (0, 4)
    # The pricing puts relative-phase Toffoli gates in the block and its exact
    # inverse in place of the second half; the oracle must be unchanged.
    block = oracle.copy_empty_like()
    for inst in oracle.data[: span[1]]:
        block.append(inst.operation, inst.qubits)
    relative = costs.relative_phase_toffolis(block)
    priced = relative.copy()
    priced.append(oracle.data[span[1]].operation, oracle.data[span[1]].qubits)
    priced.compose(relative.inverse(), inplace=True)
    assert Operator(priced).equiv(Operator(oracle))


def test_mirror_span_rejects_a_second_half_that_is_not_the_inverse():
    from logique.circuits.search import _mirror_span

    assert _mirror_span(_reordered_oracle("non-commuting")) is None
