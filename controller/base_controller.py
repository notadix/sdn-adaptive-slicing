import json
import time
from collections import deque

from ryu.app.wsgi import ControllerBase, WSGIApplication, route
from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, DEAD_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.lib import hub
from ryu.ofproto import ofproto_v1_3
from webob import Response

from slicing import layout
from slicing import inspect_tools
from slicing.algorithm import NetworkState, allocation_is_valid, decide, evaluate
from slicing.config import ConfigError, TUNABLE_KEYS, load_raw_config, validate_config
from slicing.network import load_network, network_to_dict
from slicing.queues import QueueError, QueueManager

ETH_TYPE_IP = 0x0800
ETH_TYPE_ARP = 0x0806
IP_PROTO_TCP = 6
IP_PROTO_UDP = 17

PRIORITY_LOCAL = 500
PRIORITY_PORT_BLOCK = 250
PRIORITY_ARP_REMOTE = 200
PRIORITY_SOURCE_HOST = 100
PRIORITY_IP_DEFAULT = 50
PRIORITY_FALLBACK = 1

REST_NAME = "slicing_app"
VALID_MODES = ("static", "adaptive")


class SlicingController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]
    _CONTEXTS = {"wsgi": WSGIApplication}
    DEFAULT_MODE = "adaptive"
    MODE_LOCKED = False

    def __init__(self, *args, **kwargs):
        super(SlicingController, self).__init__(*args, **kwargs)
        self.raw_config = load_raw_config()
        self.config = validate_config(self.raw_config)
        self.network = load_network(slice_names=self.config.slices)
        self.queue_manager = QueueManager(self.config)
        self.mode = self.DEFAULT_MODE
        self.datapaths = {}
        self.flows_ready = {}
        self.qos_ready = False
        self.qos_error = None
        self.allocation = dict(self.config.base_kbps)
        self.windows = {name: deque(maxlen=self.config.smoothing_window) for name in self.config.slices}
        self.last_counters = None
        self.last_counter_time = None
        self.port_counters = {}
        self.host_kbps = {}
        self.last_change_time = float("-inf")
        self.latest_sample = None
        self.history = deque(maxlen=3600)
        self.realloc_events = []
        self.analysis = None
        self.run_started_at = time.time()
        kwargs["wsgi"].register(SlicingRest, {REST_NAME: self})
        hub.spawn(self._poll_loop)

    @property
    def ready(self):
        return (
            self.qos_ready
            and all(self.flows_ready.get(dpid) for dpid in layout.SWITCH_NAMES)
            and set(self.datapaths) == set(layout.SWITCH_NAMES)
        )

    def _add_flow(self, datapath, priority, match, actions):
        parser = datapath.ofproto_parser
        ofproto = datapath.ofproto
        instructions = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        datapath.send_msg(
            parser.OFPFlowMod(datapath=datapath, priority=priority, match=match, instructions=instructions)
        )

    def _clear_flows(self, datapath):
        parser = datapath.ofproto_parser
        ofproto = datapath.ofproto
        datapath.send_msg(
            parser.OFPFlowMod(
                datapath=datapath,
                command=ofproto.OFPFC_DELETE,
                out_port=ofproto.OFPP_ANY,
                out_group=ofproto.OFPG_ANY,
                match=parser.OFPMatch(),
            )
        )

    def _install_flows(self, datapath):
        dpid = datapath.id
        parser = datapath.ofproto_parser
        is_ingress_switch = dpid == 1
        local_hosts = [host for host in self.network.hosts.values() if host.switch == dpid]

        self._clear_flows(datapath)

        for host in local_hosts:
            output = [parser.OFPActionOutput(host.port)]
            self._add_flow(datapath, PRIORITY_LOCAL, parser.OFPMatch(eth_dst=host.mac), output)
            self._add_flow(
                datapath,
                PRIORITY_LOCAL,
                parser.OFPMatch(eth_type=ETH_TYPE_ARP, arp_tpa=host.ip),
                output,
            )

        trunk = layout.TRUNK_PORT
        if not is_ingress_switch:
            self._add_flow(datapath, PRIORITY_FALLBACK, parser.OFPMatch(), [parser.OFPActionOutput(trunk)])
            return

        def queued(queue_id):
            return [parser.OFPActionSetQueue(queue_id), parser.OFPActionOutput(trunk)]

        queue_of = self.config.queue_ids
        priority_queue = queue_of[self.config.priority_slice]
        default_queue = queue_of[self.config.default_slice]

        for index, slice_name in enumerate(self.config.slices):
            self._add_flow(
                datapath,
                PRIORITY_PORT_BLOCK,
                parser.OFPMatch(
                    eth_type=ETH_TYPE_IP,
                    ip_proto=IP_PROTO_UDP,
                    udp_dst=(layout.port_block_base(index, "udp"), layout.PORT_BLOCK_MASK),
                ),
                queued(queue_of[slice_name]),
            )
            self._add_flow(
                datapath,
                PRIORITY_PORT_BLOCK,
                parser.OFPMatch(
                    eth_type=ETH_TYPE_IP,
                    ip_proto=IP_PROTO_TCP,
                    tcp_dst=(layout.port_block_base(index, "tcp"), layout.PORT_BLOCK_MASK),
                ),
                queued(queue_of[slice_name]),
            )
        for host in local_hosts:
            self._add_flow(
                datapath,
                PRIORITY_SOURCE_HOST,
                parser.OFPMatch(eth_type=ETH_TYPE_IP, ipv4_src=host.ip),
                queued(queue_of[host.slice]),
            )
        self._add_flow(datapath, PRIORITY_IP_DEFAULT, parser.OFPMatch(eth_type=ETH_TYPE_IP), queued(default_queue))
        self._add_flow(
            datapath, PRIORITY_ARP_REMOTE, parser.OFPMatch(eth_type=ETH_TYPE_ARP), queued(priority_queue)
        )
        self._add_flow(datapath, PRIORITY_FALLBACK, parser.OFPMatch(), queued(default_queue))

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def _switch_features(self, ev):
        datapath = ev.msg.datapath
        self.datapaths[datapath.id] = datapath
        self.flows_ready[datapath.id] = False
        self._install_flows(datapath)
        datapath.send_msg(datapath.ofproto_parser.OFPBarrierRequest(datapath))

    @set_ev_cls(ofp_event.EventOFPBarrierReply, MAIN_DISPATCHER)
    def _barrier_reply(self, ev):
        datapath = ev.msg.datapath
        self.flows_ready[datapath.id] = True
        if datapath.id == 1:
            self._configure_qos()

    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def _state_change(self, ev):
        datapath = ev.datapath
        if ev.state == DEAD_DISPATCHER and datapath is not None:
            if self.datapaths.get(datapath.id) is datapath:
                self.datapaths.pop(datapath.id, None)
                self.flows_ready.pop(datapath.id, None)
                if datapath.id == 1:
                    self.qos_ready = False
                    self.queue_manager.queue_uuids = None
                self.last_counters = None

    def _configure_qos(self):
        try:
            self.queue_manager.configure(self.allocation)
            self.qos_ready = True
            self.qos_error = None
            self.last_counters = None
            self.logger.info("queues configured: %s", self.allocation)
        except (QueueError, OSError) as problem:
            self.qos_ready = False
            self.qos_error = str(problem)
            self.logger.error("queue configuration failed: %s", problem)

    def _poll_loop(self):
        while True:
            hub.sleep(self.config.poll_interval_s)
            datapath = self.datapaths.get(1)
            if datapath is None or not self.qos_ready:
                continue
            parser = datapath.ofproto_parser
            ofproto = datapath.ofproto
            request = parser.OFPQueueStatsRequest(datapath, 0, layout.TRUNK_PORT, ofproto.OFPQ_ALL)
            datapath.send_msg(request)
            for switch in self.datapaths.values():
                switch.send_msg(
                    switch.ofproto_parser.OFPPortStatsRequest(switch, 0, switch.ofproto.OFPP_ANY)
                )

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def _port_stats_reply(self, ev):
        now = time.time()
        dpid = ev.msg.datapath.id
        by_port = {
            host.port: host for host in self.network.hosts.values() if host.switch == dpid
        }
        for stat in ev.msg.body:
            host = by_port.get(stat.port_no)
            if host is None:
                continue
            counter = stat.rx_bytes if dpid == 1 else stat.tx_bytes
            previous = self.port_counters.get((dpid, stat.port_no))
            self.port_counters[(dpid, stat.port_no)] = (counter, now)
            if previous is None or now <= previous[1]:
                continue
            self.host_kbps[host.name] = max(0, counter - previous[0]) * 8.0 / 1000.0 / (now - previous[1])

    @set_ev_cls(ofp_event.EventOFPQueueStatsReply, MAIN_DISPATCHER)
    def _queue_stats_reply(self, ev):
        now = time.time()
        by_queue = {stat.queue_id: stat for stat in ev.msg.body if stat.port_no == layout.TRUNK_PORT}
        counters = {}
        for name in self.config.slices:
            stat = by_queue.get(self.config.queue_ids[name])
            if stat is None:
                return
            counters[name] = (stat.tx_bytes, stat.tx_errors)

        if self.last_counters is None:
            self.last_counters = counters
            self.last_counter_time = now
            return

        interval = now - self.last_counter_time
        if interval <= 0:
            return
        throughput = {}
        drops = {}
        for name in self.config.slices:
            delta_bytes = max(0, counters[name][0] - self.last_counters[name][0])
            delta_errors = max(0, counters[name][1] - self.last_counters[name][1])
            throughput[name] = delta_bytes * 8.0 / 1000.0 / interval
            drops[name] = delta_errors
            self.windows[name].append(throughput[name])
        self.last_counters = counters
        self.last_counter_time = now

        smoothed = {name: sum(self.windows[name]) / len(self.windows[name]) for name in self.config.slices}
        sample = {
            "t": now,
            "throughput_kbps": throughput,
            "smoothed_kbps": smoothed,
            "drops": drops,
            "allocation_kbps": dict(self.allocation),
            "host_kbps": dict(self.host_kbps),
            "mode": self.mode,
        }
        self.latest_sample = sample
        self.history.append(sample)

        self._analyse(now, smoothed, drops)

    def _analyse(self, now, smoothed, drops):
        state = NetworkState(
            allocation=dict(self.allocation),
            throughput_kbps=smoothed,
            drops=drops,
            now=now,
            last_change_time=self.last_change_time,
        )
        decision = decide(state, self.config)
        acting = self.mode == "adaptive" and self.ready
        cooldown_left = max(0.0, self.config.cooldown_s - (now - self.last_change_time))
        self.analysis = {
            "t": now,
            "slices": [
                {
                    "name": row.name,
                    "status": row.status,
                    "utilization": row.utilization,
                    "throughput_kbps": row.throughput_kbps,
                    "allocation_kbps": row.allocation_kbps,
                    "base_kbps": row.base_kbps,
                    "floor_kbps": row.floor_kbps,
                    "drops": row.drops,
                }
                for row in evaluate(state, self.config)
            ],
            "cooldown_left_s": cooldown_left,
            "rule": decision.rule,
            "would_change": decision.changed,
            "reason": decision.reason,
            "source": decision.source,
            "target": decision.target,
            "moved_kbps": decision.moved_kbps,
            "acting": acting,
        }
        if not (acting and decision.changed):
            return
        try:
            self.queue_manager.set_rates(decision.allocation)
        except (QueueError, OSError) as problem:
            self.logger.error("reallocation failed: %s", problem)
            return
        self.allocation = dict(decision.allocation)
        self.last_change_time = now
        self.realloc_events.append({
            "t": now,
            "source": decision.source,
            "target": decision.target,
            "moved_kbps": decision.moved_kbps,
            "reason": decision.reason,
            "rule": decision.rule,
            "allocation_kbps": dict(self.allocation),
        })
        self.logger.info("reallocation: %s", self.realloc_events[-1])

    def inspect(self):
        return inspect_tools.collect(self.config)

    def _apply_allocation(self, allocation):
        if not self.qos_ready:
            self.allocation = dict(allocation)
            return
        self.queue_manager.set_rates(allocation)
        self.allocation = dict(allocation)

    def reset(self):
        for window in self.windows.values():
            window.clear()
        self.history.clear()
        self.realloc_events = []
        self.latest_sample = None
        self.analysis = None
        self.last_counters = None
        self.port_counters = {}
        self.host_kbps = {}
        self.last_change_time = float("-inf")
        self.run_started_at = time.time()
        if self.allocation != self.config.base_kbps:
            self._apply_allocation(dict(self.config.base_kbps))

    def set_mode(self, mode):
        if mode not in VALID_MODES:
            raise ValueError("mode must be one of %s" % list(VALID_MODES))
        if self.MODE_LOCKED and mode != self.DEFAULT_MODE:
            raise PermissionError("this controller is locked to %s mode" % self.DEFAULT_MODE)
        self.mode = mode
        self.reset()

    def set_params(self, changes):
        unknown = [key for key in changes if key not in TUNABLE_KEYS]
        if unknown:
            raise ValueError("these settings cannot be changed while running: %s" % unknown)
        candidate = dict(self.raw_config)
        candidate.update(changes)
        try:
            new_config = validate_config(candidate)
        except ConfigError as problem:
            raise ValueError(str(problem))
        self.raw_config = candidate
        self.config = new_config
        self.queue_manager.config = new_config
        self.windows = {
            name: deque(list(self.windows[name])[-new_config.smoothing_window:], maxlen=new_config.smoothing_window)
            for name in new_config.slices
        }
        self.last_change_time = float("-inf")
        if self.allocation != new_config.base_kbps and not allocation_is_valid(self.allocation, new_config):
            self._apply_allocation(dict(new_config.base_kbps))

    def snapshot(self):
        sample = self.latest_sample
        allocation = dict(self.allocation)
        utilization = {}
        if sample is not None:
            for name in self.config.slices:
                utilization[name] = sample["smoothed_kbps"][name] / allocation[name]
        return {
            "now": time.time(),
            "mode": self.mode,
            "mode_locked": self.MODE_LOCKED,
            "ready": self.ready,
            "switches": sorted(self.datapaths),
            "flows_ready": {str(k): v for k, v in self.flows_ready.items()},
            "qos_ready": self.qos_ready,
            "qos_error": self.qos_error,
            "capacity_kbps": self.config.capacity_kbps,
            "base_kbps": dict(self.config.base_kbps),
            "floor_kbps": dict(self.config.floor_kbps),
            "allocation_kbps": allocation,
            "latest": sample,
            "utilization": utilization,
            "analysis": self.analysis,
            "events_count": len(self.realloc_events),
            "events_tail": self.realloc_events[-20:],
            "slices": [
                {
                    "name": name,
                    "label": self.config.labels[name],
                    "color": self.config.colors[name],
                    "priority": name == self.config.priority_slice,
                }
                for name in self.config.slices
            ],
            "priority_slice": self.config.priority_slice,
            "network": network_to_dict(self.network),
            "parameters": {key: self.raw_config[key] for key in TUNABLE_KEYS},
            "step_kbps": self.config.step_kbps,
        }

    def history_since(self, since):
        samples = [sample for sample in self.history if sample["t"] > since]
        events = [event for event in self.realloc_events if event["t"] > since]
        return {"samples": samples, "events": events, "now": time.time()}


class SlicingRest(ControllerBase):
    def __init__(self, req, link, data, **config):
        super(SlicingRest, self).__init__(req, link, data, **config)
        self.app = data[REST_NAME]

    @staticmethod
    def _json(payload, status=200):
        return Response(
            content_type="application/json",
            body=json.dumps(payload).encode("utf-8"),
            status=status,
        )

    @route("slicing", "/slicing/state", methods=["GET"])
    def state(self, req, **kwargs):
        return self._json(self.app.snapshot())

    @route("slicing", "/slicing/history", methods=["GET"])
    def history(self, req, **kwargs):
        try:
            since = float(req.params.get("since", "0"))
        except ValueError:
            return self._json({"error": "since must be a number"}, 400)
        return self._json(self.app.history_since(since))

    @route("slicing", "/slicing/inspect", methods=["GET"])
    def inspect(self, req, **kwargs):
        return self._json(self.app.inspect())

    @route("slicing", "/slicing/mode", methods=["POST"])
    def mode(self, req, **kwargs):
        try:
            body = json.loads(req.body.decode("utf-8") or "{}")
            self.app.set_mode(body.get("mode"))
        except (ValueError, AttributeError) as problem:
            return self._json({"error": str(problem)}, 400)
        except PermissionError as problem:
            return self._json({"error": str(problem)}, 409)
        except (QueueError, OSError) as problem:
            return self._json({"error": str(problem)}, 500)
        return self._json(self.app.snapshot())

    @route("slicing", "/slicing/params", methods=["POST"])
    def params(self, req, **kwargs):
        try:
            body = json.loads(req.body.decode("utf-8") or "{}")
            if not isinstance(body, dict):
                raise ValueError("body must be an object")
            self.app.set_params(body)
        except (ValueError, AttributeError) as problem:
            return self._json({"error": str(problem)}, 400)
        except (QueueError, OSError) as problem:
            return self._json({"error": str(problem)}, 500)
        return self._json(self.app.snapshot())

    @route("slicing", "/slicing/reset", methods=["POST"])
    def reset(self, req, **kwargs):
        try:
            self.app.reset()
        except (QueueError, OSError) as problem:
            return self._json({"error": str(problem)}, 500)
        return self._json(self.app.snapshot())
