(function () {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";
  var INSPECT_INTERVAL_MS = 1500;
  var STATUS_LABEL = { congested: "Congested", idle: "Idle", normal: "Normal" };

  var inspectData = { flows: [], classes: [] };
  var previousHits = {};
  var previousDrops = {};
  var previousDropTime = 0;
  var dropRates = {};
  var timer = null;
  var allocationChart = null;
  var chartSignature = "";
  var lastRender = 0;

  function byId(id) { return document.getElementById(id); }
  function mbps(kbps) { return (kbps / 1000).toFixed(2); }

  function node(name, attributes, parent) {
    var element = document.createElementNS(SVG_NS, name);
    Object.keys(attributes || {}).forEach(function (key) { element.setAttribute(key, attributes[key]); });
    if (parent) { parent.appendChild(element); }
    return element;
  }

  function text(parent, x, y, content, className, anchor) {
    var element = node("text", { x: x, y: y, "text-anchor": anchor || "start", "class": className || "pt-sub" }, parent);
    element.textContent = content;
    return element;
  }

  function clip(value, length) {
    return value.length > length ? value.slice(0, length - 1) + "…" : value;
  }

  function model() { return App.model(); }

  function sliceByName(name) {
    var list = model() ? model().slices : [];
    for (var index = 0; index < list.length; index++) {
      if (list[index].name === name) { return list[index]; }
    }
    return { name: name, label: name, color: "#8a93a0" };
  }

  function hostTitle(name) {
    var hosts = model() ? model().network.hosts : [];
    for (var index = 0; index < hosts.length; index++) {
      if (hosts[index].name === name) { return hosts[index].label || name.toUpperCase(); }
    }
    return name.toUpperCase();
  }

  function humanBytes(value) {
    if (value >= 1e9) { return (value / 1e9).toFixed(2) + " GB"; }
    if (value >= 1e6) { return (value / 1e6).toFixed(2) + " MB"; }
    if (value >= 1e3) { return (value / 1e3).toFixed(1) + " kB"; }
    return value + " B";
  }

  function relabel(textValue) {
    var out = textValue;
    (model() ? model().slices : []).forEach(function (slice) {
      out = out.split(slice.name).join(slice.label);
    });
    return out;
  }

  function chip(slice, extra) {
    var element = document.createElement("span");
    element.className = "slice-chip";
    element.style.background = slice.color;
    element.textContent = slice.label + (extra ? " · " + extra : "");
    return element;
  }

  function cell(content) {
    var td = document.createElement("td");
    if (content && content.nodeType) { td.appendChild(content); } else { td.textContent = content; }
    return td;
  }

  function currentSample(snapshot) {
    var controller = snapshot.controller.state;
    return controller && controller.latest ? controller.latest : null;
  }

  function queueInfo(sliceName) {
    var queue = model().slices.filter(function (slice) { return slice.name === sliceName; })[0].queue;
    var found = inspectData.classes.filter(function (item) { return item.queue === queue; })[0];
    return found || null;
  }

  function renderPipeline(snapshot) {
    var svg = byId("pipeline");
    if (!model()) { return; }
    var slices = model().slices;
    var count = slices.length;
    var rowHeight = Math.min(74, 300 / count);
    var height = Math.max(360, 60 + count * rowHeight + 30);
    svg.setAttribute("viewBox", "0 0 900 " + height);
    svg.textContent = "";
    node("rect", { x: 0, y: 0, width: 900, height: height, rx: 14, "class": "pt-canvas" }, svg);

    var sample = currentSample(snapshot);
    var through = sample ? sample.smoothed_kbps : {};
    var allocation = snapshot.controller.state ? snapshot.controller.state.allocation_kbps : snapshot.base_kbps;
    var capacity = snapshot.capacity_kbps;
    var drops = sample ? sample.drops : {};
    var hosts = model().network.hosts.filter(function (host) { return host.side === "left"; });

    text(svg, 110, 28, "Senders", "pt-name", "middle");
    text(svg, 330, 28, "Classifier (switch s1)", "pt-name", "middle");
    text(svg, 575, 28, "One queue per slice", "pt-name", "middle");
    text(svg, 805, 28, "Bottleneck link", "pt-name", "middle");

    var classifierTop = 44;
    var classifierHeight = count * rowHeight;
    node("rect", { x: 235, y: classifierTop, width: 190, height: classifierHeight, rx: 12, "class": "pipe-box classifier" }, svg);

    var totalUsed = 0;
    slices.forEach(function (slice) { totalUsed += through[slice.name] || 0; });
    var funnelTop = classifierTop;
    var funnelHeight = classifierHeight;
    node("rect", { x: 780, y: funnelTop, width: 50, height: funnelHeight, rx: 8, "class": "pipe-box" }, svg);
    var offsetY = funnelTop + funnelHeight;

    slices.forEach(function (slice, index) {
      var top = classifierTop + index * rowHeight;
      var middle = top + rowHeight / 2;
      var used = through[slice.name] || 0;
      var limit = allocation[slice.name] || 0;
      var active = used >= 50;
      var stroke = Math.max(2, Math.min(14, 2 + 12 * used / capacity));

      var senders = hosts.filter(function (host) { return host.slice === slice.name; }).map(function (host) { return host.label || host.name.toUpperCase(); });
      var box = node("rect", { x: 20, y: top + 6, width: 180, height: rowHeight - 12, rx: 10, "class": "pipe-box" }, svg);
      box.style.stroke = slice.color;
      text(svg, 110, top + rowHeight / 2 - 2, clip(senders.length ? senders.join(", ") : "no sender PC", 26), "pt-name", "middle");
      var sub = text(svg, 110, top + rowHeight / 2 + 14, slice.label, "pt-role", "middle");
      sub.style.fill = slice.color;

      var arrowIn = node("path", { d: "M200," + middle + " L235," + middle, "class": "pipe-arrow" }, svg);
      arrowIn.style.stroke = slice.color;
      arrowIn.style.strokeWidth = stroke;
      arrowIn.style.opacity = active ? "0.9" : "0.25";

      var ruleText = text(svg, 245, middle - 9, "set queue " + slice.queue, "pt-name", "start");
      ruleText.style.fill = slice.color;
      text(svg, 245, middle + 5, "UDP ports " + slice.udp_ports[0] + "–" + slice.udp_ports[1], "pipe-small", "start");
      text(svg, 245, middle + 18, "TCP ports " + slice.tcp_ports[0] + "–" + slice.tcp_ports[1], "pipe-small", "start");

      var arrowOut = node("path", { d: "M425," + middle + " L470," + middle, "class": "pipe-arrow" }, svg);
      arrowOut.style.stroke = slice.color;
      arrowOut.style.strokeWidth = stroke;
      arrowOut.style.opacity = active ? "0.9" : "0.25";

      var trackX = 470;
      var trackWidth = 230;
      var track = node("rect", { x: trackX, y: middle - 11, width: trackWidth, height: 22, rx: 11, "class": "pipe-track" }, svg);
      var limitWidth = Math.max(8, trackWidth * limit / capacity);
      var limitBar = node("rect", { x: trackX, y: middle - 11, width: limitWidth, height: 22, rx: 11, "class": "pipe-limit" }, svg);
      limitBar.style.stroke = slice.color;
      var usedWidth = limit > 0 ? Math.min(limitWidth, limitWidth * used / limit) : 0;
      var fill = node("rect", { x: trackX, y: middle - 11, width: Math.max(0, usedWidth), height: 22, rx: 11 }, svg);
      fill.style.fill = slice.color;
      fill.style.opacity = "0.85";
      var info = queueInfo(slice.name);
      var dropRate = dropRates[slice.name] || drops[slice.name] || 0;
      text(svg, trackX, middle - 17, "Queue " + slice.queue + " · limit " + mbps(limit) + " Mbps · using " + mbps(used), "pipe-small", "start");
      var detail = (info ? info.backlog_packets + " packets waiting" : "") + (dropRate > 0 ? " · dropping " + dropRate + "/s" : "");
      var detailText = text(svg, trackX, middle + 26, detail, "pipe-small", "start");
      if (dropRate > 0) { detailText.style.fill = "var(--bad)"; }

      var arrowLink = node("path", { d: "M700," + middle + " L780," + (offsetY - (used / Math.max(1, capacity)) * funnelHeight / 2) , "class": "pipe-arrow" }, svg);
      arrowLink.style.stroke = slice.color;
      arrowLink.style.strokeWidth = Math.max(2, stroke * 0.7);
      arrowLink.style.opacity = active ? "0.7" : "0.2";

      var segment = funnelHeight * used / capacity;
      offsetY -= segment;
      var piece = node("rect", { x: 782, y: offsetY, width: 46, height: Math.max(0, segment), rx: 3 }, svg);
      piece.style.fill = slice.color;
    });

    text(svg, 805, funnelTop + funnelHeight + 18, mbps(totalUsed) + " of " + mbps(capacity) + " Mbps", "pt-sub", "middle");
    text(svg, 805, funnelTop + funnelHeight + 34, "then to the receivers", "pipe-small", "middle");
  }

  function renderSteps(snapshot) {
    var list = byId("pipeline-steps");
    list.textContent = "";
    if (!model()) { return; }
    var priority = model().slices.filter(function (slice) { return slice.priority; })[0] || model().slices[0];
    var sample = currentSample(snapshot);
    var allocation = snapshot.controller.state ? snapshot.controller.state.allocation_kbps : snapshot.base_kbps;
    var info = queueInfo(priority.name);
    var senders = model().network.hosts.filter(function (host) { return host.side === "left" && host.slice === priority.name; });
    var senderName = senders.length ? (senders[0].label || senders[0].name.toUpperCase()) : "a sender";
    var rule = inspectData.flows.filter(function (flow) { return flow.queue === priority.queue && flow.priority === 250; })[0];
    var steps = [
      senderName + " sends a UDP packet to a port between " + priority.udp_ports[0] + " and " + priority.udp_ports[1] + ". It enters switch s1.",
      "s1 checks its OpenFlow rules from the highest priority down. " +
        (rule ? "The rule “" + rule.description + "” (priority " + rule.priority + ", " + rule.packets + " packets so far) matches" : "A port-block rule matches") +
        " and its action is set_queue " + priority.queue + ".",
      "The packet is placed in queue " + priority.queue + ", the " + priority.label + " queue. That queue may send at most " + mbps(allocation[priority.name] || 0) +
        " Mbps" + (sample ? " and is using " + mbps(sample.smoothed_kbps[priority.name] || 0) + " Mbps right now" : "") + ".",
      "If the sender sends faster than the limit, packets wait in the queue" + (info ? " (" + info.backlog_packets + " waiting now)" : "") +
        " and the oldest are dropped when it is full" + (info ? " (" + info.dropped + " dropped so far)" : "") + ". That is where delay and loss come from.",
      "Packets that pass leave over the " + mbps(snapshot.capacity_kbps) + " Mbps bottleneck to the receiver. Other slices have their own queues and cannot take this slice's bandwidth unless the controller moves it."
    ];
    steps.forEach(function (step) {
      var item = document.createElement("li");
      item.textContent = step;
      list.appendChild(item);
    });
  }

  function renderDecision(snapshot) {
    var analysis = snapshot.controller.state ? snapshot.controller.state.analysis : null;
    var banner = byId("decision-banner");
    var rows = byId("decision-rows");
    rows.textContent = "";
    if (!analysis) {
      banner.textContent = "Waiting for measurements. Start a scenario and this panel explains each decision.";
      banner.dataset.kind = "idle";
      return;
    }
    var params = snapshot.controller.state.parameters;
    var mode = snapshot.controller.state.mode;
    var action;
    var kind = "ok";
    if (analysis.would_change) {
      var move = mbps(analysis.moved_kbps) + " Mbps from " + sliceByName(analysis.source).label + " to " + sliceByName(analysis.target).label;
      action = mode === "adaptive"
        ? "Moved " + move + ": " + relabel(analysis.reason) + "."
        : "Static mode keeps the split fixed. Adaptive mode would now move " + move + ": " + relabel(analysis.reason) + ".";
      kind = "move";
    } else if (analysis.rule === "cooldown") {
      action = "Waiting: " + relabel(analysis.reason) + ".";
      kind = "wait";
    } else {
      action = (mode === "adaptive" ? "" : "Static mode: ") + relabel(analysis.reason) + ".";
      kind = analysis.rule === "blocked" ? "blocked" : "ok";
    }
    banner.textContent = action;
    banner.dataset.kind = kind;

    analysis.slices.forEach(function (row) {
      var slice = sliceByName(row.name);
      var wrapper = document.createElement("div");
      wrapper.className = "decision-row";
      var name = document.createElement("div");
      name.className = "decision-name";
      name.appendChild(chip(slice));
      var state = document.createElement("span");
      state.className = "status-chip " + row.status;
      state.textContent = STATUS_LABEL[row.status];
      name.appendChild(state);

      var gauge = document.createElement("div");
      gauge.className = "gauge";
      var fill = document.createElement("span");
      fill.className = "gauge-fill " + row.status;
      fill.style.width = Math.min(100, row.utilization * 100) + "%";
      gauge.appendChild(fill);
      [["low", params.low_threshold], ["high", params.high_threshold]].forEach(function (pair) {
        var tick = document.createElement("i");
        tick.className = "gauge-tick";
        tick.style.left = pair[1] * 100 + "%";
        tick.title = pair[0] + " threshold " + Math.round(pair[1] * 100) + "%";
        gauge.appendChild(tick);
      });

      var numbers = document.createElement("div");
      numbers.className = "decision-numbers";
      numbers.textContent = Math.round(row.utilization * 100) + "% used · " + mbps(row.throughput_kbps) + " of " + mbps(row.allocation_kbps) +
        " Mbps · own share " + mbps(row.base_kbps) + " · floor " + mbps(row.floor_kbps) +
        (row.drops ? " · dropping " + row.drops + "/s" : "");
      wrapper.appendChild(name);
      wrapper.appendChild(gauge);
      wrapper.appendChild(numbers);
      rows.appendChild(wrapper);
    });
    var legend = document.createElement("p");
    legend.className = "hint";
    legend.textContent = "Ticks on each bar: idle below " + Math.round(params.low_threshold * 100) + "%, congested above " + Math.round(params.high_threshold * 100) + "%.";
    rows.appendChild(legend);
  }

  function renderRules() {
    var body = byId("rules-body");
    body.textContent = "";
    var classifying = inspectData.flows.filter(function (flow) { return flow.queue !== null; });
    var forwarding = inspectData.flows.length - classifying.length;
    byId("rules-empty").hidden = inspectData.flows.length > 0;
    byId("rules-note").textContent = inspectData.flows.length ? classifying.length + " classifying rules, " + forwarding + " forwarding rules not shown" : "";
    var seen = {};
    classifying.forEach(function (flow) {
      var key = flow.priority + "|" + flow.match;
      seen[key] = flow.packets;
      var row = document.createElement("tr");
      if (previousHits[key] !== undefined && flow.packets > previousHits[key]) { row.className = "hit"; }
      var target = flow.slice ? chip(sliceByName(flow.slice), "queue " + flow.queue) : document.createTextNode("queue " + flow.queue);
      row.appendChild(cell(String(flow.priority)));
      row.appendChild(cell(flow.description));
      row.appendChild(cell(target));
      row.appendChild(cell(flow.packets.toLocaleString()));
      row.appendChild(cell(humanBytes(flow.bytes)));
      body.appendChild(row);
    });
    previousHits = seen;
  }

  function renderQueues() {
    var body = byId("queues-body");
    body.textContent = "";
    byId("queues-empty").hidden = inspectData.classes.length > 0;
    var now = Date.now();
    var elapsed = previousDropTime ? (now - previousDropTime) / 1000 : 0;
    var nextDrops = {};
    inspectData.classes.forEach(function (item) {
      nextDrops[item.queue] = item.dropped;
      var sliceName = item.slice;
      var row = document.createElement("tr");
      var target = sliceName ? chip(sliceByName(sliceName), "queue " + item.queue) : document.createTextNode(item.queue === 0 ? "default queue" : "queue " + item.queue);
      var rate = item.rate_bps === item.ceil_bps ? mbps(item.rate_bps / 1000) + " Mbps" : mbps(item.rate_bps / 1000) + " to " + mbps(item.ceil_bps / 1000) + " Mbps";
      var delta = previousDrops[item.queue] !== undefined && elapsed > 0 ? Math.max(0, Math.round((item.dropped - previousDrops[item.queue]) / elapsed)) : 0;
      if (sliceName) { dropRates[sliceName] = delta; }
      row.appendChild(cell(String(item.queue)));
      row.appendChild(cell(target));
      row.appendChild(cell(rate));
      row.appendChild(cell(humanBytes(item.sent_bytes) + " · " + item.sent_packets.toLocaleString() + " pkts"));
      row.appendChild(cell(String(item.backlog_packets) + " pkts"));
      row.appendChild(cell(item.dropped.toLocaleString() + (delta ? " (+" + delta + "/s)" : "")));
      body.appendChild(row);
    });
    previousDrops = nextDrops;
    previousDropTime = now;
  }

  function renderFlows(snapshot) {
    var body = byId("flows-body");
    body.textContent = "";
    var live = snapshot.run.live;
    var flows = live && live.flows ? live.flows : [];
    byId("flows-empty").hidden = flows.length > 0;
    var now = live ? live.t_rel : 0;
    flows.forEach(function (flow) {
      var slice = sliceByName(flow.slice);
      var finished = live.state === "finished" || live.state === "stopped";
      var state = finished || now >= flow.start + flow.duration ? "finished" : (now >= flow.start ? "sending" : "waiting");
      var row = document.createElement("tr");
      if (state === "sending") { row.className = "hit"; }
      row.appendChild(cell(flow.id));
      row.appendChild(cell(hostTitle(flow.src) + " → " + hostTitle(flow.dst)));
      row.appendChild(cell(flow.protocol.toUpperCase() + " to port " + flow.port));
      row.appendChild(cell(chip(slice, "queue " + flow.queue)));
      row.appendChild(cell(flow.rate_mbps ? flow.rate_mbps + " Mbps" : "as fast as allowed"));
      row.appendChild(cell(flow.start + " s to " + (flow.start + flow.duration) + " s"));
      row.appendChild(cell(state));
      body.appendChild(row);
    });
  }

  function ensureAllocationChart() {
    if (!model()) { return; }
    var signature = model().slices.map(function (slice) { return slice.name + slice.color; }).join(",");
    if (allocationChart && signature === chartSignature) { return; }
    if (allocationChart) { allocationChart.destroy(); }
    chartSignature = signature;
    var theme = { text: getComputedStyle(document.documentElement).getPropertyValue("--text-2").trim(), grid: getComputedStyle(document.documentElement).getPropertyValue("--line").trim() };
    allocationChart = new Chart(byId("chart-allocation"), {
      type: "line",
      data: {
        datasets: model().slices.map(function (slice) {
          return {
            label: slice.label, data: [], borderColor: slice.color, backgroundColor: slice.color + "cc",
            fill: true, stepped: "before", pointRadius: 0, borderWidth: 1
          };
        })
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        scales: {
          x: { type: "linear", title: { display: true, text: "Seconds since run start", color: theme.text }, ticks: { color: theme.text }, grid: { color: theme.grid } },
          y: { stacked: true, beginAtZero: true, title: { display: true, text: "Allocated (Mbps)", color: theme.text }, ticks: { color: theme.text }, grid: { color: theme.grid } }
        },
        plugins: { legend: { labels: { color: theme.text, boxWidth: 14 } } }
      }
    });
  }

  function renderAllocationChart() {
    ensureAllocationChart();
    if (!allocationChart) { return; }
    var points = App.points();
    model().slices.forEach(function (slice, index) {
      allocationChart.data.datasets[index].data = (points["a_" + slice.name] || []).slice();
    });
    allocationChart.update("none");
  }

  function renderArchitecture(snapshot) {
    var svg = byId("architecture");
    svg.textContent = "";
    if (!model()) { return; }
    node("rect", { x: 0, y: 0, width: 900, height: 330, rx: 14, "class": "pt-canvas" }, svg);
    var left = model().network.hosts.filter(function (host) { return host.side === "left"; }).length;
    var right = model().network.hosts.length - left;
    function box(x, y, w, h, title, lines, className) {
      node("rect", { x: x, y: y, width: w, height: h, rx: 12, "class": "pipe-box " + (className || "") }, svg);
      text(svg, x + w / 2, y + 24, title, "pt-name", "middle");
      lines.forEach(function (line, index) { text(svg, x + w / 2, y + 44 + index * 16, line, "pipe-small", "middle"); });
    }
    function arrow(x1, y1, x2, y2, label, dashed) {
      var path = node("path", { d: "M" + x1 + "," + y1 + " L" + x2 + "," + y2, "class": "pipe-arrow" + (dashed ? " dashed" : "") }, svg);
      path.style.stroke = "var(--text-2)";
      path.style.strokeWidth = 2;
      if (label) { text(svg, (x1 + x2) / 2, (y1 + y2) / 2 - 6, label, "pipe-small", "middle"); }
    }
    box(20, 190, 150, 100, "Senders", [left + " devices", "Mininet hosts", "iperf3 and ping"]);
    box(250, 190, 120, 100, "Switch s1", ["Open vSwitch", "classify and", "queue per slice"], "hot");
    box(530, 190, 120, 100, "Switch s2", ["Open vSwitch", "forwards to", "receivers"]);
    box(730, 190, 150, 100, "Receivers", [right + " devices", "Mininet hosts", "iperf3 servers"]);
    box(310, 30, 250, 84, "Ryu controller", ["OpenFlow 1.3 rules and statistics", "adaptive algorithm decide()", "changes queue rates"], "hot");
    box(660, 30, 220, 84, "Dashboard (Flask)", ["starts and supervises the controller", "runs scenarios, streams data"]);
    arrow(170, 240, 250, 240, "packets");
    arrow(370, 240, 530, 240, snapshot ? mbps(snapshot.capacity_kbps) + " Mbps bottleneck" : "bottleneck");
    arrow(650, 240, 730, 240, "packets");
    arrow(400, 114, 330, 190, "OpenFlow", true);
    arrow(470, 114, 570, 190, "OpenFlow", true);
    arrow(560, 72, 660, 72, "REST", true);
    text(svg, 450, 316, "Every number on every tab comes from this running system.", "pipe-small", "middle");
  }

  function renderFacts(snapshot) {
    var holder = byId("live-facts");
    holder.textContent = "";
    var controller = snapshot.controller.state;
    var rules = inspectData.flows.filter(function (flow) { return flow.queue !== null; }).length;
    var facts = [
      ["Controller", snapshot.controller.reachable ? "connected" : "offline"],
      ["Switches", controller ? controller.switches.length + " of 2 connected" : "0 of 2"],
      ["Mode", controller ? controller.mode : "—"],
      ["Devices", model() ? String(model().network.hosts.length) : "—"],
      ["Slices", model() ? String(model().slices.length) : "—"],
      ["Link", mbps(snapshot.capacity_kbps) + " Mbps"],
      ["Classifying rules", rules ? String(rules) : "0"],
      ["Reallocations this run", controller ? String(controller.events_count) : "—"]
    ];
    facts.forEach(function (fact) {
      var item = document.createElement("div");
      item.className = "fact";
      var label = document.createElement("span");
      label.textContent = fact[0];
      var value = document.createElement("b");
      value.textContent = fact[1];
      item.appendChild(label);
      item.appendChild(value);
      holder.appendChild(item);
    });
  }

  function renderAll(snapshot) {
    if (!model()) { return; }
    var view = App.view();
    if (view === "slicing") {
      renderPipeline(snapshot);
      renderSteps(snapshot);
      renderDecision(snapshot);
      renderRules();
      renderQueues();
      renderFlows(snapshot);
      renderAllocationChart();
    } else if (view === "guide") {
      renderArchitecture(snapshot);
      renderFacts(snapshot);
    }
  }

  function poll() {
    var view = App.view();
    if (view !== "slicing" && view !== "guide") { return; }
    App.api("/api/inspect").then(function (payload) {
      inspectData = payload;
      var snapshot = App.snapshot();
      if (snapshot) { renderAll(snapshot); }
    }).catch(function () {});
  }

  function startPolling() {
    if (timer) { return; }
    poll();
    timer = setInterval(poll, INSPECT_INTERVAL_MS);
  }

  function stopPolling() {
    if (timer) { clearInterval(timer); timer = null; }
  }

  function init() {
    App.onSnapshot(function (snapshot) {
      var now = Date.now();
      if (now - lastRender < 400) { return; }
      lastRender = now;
      renderAll(snapshot);
    });
    App.onView(function (view) {
      if (view === "slicing" || view === "guide") {
        startPolling();
        var snapshot = App.snapshot();
        if (snapshot) { renderAll(snapshot); }
      } else {
        stopPolling();
      }
    });
    if (App.view() === "slicing" || App.view() === "guide") { startPolling(); }
  }

  window.Slicing = { init: init };
  document.addEventListener("DOMContentLoaded", function () { setTimeout(init, 0); });
})();
