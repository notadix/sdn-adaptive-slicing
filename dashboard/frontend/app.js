(function () {
  "use strict";

  var HISTORY_SECONDS = 90;
  var STALL_MS = 6000;

  var state = {
    snapshot: null,
    busy: false,
    streamUp: false,
    reconnected: false,
    lastSnapshotAt: 0,
    model: null,
    modelSignature: null,
    loadingModel: false,
    scenarios: [],
    runChoice: null,
    chartBase: null,
    lastSampleT: 0,
    runKey: null,
    lastEventT: 0,
    points: {},
    lastRunState: "idle",
    adhocId: null,
    adhocTitle: null,
    view: "live"
  };

  var listeners = [];
  var charts = {};

  function byId(id) { return document.getElementById(id); }
  function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function mbps(kbps) { return (kbps / 1000).toFixed(2); }

  function formatOrDash(value, digits) {
    if (value === null || value === undefined || isNaN(value)) { return "—"; }
    return Number(value).toFixed(digits);
  }

  function slices() { return state.model ? state.model.slices : []; }

  function sliceInfo(name) {
    var list = slices();
    for (var index = 0; index < list.length; index++) {
      if (list[index].name === name) { return list[index]; }
    }
    return { name: name, label: name, color: "#8a93a0" };
  }

  function toast(message, kind) {
    var node = document.createElement("div");
    node.className = "toast";
    node.dataset.kind = kind || "info";
    node.textContent = message;
    byId("toasts").appendChild(node);
    setTimeout(function () { node.remove(); }, kind === "error" ? 8000 : 3500);
  }

  function api(path, body, method) {
    var options = { method: method || (body === undefined ? "GET" : "POST"), headers: {} };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    return fetch(path, options).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (payload) {
        if (!response.ok || payload.ok === false) {
          var failure = new Error(payload.error || ("request failed (" + response.status + ")"));
          failure.errors = payload.errors || [failure.message];
          throw failure;
        }
        return payload;
      });
    });
  }

  function buildAllocationStack() {
    var stack = byId("stack");
    stack.querySelectorAll(".seg").forEach(function (node) { node.remove(); });
    var marker = byId("floor-marker");
    var list = slices();
    list.forEach(function (slice, index) {
      var seg = document.createElement("div");
      seg.className = "seg";
      seg.dataset.slice = slice.name;
      seg.style.background = slice.color;
      seg.style.width = (100 / list.length).toFixed(2) + "%";
      if (index === 0) { seg.classList.add("first"); }
      if (index === list.length - 1) { seg.classList.add("last"); }
      seg.appendChild(document.createElement("span"));
      stack.insertBefore(seg, marker);
    });
    var priority = list.filter(function (slice) { return slice.priority; })[0];
    byId("floor-label").textContent = priority ? priority.label + " floor" : "Priority floor";
    marker.style.display = priority && list[0] && priority.name === list[0].name ? "" : "none";
  }

  function buildSliceRows() {
    var container = byId("slice-rows");
    container.textContent = "";
    slices().forEach(function (slice) {
      var row = document.createElement("div");
      row.className = "slice-row";
      row.dataset.slice = slice.name;
      var name = document.createElement("div");
      name.className = "slice-name";
      var swatch = document.createElement("i");
      swatch.style.background = slice.color;
      name.appendChild(swatch);
      name.appendChild(document.createTextNode(slice.label));
      var bar = document.createElement("div");
      bar.className = "util-bar";
      bar.setAttribute("aria-hidden", "true");
      var fill = document.createElement("span");
      fill.style.background = slice.color;
      bar.appendChild(fill);
      var values = document.createElement("div");
      values.className = "slice-values";
      values.innerHTML = '<b data-role="alloc">—</b> <small>Mbps allocated</small> &middot; <span data-role="thr">—</span> <small>Mbps used</small>';
      row.appendChild(name);
      row.appendChild(bar);
      row.appendChild(values);
      container.appendChild(row);
    });
  }

  function chartTheme() { return { text: cssVar("--text-2"), grid: cssVar("--line") }; }

  function lineDataset(label, color, dashed) {
    return {
      label: label, data: [], borderColor: color, backgroundColor: color, borderWidth: dashed ? 1.5 : 2.4,
      borderDash: dashed ? [6, 5] : [], pointRadius: 0, tension: 0.25, stepped: dashed ? "before" : false
    };
  }

  function baseOptions(xTitle, yTitle) {
    var theme = chartTheme();
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: "nearest", intersect: false },
      plugins: { legend: { labels: { color: theme.text, boxWidth: 14, font: { size: 13 } } } },
      scales: {
        x: {
          type: "linear",
          title: { display: true, text: xTitle, color: theme.text, font: { size: 13 } },
          ticks: { color: theme.text, font: { size: 12 } },
          grid: { color: theme.grid }
        },
        y: {
          beginAtZero: true,
          title: { display: true, text: yTitle, color: theme.text, font: { size: 13 } },
          ticks: { color: theme.text, font: { size: 12 } },
          grid: { color: theme.grid }
        }
      }
    };
  }

  function buildThroughputChart() {
    if (charts.throughput) { charts.throughput.destroy(); }
    var list = slices();
    var sets = list.map(function (slice) { return lineDataset(slice.label + " used", slice.color, false); })
      .concat(list.map(function (slice) { return lineDataset(slice.label + " allocated", slice.color, true); }));
    charts.throughput = new Chart(byId("chart-throughput"), {
      type: "line",
      data: { datasets: sets },
      options: baseOptions("Seconds since run start", "Mbps")
    });
  }

  function buildStaticCharts() {
    charts.latency = new Chart(byId("chart-latency"), {
      type: "line",
      data: { datasets: [lineDataset("RTT", cssVar("--accent"), false)] },
      options: baseOptions("Seconds since traffic start", "RTT (ms)")
    });
    charts.comparison = new Chart(byId("chart-comparison"), {
      type: "line",
      data: { datasets: [lineDataset("Static", cssVar("--text-2"), false), lineDataset("Adaptive", cssVar("--accent"), false)] },
      options: baseOptions("Seconds since traffic start", "Mean RTT (ms)")
    });
  }

  function retheme() {
    var theme = chartTheme();
    Object.keys(charts).forEach(function (key) {
      var chart = charts[key];
      ["x", "y"].forEach(function (axis) {
        chart.options.scales[axis].ticks.color = theme.text;
        chart.options.scales[axis].grid.color = theme.grid;
        chart.options.scales[axis].title.color = theme.text;
      });
      chart.options.plugins.legend.labels.color = theme.text;
    });
    charts.latency.data.datasets[0].borderColor = cssVar("--accent");
    charts.comparison.data.datasets[0].borderColor = cssVar("--text-2");
    charts.comparison.data.datasets[1].borderColor = cssVar("--accent");
    Object.keys(charts).forEach(function (key) { charts[key].update("none"); });
  }

  function resetSeries() {
    state.chartBase = null;
    state.lastSampleT = 0;
    state.lastEventT = 0;
    state.points = {};
    slices().forEach(function (slice) {
      state.points[slice.name] = [];
      state.points["a_" + slice.name] = [];
    });
  }

  function addSample(sample) {
    if (sample.t <= state.lastSampleT) { return; }
    state.lastSampleT = sample.t;
    if (state.chartBase === null) { state.chartBase = sample.t; }
    var x = sample.t - state.chartBase;
    slices().forEach(function (slice) {
      if (!state.points[slice.name]) { return; }
      state.points[slice.name].push({ x: x, y: (sample.throughput_kbps[slice.name] || 0) / 1000 });
      state.points["a_" + slice.name].push({ x: x, y: (sample.allocation_kbps[slice.name] || 0) / 1000 });
    });
    Object.keys(state.points).forEach(function (key) {
      var points = state.points[key];
      while (points.length && points[0].x < x - HISTORY_SECONDS) { points.shift(); }
    });
  }

  function renderThroughputChart() {
    var datasets = charts.throughput.data.datasets;
    var list = slices();
    list.forEach(function (slice, index) {
      datasets[index].data = (state.points[slice.name] || []).slice();
      datasets[index + list.length].data = (state.points["a_" + slice.name] || []).slice();
    });
    charts.throughput.update("none");
  }

  function renderLatencyChart(live) {
    var points = live && live.rtt_recent ? live.rtt_recent.map(function (pair) { return { x: pair[0], y: pair[1] }; }) : [];
    charts.latency.data.datasets[0].data = points;
    charts.latency.update("none");
  }

  function renderAllocation(controller, snapshot) {
    var capacity = snapshot.capacity_kbps;
    var allocation = controller ? controller.allocation_kbps : snapshot.base_kbps;
    var latest = controller && controller.latest;
    slices().forEach(function (slice) {
      var value = allocation[slice.name];
      if (value === undefined) { return; }
      var seg = document.querySelector('.seg[data-slice="' + slice.name + '"]');
      if (seg) {
        seg.style.width = (100 * value / capacity).toFixed(2) + "%";
        seg.firstElementChild.textContent = mbps(value);
      }
      var row = document.querySelector('.slice-row[data-slice="' + slice.name + '"]');
      if (!row) { return; }
      row.querySelector('[data-role="alloc"]').textContent = mbps(value);
      var used = latest ? (latest.smoothed_kbps[slice.name] || 0) : 0;
      row.querySelector('[data-role="thr"]').textContent = latest ? mbps(used) : "—";
      row.querySelector(".util-bar span").style.width = Math.min(100, 100 * used / value).toFixed(1) + "%";
    });
    var priority = slices().filter(function (slice) { return slice.priority; })[0];
    if (priority) {
      byId("floor-marker").style.left = (100 * snapshot.floor_kbps[priority.name] / capacity).toFixed(2) + "%";
    }
    byId("stack").setAttribute(
      "aria-label",
      "Allocated bandwidth: " + slices().map(function (s) { return s.label + " " + mbps(allocation[s.name] || 0) + " Mbps"; }).join(", ")
    );
  }

  function renderMetrics(snapshot) {
    var live = snapshot.run.live;
    var controller = snapshot.controller.state;
    byId("m-rtt").textContent = formatOrDash(live && live.rtt_last_ms, 2);
    byId("m-rtt-mean").textContent = formatOrDash(live && live.rtt_mean_ms, 2);
    byId("m-rtt-p95").textContent = formatOrDash(live && live.rtt_p95_ms, 2);
    byId("m-jitter").textContent = formatOrDash(live && live.jitter_ms, 3);
    byId("m-loss").textContent = formatOrDash(live && live.loss_pct, 1);
    byId("m-events").textContent = controller && live ? String(controller.events_count) : "—";
    var probe = live && live.probe ? live.probe[0].toUpperCase() + " → " + live.probe[1].toUpperCase() : "";
    byId("probe-label").textContent = probe ? "probe " + probe : "";
    byId("latency-probe").textContent = probe ? "ping " + probe : "probe ping";
  }

  function pad(number) { return number < 10 ? "0" + number : String(number); }

  function clock(seconds) {
    var date = new Date(seconds * 1000);
    return pad(date.getHours()) + ":" + pad(date.getMinutes()) + ":" + pad(date.getSeconds());
  }

  function renderEvents(controller) {
    var body = byId("events-body");
    var events = controller ? controller.events_tail : [];
    byId("events-empty").hidden = events.length > 0;
    var newest = events.length ? events[events.length - 1].t : 0;
    if (newest === state.lastEventT && body.children.length === events.length) { return; }
    var previous = state.lastEventT;
    body.textContent = "";
    events.slice().reverse().forEach(function (event) {
      var row = document.createElement("tr");
      if (event.t > previous && previous !== 0) { row.className = "fresh"; }
      [clock(event.t), sliceInfo(event.source).label, sliceInfo(event.target).label, mbps(event.moved_kbps) + " Mbps", event.reason]
        .forEach(function (value) {
          var cell = document.createElement("td");
          cell.textContent = value;
          row.appendChild(cell);
        });
      body.appendChild(row);
    });
    state.lastEventT = newest;
  }

  function setPill(stateName, content) {
    byId("pill-connection").dataset.state = stateName;
    byId("connection-text").textContent = content;
  }

  function setBanner(kind, content) {
    var banner = byId("banner");
    banner.hidden = !content;
    banner.dataset.kind = kind || "info";
    banner.textContent = content || "";
  }

  function renderStatus(snapshot) {
    var controller = snapshot.controller;
    var run = snapshot.run;
    var controllerState = controller.state;
    byId("status-capacity").textContent = mbps(snapshot.capacity_kbps) + " Mbps";
    byId("status-mode").textContent = controllerState ? controllerState.mode : "—";
    var title = run.live && run.live.title ? run.live.title : (run.requested ? run.requested.scenario : null);
    byId("status-scenario").textContent = title && run.state !== "idle" ? title : "None";

    var queue = run.queue && run.queue.total > 1 && run.active
      ? " (run " + (run.queue.index + 1) + " of " + run.queue.total + ": " + run.queue.modes[run.queue.index] + ")"
      : "";

    if (!controller.reachable) {
      setPill("down", "Controller offline");
      setBanner("warn", controller.supervisor && controller.supervisor.wanted
        ? "The controller is starting or restarting; this page reconnects automatically."
        : "The controller is stopped. Open the Design tab and press Restart controller.");
      return;
    }
    if (run.state === "error") {
      setPill("down", "Run failed");
      setBanner("error", "Scenario failed: " + (run.error || "unknown error"));
    } else if (run.state === "starting") {
      setPill("warn", "Starting");
      setBanner("info", "Starting the emulation" + queue + ": building the topology and waiting for the controller.");
    } else if (run.state === "running") {
      setPill("live", "Live" + queue);
      setBanner("", "");
    } else if (run.state === "finished") {
      setPill("idle", "Run finished");
      setBanner("info", "Run finished. The results stay on screen until you start another run or press Reset.");
    } else if (run.state === "stopped") {
      setPill("idle", "Stopped");
      setBanner("info", "The run was stopped.");
    } else {
      setPill("idle", "Idle");
      setBanner("info", "Idle: no emulation is running. Pick a scenario to start one.");
    }
  }

  function renderControls(snapshot) {
    var active = snapshot.run.active;
    var reachable = snapshot.controller.reachable;
    var locked = state.busy || active || !reachable;
    var controllerState = snapshot.controller.state;
    if (state.runChoice === null && controllerState) { state.runChoice = controllerState.mode; }
    document.querySelectorAll("#mode-switch button").forEach(function (button) {
      button.setAttribute("aria-checked", button.dataset.mode === state.runChoice ? "true" : "false");
      button.disabled = locked;
    });
    byId("mode-hint").textContent = state.runChoice === "both"
      ? "Runs the scenario twice, static then adaptive, and overlays the latency of both."
      : (state.runChoice === "static" ? "Fixed bandwidth split that never changes." : "Bandwidth moves from idle slices to congested ones.");
    var requested = snapshot.run.requested ? snapshot.run.requested.scenario : null;
    document.querySelectorAll(".scenario").forEach(function (button) {
      button.disabled = locked || button.dataset.valid === "false";
      button.dataset.active = active && button.dataset.id === requested ? "true" : "false";
    });
    document.querySelectorAll(".scenario-delete").forEach(function (button) { button.disabled = locked; });
    byId("button-stop").disabled = !active || state.busy;
    byId("button-reset").disabled = !reachable || state.busy;

    var progress = byId("progress");
    var live = snapshot.run.live;
    if (active && live && live.duration_s) {
      progress.hidden = false;
      byId("progress-fill").style.width = (Math.min(1, live.t_rel / live.duration_s) * 100).toFixed(1) + "%";
      byId("progress-text").textContent = Math.min(live.t_rel, live.duration_s).toFixed(0) + " s of " + live.duration_s + " s";
    } else {
      progress.hidden = true;
    }
  }

  function modelSignature(controllerState) {
    if (!controllerState || !controllerState.slices) { return null; }
    var hosts = controllerState.network
      ? controllerState.network.hosts.map(function (h) { return h.name + h.side + h.slice; }).join(",")
      : "";
    return controllerState.slices.map(function (s) { return s.name + s.color + s.label; }).join(",") +
      "|" + controllerState.capacity_kbps + "|" + hosts;
  }

  function render(snapshot) {
    state.snapshot = snapshot;
    if (snapshot.stream_error) { return; }
    var controller = snapshot.controller.state;
    var run = snapshot.run;

    var signature = modelSignature(controller);
    if (signature && signature !== state.modelSignature && !state.loadingModel) {
      loadModel();
      return;
    }
    if (!state.model) { return; }

    var key = run.requested ? String(run.requested.started_at) : "none";
    if (key !== state.runKey) {
      state.runKey = key;
      resetSeries();
    }
    if (controller && controller.latest) {
      if (controller.latest.t < state.lastSampleT) { resetSeries(); }
      addSample(controller.latest);
    } else if (controller && !controller.latest && state.lastSampleT !== 0 && controller.events_count === 0) {
      resetSeries();
    }
    renderStatus(snapshot);
    renderControls(snapshot);
    renderAllocation(controller, snapshot);
    Topology.render(controller, snapshot.capacity_kbps);
    renderMetrics(snapshot);
    renderEvents(controller);
    renderThroughputChart();
    renderLatencyChart(run.live);

    if (run.state === "finished" && state.lastRunState !== "finished" && run.requested &&
        run.requested.modes && run.requested.modes.length > 1) {
      selectComparison(run.requested.scenario);
    }
    if ((run.state === "finished" || run.state === "stopped" || run.state === "error") &&
        (state.lastRunState === "running" || state.lastRunState === "starting")) {
      loadScenarios();
    }
    state.lastRunState = run.state;
    listeners.forEach(function (listener) { listener(snapshot); });
  }

  function loadModel() {
    state.loadingModel = true;
    return api("/api/network").then(function (payload) {
      state.model = payload;
      Topology.build(payload);
      buildAllocationStack();
      buildSliceRows();
      buildThroughputChart();
      resetSeries();
      byId("status-capacity").textContent = mbps(payload.capacity_kbps) + " Mbps";
      if (window.Designer) { Designer.setModel(payload); }
      return loadScenarios();
    }).then(function () {
      return api("/api/status");
    }).then(function (snapshot) {
      state.modelSignature = modelSignature(snapshot.controller.state);
      state.loadingModel = false;
      render(snapshot);
    }).catch(function (problem) {
      state.loadingModel = false;
      setBanner("error", "Could not load the network: " + problem.message);
    });
  }

  function backfill() {
    api("/api/history?since=0").then(function (payload) {
      (payload.samples || []).slice(-HISTORY_SECONDS).forEach(addSample);
      if (state.snapshot && state.model) { renderThroughputChart(); }
    }).catch(function () {});
  }

  function connect() {
    var source = new EventSource("/api/stream");
    source.addEventListener("snapshot", function (event) {
      state.lastSnapshotAt = Date.now();
      if (!state.streamUp || state.reconnected) {
        state.streamUp = true;
        state.reconnected = false;
        backfill();
      }
      try {
        render(JSON.parse(event.data));
      } catch (problem) {
        toast("Could not display the latest update: " + problem.message, "error");
      }
    });
    source.onerror = function () {
      state.streamUp = false;
      state.reconnected = true;
      setPill("down", "Reconnecting");
      setBanner("error", "Lost connection to the dashboard backend. Reconnecting automatically.");
    };
  }

  function watchStall() {
    setInterval(function () {
      if (state.streamUp && Date.now() - state.lastSnapshotAt > STALL_MS) { setPill("warn", "Stream stalled"); }
    }, 2000);
  }

  function runAction(promiseFactory, successMessage) {
    if (state.busy) { return Promise.resolve(); }
    state.busy = true;
    if (state.snapshot) { renderControls(state.snapshot); }
    return promiseFactory().then(function (result) {
      if (successMessage) { toast(successMessage, "success"); }
      return result;
    }).catch(function (problem) {
      toast(problem.message, "error");
    }).then(function () {
      state.busy = false;
      return api("/api/status").then(render).catch(function () {});
    });
  }

  function startRun(request, successMessage, onFailure) {
    return runAction(function () {
      resetSeries();
      return api("/api/scenario", request).catch(function (problem) {
        if (onFailure) { onFailure(problem); }
        throw problem;
      });
    }, successMessage);
  }

  function buildScenarioButtons() {
    var container = byId("scenario-list");
    container.textContent = "";
    state.scenarios.forEach(function (item) {
      var wrap = document.createElement("div");
      wrap.className = "scenario-wrap";
      var button = document.createElement("button");
      button.type = "button";
      button.className = "scenario";
      button.dataset.id = item.id;
      button.dataset.valid = item.valid ? "true" : "false";
      button.title = item.valid ? item.description : "Does not fit the current network: " + item.problems.join("; ");
      var title = document.createElement("strong");
      title.textContent = item.title + (item.custom ? " · saved" : "");
      var detail = document.createElement("span");
      detail.textContent = item.valid
        ? item.duration_s + " s · " + (item.description || item.flows.length + " flows")
        : "Unavailable: needs hosts or slices that are not in the current network";
      button.appendChild(title);
      button.appendChild(detail);
      button.addEventListener("click", function () {
        var mode = state.runChoice;
        if (!mode) { toast("Controller is not ready yet.", "error"); return; }
        var label = mode === "both"
          ? "Comparing static and adaptive on " + item.title
          : "Started " + item.title + " in " + mode + " mode";
        startRun({ scenario: item.id, mode: mode }, label);
      });
      wrap.appendChild(button);
      if (item.custom) {
        var remove = document.createElement("button");
        remove.type = "button";
        remove.className = "scenario-delete";
        remove.setAttribute("aria-label", "Delete saved scenario " + item.title);
        remove.textContent = "×";
        remove.addEventListener("click", function () {
          runAction(function () {
            return api("/api/scenarios/custom/" + encodeURIComponent(item.id), undefined, "DELETE").then(loadScenarios);
          }, "Deleted " + item.title);
        });
        wrap.appendChild(remove);
      }
      container.appendChild(wrap);
    });
  }

  function loadScenarios() {
    return api("/api/scenarios").then(function (payload) {
      state.scenarios = payload.scenarios;
      buildScenarioButtons();
      fillComparisonSelect();
      if (window.Designer) { Designer.setScenarios(payload.scenarios); }
      if (state.snapshot) { renderControls(state.snapshot); }
    }).catch(function (problem) {
      toast("Could not load scenarios: " + problem.message, "error");
    });
  }

  function fillComparisonSelect(forcedId) {
    var select = byId("comparison-select");
    if (forcedId) { state.adhocId = forcedId; }
    var previous = forcedId || select.value || state.adhocId || (state.scenarios[0] && state.scenarios[0].id);
    select.textContent = "";
    var ids = state.scenarios.map(function (item) { return item.id; });
    state.scenarios.forEach(function (item) {
      var option = document.createElement("option");
      option.value = item.id;
      option.textContent = item.title;
      select.appendChild(option);
    });
    if (state.adhocId && ids.indexOf(state.adhocId) < 0) {
      var extra = document.createElement("option");
      extra.value = state.adhocId;
      extra.textContent = state.adhocTitle || state.adhocId;
      select.appendChild(extra);
    }
    if (previous) { select.value = previous; }
  }

  function selectComparison(scenarioId) {
    var live = state.snapshot && state.snapshot.run.live;
    if (live && live.title) { state.adhocTitle = live.title; }
    fillComparisonSelect(scenarioId);
    loadComparison();
  }

  function loadComparison() {
    var scenario = byId("comparison-select").value;
    if (!scenario) { return; }
    api("/api/comparison?scenario=" + encodeURIComponent(scenario)).then(function (payload) {
      var modes = payload.modes || {};
      var statsBox = byId("compare-stats");
      statsBox.textContent = "";
      byId("comparison-empty").hidden = Boolean(payload.available);
      byId("comparison-source").textContent = payload.available ? "from " + payload.source : "";
      ["static", "adaptive"].forEach(function (mode, index) {
        var data = payload.available ? modes[mode] : null;
        charts.comparison.data.datasets[index].data = data
          ? data.series.map(function (pair) { return { x: pair[0], y: pair[1] }; })
          : [];
        if (!data) { return; }
        var box = document.createElement("div");
        box.className = "compare-stat";
        box.innerHTML = "<span></span><b></b> <small></small>";
        box.firstChild.textContent = mode.charAt(0).toUpperCase() + mode.slice(1) + " (" + data.runs +
          (data.runs === 1 ? " run)" : " runs)");
        box.children[1].textContent = data.rtt_mean_ms.toFixed(2) + " ms mean";
        box.lastChild.textContent = "p95 " + data.rtt_p95_ms.toFixed(2) + " ms · loss " +
          data.udp_loss_pct.toFixed(1) + "% · jitter " + data.jitter_ms.toFixed(2) + " ms";
        statsBox.appendChild(box);
      });
      charts.comparison.update("none");
    }).catch(function (problem) {
      toast("Could not load comparison: " + problem.message, "error");
    });
  }

  var VIEWS = ["live", "slicing", "design", "guide"];
  var viewListeners = [];

  function switchView(name) {
    if (VIEWS.indexOf(name) < 0) { name = "live"; }
    state.view = name;
    VIEWS.forEach(function (view) {
      byId("view-" + view).hidden = view !== name;
      byId("tab-" + view).setAttribute("aria-selected", view === name ? "true" : "false");
    });
    if (name === "live") {
      Object.keys(charts).forEach(function (key) { charts[key].resize(); });
    }
    viewListeners.forEach(function (listener) { listener(name); });
    try { localStorage.setItem("view", name); } catch (problem) {}
  }

  function bindControls() {
    document.querySelectorAll("#mode-switch button").forEach(function (button) {
      button.addEventListener("click", function () {
        var mode = button.dataset.mode;
        if (mode === state.runChoice) { return; }
        if (mode === "both") {
          state.runChoice = "both";
          if (state.snapshot) { renderControls(state.snapshot); }
          return;
        }
        runAction(function () {
          return api("/api/mode", { mode: mode }).then(function () { state.runChoice = mode; });
        }, "Mode set to " + mode);
      });
    });
    byId("button-stop").addEventListener("click", function () {
      runAction(function () { return api("/api/stop", {}); }, "Run stopped");
    });
    byId("button-reset").addEventListener("click", function () {
      runAction(function () {
        resetSeries();
        return api("/api/reset", {});
      }, "Display and allocation reset");
    });
    byId("comparison-select").addEventListener("change", loadComparison);
    document.querySelectorAll(".tabs button").forEach(function (tab) {
      tab.addEventListener("click", function () { switchView(tab.dataset.view); });
    });
    byId("theme-toggle").addEventListener("click", function () {
      var current = document.documentElement.dataset.theme;
      if (!current) { current = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"; }
      var next = current === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem("theme", next); } catch (problem) {}
      retheme();
    });
  }

  function restorePreferences() {
    try {
      var saved = localStorage.getItem("theme");
      if (saved === "dark" || saved === "light") { document.documentElement.dataset.theme = saved; }
    } catch (problem) {}
  }

  function init() {
    restorePreferences();
    buildStaticCharts();
    bindControls();
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", retheme);
    loadModel().then(function () {
      if (byId("comparison-select").value) { loadComparison(); }
    });
    connect();
    watchStall();
    if (window.Designer) { Designer.init(); }
    try {
      var saved = localStorage.getItem("view");
      if (saved && saved !== "live") { switchView(saved); }
    } catch (problem) {}
  }

  window.App = {
    api: api,
    toast: toast,
    runAction: runAction,
    startRun: startRun,
    loadModel: loadModel,
    loadScenarios: loadScenarios,
    model: function () { return state.model; },
    scenarios: function () { return state.scenarios; },
    snapshot: function () { return state.snapshot; },
    isBusy: function () { return state.busy; },
    onSnapshot: function (listener) { listeners.push(listener); },
    onView: function (listener) { viewListeners.push(listener); },
    view: function () { return state.view; },
    points: function () { return state.points; },
    showLive: function () { switchView("live"); },
    showView: switchView
  };

  document.addEventListener("DOMContentLoaded", init);
})();
