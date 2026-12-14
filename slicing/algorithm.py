from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class NetworkState:
    allocation: Dict[str, int]
    throughput_kbps: Dict[str, float]
    drops: Dict[str, int]
    now: float
    last_change_time: float


@dataclass(frozen=True)
class Decision:
    allocation: Dict[str, int]
    changed: bool
    source: Optional[str] = None
    target: Optional[str] = None
    moved_kbps: int = 0
    reason: str = "no change"
    rule: str = "balanced"


@dataclass(frozen=True)
class SliceEvaluation:
    name: str
    allocation_kbps: int
    base_kbps: int
    floor_kbps: int
    throughput_kbps: float
    utilization: float
    drops: int
    status: str


def utilization(state, name):
    allocated = state.allocation[name]
    if allocated <= 0:
        return 0.0
    return state.throughput_kbps.get(name, 0.0) / allocated


def is_congested(state, config, name):
    used = utilization(state, name)
    dropping = state.drops.get(name, 0) > 0
    if used > config.high_threshold:
        return True
    return dropping and used > config.low_threshold


def is_idle(state, config, name):
    used = utilization(state, name)
    dropping = state.drops.get(name, 0) > 0
    return used < config.low_threshold and not dropping


def evaluate(state, config):
    rows: List[SliceEvaluation] = []
    for name in config.slices:
        if is_congested(state, config, name):
            status = "congested"
        elif is_idle(state, config, name):
            status = "idle"
        else:
            status = "normal"
        rows.append(
            SliceEvaluation(
                name=name,
                allocation_kbps=state.allocation[name],
                base_kbps=config.base_kbps[name],
                floor_kbps=config.floor_kbps[name],
                throughput_kbps=state.throughput_kbps.get(name, 0.0),
                utilization=utilization(state, name),
                drops=state.drops.get(name, 0),
                status=status,
            )
        )
    return rows


def _receiver_order(state, config, names):
    return sorted(
        names,
        key=lambda name: (name != config.priority_slice, -utilization(state, name)),
    )


def _unchanged(state, reason, rule):
    return Decision(allocation=dict(state.allocation), changed=False, reason=reason, rule=rule)


def _move(state, source, target, amount, reason, rule):
    new_allocation = dict(state.allocation)
    new_allocation[source] -= amount
    new_allocation[target] += amount
    return Decision(
        allocation=new_allocation,
        changed=True,
        source=source,
        target=target,
        moved_kbps=amount,
        reason=reason,
        rule=rule,
    )


def _entitled_floor(config, name):
    return max(config.base_kbps[name], config.floor_kbps[name])


def _try_reclaim(state, config):
    receivers = [
        name
        for name in config.slices
        if is_congested(state, config, name) and state.allocation[name] < config.base_kbps[name]
    ]
    for receiver in _receiver_order(state, config, receivers):
        donors = [
            name
            for name in config.slices
            if name != receiver and state.allocation[name] > _entitled_floor(config, name)
        ]
        if not donors:
            continue
        donor = max(donors, key=lambda name: state.allocation[name] - _entitled_floor(config, name))
        amount = min(config.step_kbps, state.allocation[donor] - _entitled_floor(config, donor))
        if amount >= config.min_move_kbps:
            return _move(
                state, donor, receiver, amount,
                "%s takes back its own bandwidth that %s was borrowing" % (receiver, donor),
                "reclaim",
            )
    return None


def _try_borrow(state, config):
    receivers = [name for name in config.slices if is_congested(state, config, name)]
    for receiver in _receiver_order(state, config, receivers):
        donors = [
            name
            for name in config.slices
            if name != receiver
            and is_idle(state, config, name)
            and state.allocation[name] - config.floor_kbps[name] >= config.min_move_kbps
        ]
        if not donors:
            continue
        donor = max(donors, key=lambda name: state.allocation[name] - config.floor_kbps[name])
        amount = min(config.step_kbps, state.allocation[donor] - config.floor_kbps[donor])
        if amount >= config.min_move_kbps:
            return _move(
                state, donor, receiver, amount,
                "%s is congested while %s is underused" % (receiver, donor),
                "borrow",
            )
    return None


def _try_preempt(state, config):
    receiver = config.priority_slice
    if not is_congested(state, config, receiver):
        return None
    donors = [
        name
        for name in config.slices
        if name != receiver and state.allocation[name] > _entitled_floor(config, name)
    ]
    if not donors:
        return None
    donor = max(donors, key=lambda name: state.allocation[name] - _entitled_floor(config, name))
    amount = min(config.step_kbps, state.allocation[donor] - _entitled_floor(config, donor))
    if amount < config.min_move_kbps:
        return None
    return _move(
        state, donor, receiver, amount,
        "priority slice %s is congested and %s holds more than its own share" % (receiver, donor),
        "preempt",
    )


def decide(state, config):
    remaining = config.cooldown_s - (state.now - state.last_change_time)
    if remaining > 0:
        return _unchanged(state, "cooldown, %.1f s left" % remaining, "cooldown")
    for attempt in (_try_reclaim, _try_borrow, _try_preempt):
        result = attempt(state, config)
        if result is not None:
            return result
    congested = [name for name in config.slices if is_congested(state, config, name)]
    if congested:
        return _unchanged(state, "congested slices exist but no bandwidth can be taken without breaking a floor", "blocked")
    return _unchanged(state, "every slice is inside its limits", "balanced")


def allocation_is_valid(allocation, config):
    if set(allocation) != set(config.slices):
        return False
    if sum(allocation.values()) != config.capacity_kbps:
        return False
    for name in config.slices:
        if allocation[name] < config.floor_kbps[name]:
            return False
    return True
