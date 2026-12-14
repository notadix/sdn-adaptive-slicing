from slicing.algorithm import NetworkState, allocation_is_valid, decide, evaluate


def make_state(config, allocation=None, throughput=None, drops=None, now=100.0, last_change=0.0):
    allocation = dict(allocation or config.base_kbps)
    throughput = dict(throughput or {name: 0.0 for name in config.slices})
    drops = dict(drops or {name: 0 for name in config.slices})
    return NetworkState(
        allocation=allocation,
        throughput_kbps=throughput,
        drops=drops,
        now=now,
        last_change_time=last_change,
    )


def test_balanced_load_does_not_reallocate(config):
    state = make_state(config, throughput={"realtime": 1800.0, "besteffort": 1800.0, "bulk": 2400.0})
    decision = decide(state, config)
    assert not decision.changed
    assert decision.allocation == state.allocation


def test_congested_slice_borrows_from_idle_slice(config):
    state = make_state(config, throughput={"realtime": 2900.0, "besteffort": 300.0, "bulk": 100.0})
    decision = decide(state, config)
    assert decision.changed
    assert decision.target == "realtime"
    assert decision.source in ("besteffort", "bulk")
    assert decision.moved_kbps == config.step_kbps
    assert decision.allocation["realtime"] == config.base_kbps["realtime"] + config.step_kbps


def test_total_allocation_always_equals_capacity(config):
    allocation = dict(config.base_kbps)
    now = 0.0
    last_change = -100.0
    for _ in range(30):
        now += config.cooldown_s + 1.0
        throughput = {"realtime": min(6000.0, allocation["realtime"] * 1.0), "besteffort": 0.0, "bulk": 0.0}
        state = make_state(config, allocation, throughput, now=now, last_change=last_change)
        decision = decide(state, config)
        assert sum(decision.allocation.values()) == config.capacity_kbps
        assert allocation_is_valid(decision.allocation, config)
        if decision.changed:
            last_change = now
        allocation = dict(decision.allocation)


def test_realtime_floor_is_never_violated(config):
    allocation = dict(config.base_kbps)
    now = 0.0
    for _ in range(60):
        now += config.cooldown_s + 1.0
        throughput = {
            "realtime": 0.0,
            "besteffort": allocation["besteffort"] * 1.0,
            "bulk": allocation["bulk"] * 1.0,
        }
        state = make_state(config, allocation, throughput, now=now, last_change=now - 100.0)
        allocation = dict(decide(state, config).allocation)
        assert allocation["realtime"] >= config.floor_kbps["realtime"]
    assert allocation["realtime"] == config.floor_kbps["realtime"]


def test_every_slice_keeps_its_hard_floor(config):
    allocation = dict(config.base_kbps)
    now = 0.0
    for _ in range(80):
        now += config.cooldown_s + 1.0
        throughput = {"realtime": allocation["realtime"] * 1.0, "besteffort": 0.0, "bulk": 0.0}
        state = make_state(config, allocation, throughput, now=now, last_change=now - 100.0)
        allocation = dict(decide(state, config).allocation)
        for name in config.slices:
            assert allocation[name] >= config.floor_kbps[name]
            assert allocation[name] > 0


def test_cooldown_blocks_back_to_back_reallocation(config):
    throughput = {"realtime": 2950.0, "besteffort": 100.0, "bulk": 100.0}
    blocked = make_state(config, throughput=throughput, now=10.0, last_change=10.0 - config.cooldown_s + 0.5)
    assert not decide(blocked, config).changed
    allowed = make_state(config, throughput=throughput, now=10.0, last_change=10.0 - config.cooldown_s - 0.1)
    assert decide(allowed, config).changed


def test_borderline_load_does_not_flap(config):
    midpoint = (config.high_threshold + config.low_threshold) / 2.0
    allocation = dict(config.base_kbps)
    throughput = {name: allocation[name] * midpoint for name in config.slices}
    now = 0.0
    for _ in range(20):
        now += config.cooldown_s + 1.0
        state = make_state(config, allocation, throughput, now=now, last_change=now - 100.0)
        assert not decide(state, config).changed


def test_drops_count_as_congestion(config):
    throughput = {"realtime": config.base_kbps["realtime"] * 0.6, "besteffort": 100.0, "bulk": 100.0}
    quiet = make_state(config, throughput=throughput)
    assert not decide(quiet, config).changed
    dropping = make_state(config, throughput=throughput, drops={"realtime": 20, "besteffort": 0, "bulk": 0})
    decision = decide(dropping, config)
    assert decision.changed and decision.target == "realtime"


def test_borrowed_bandwidth_returns_to_owner(config):
    allocation = {"realtime": 6000, "besteffort": 3000, "bulk": 1000}
    throughput = {"realtime": 1500.0, "besteffort": 1500.0, "bulk": 1000.0}
    decision = decide(make_state(config, allocation, throughput), config)
    assert decision.changed
    assert decision.target == "bulk"
    assert decision.source == "realtime"
    assert decision.allocation["realtime"] == 6000 - config.step_kbps


def test_nothing_idle_means_no_move(config):
    throughput = {name: config.base_kbps[name] * 0.99 for name in config.slices}
    assert not decide(make_state(config, throughput=throughput), config).changed


def test_allocation_validity_checks(config):
    assert allocation_is_valid(dict(config.base_kbps), config)
    broken = dict(config.base_kbps)
    broken["realtime"] = config.floor_kbps["realtime"] - 1
    broken["bulk"] += config.base_kbps["realtime"] - broken["realtime"]
    assert not allocation_is_valid(broken, config)
    short = dict(config.base_kbps)
    short["bulk"] -= 1
    assert not allocation_is_valid(short, config)


def test_priority_slice_takes_back_borrowed_bandwidth_from_a_busy_slice(config):
    allocation = {"realtime": 3000, "besteffort": 500, "bulk": 6500}
    throughput = {"realtime": 2950.0, "besteffort": 100.0, "bulk": 6400.0}
    decision = decide(make_state(config, allocation, throughput), config)
    assert decision.changed
    assert decision.rule == "preempt"
    assert decision.target == "realtime" and decision.source == "bulk"
    assert decision.allocation["bulk"] >= config.base_kbps["bulk"]
    assert decision.moved_kbps == min(config.step_kbps, 6500 - config.base_kbps["bulk"])


def test_preemption_never_goes_below_the_donors_own_share(config):
    allocation = {"realtime": 3000, "besteffort": 500, "bulk": 6500}
    throughput = {"realtime": 2950.0, "besteffort": 450.0, "bulk": 6400.0}
    now = 0.0
    last = -100.0
    for _ in range(10):
        now += config.cooldown_s + 1.0
        decision = decide(make_state(config, allocation, throughput, now=now, last_change=last), config)
        if decision.changed:
            last = now
        allocation = dict(decision.allocation)
        throughput = {name: allocation[name] * 0.95 for name in config.slices}
        assert allocation["bulk"] >= config.base_kbps["bulk"]
        assert allocation_is_valid(allocation, config)


def test_non_priority_slice_cannot_preempt_a_busy_slice(config):
    allocation = {"realtime": 2500, "besteffort": 3000, "bulk": 4500}
    throughput = {"realtime": 2000.0, "besteffort": 2900.0, "bulk": 4400.0}
    decision = decide(make_state(config, allocation, throughput), config)
    assert not decision.changed
    assert decision.rule == "blocked"


def test_owner_reclaims_from_a_congested_borrower(config):
    allocation = {"realtime": 3000, "besteffort": 500, "bulk": 6500}
    throughput = {"realtime": 1000.0, "besteffort": 480.0, "bulk": 6400.0}
    decision = decide(make_state(config, allocation, throughput), config)
    assert decision.changed
    assert decision.rule == "reclaim"
    assert decision.target == "besteffort" and decision.source == "bulk"


def test_blocked_state_is_reported_when_nothing_can_move(config):
    allocation = dict(config.base_kbps)
    throughput = {name: allocation[name] * 0.97 for name in config.slices}
    decision = decide(make_state(config, allocation, throughput), config)
    assert not decision.changed
    assert decision.rule == "blocked"


def test_evaluation_reports_status_for_every_slice(config):
    state = make_state(
        config,
        throughput={"realtime": 2900.0, "besteffort": 300.0, "bulk": 2000.0},
    )
    rows = {row.name: row for row in evaluate(state, config)}
    assert rows["realtime"].status == "congested"
    assert rows["besteffort"].status == "idle"
    assert rows["bulk"].status == "normal"
    assert abs(rows["realtime"].utilization - 2900 / 3000) < 1e-9


def test_cooldown_decision_states_remaining_time(config):
    decision = decide(make_state(config, now=10.0, last_change=9.0), config)
    assert decision.rule == "cooldown" and "left" in decision.reason
