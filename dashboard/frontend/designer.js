(function () {
  "use strict";

  var PALETTE = ["#e5322d", "#0a6cff", "#e08600", "#7b3fe4", "#1f9d4a", "#d6336c", "#0b7285"];

  var PARAMS = [
    { key: "high_threshold", label: "Congested above", unit: "% used", scale: 100, min: 5, max: 100, step: 1,
      help: "A slice using more than this share of its bandwidth is congested." },
    { key: "low_threshold", label: "Idle below", unit: "% used", scale: 100, min: 0, max: 95, step: 1,
      help: "A slice using less than this share can give bandwidth away." },
    { key: "step_fraction", label: "Move per step", unit: "% of link", scale: 100, min: 1, max: 50, step: 1,
      help: "Bandwidth moved at each reallocation." },
    { key: "cooldown_s", label: "Cooldown", unit: "seconds", scale: 1, min: 0, max: 120, step: 0.5,
      help: "Minimum time between two reallocations." },
    { key: "smoothing_window", label: "Smoothing", unit: "samples", scale: 1, min: 1, max: 20, step: 1,
      help: "Throughput is averaged over this many samples." },
    { key: "poll_interval_s", label: "Polling period", unit: "seconds", scale: 1, min: 0.2, max: 10, step: 0.1,
      help: "How often queue statistics are read." },
    { key: "priority_floor_fraction", label: "Priority slice floor", unit: "% of link", scale: 100, min: 1, max: 90, step: 1,
      help: "The priority slice never drops below this." },
    { key: "hard_floor_fraction", label: "Other slices floor", unit: "% of link", scale: 100, min: 1, max: 50, step: 1,
      help: "No other slice is ever starved below this." },
    { key: "min_move_kbps", label: "Smallest move", unit: "kbps", scale: 1, min: 1, max: 100000, step: 50,
      help: "Moves smaller than this are skipped." }
  ];

  var draft = null;
  var model = null;
  var scenarios = [];
  var flows = [];
  var initialised = false;
  var selectedHost = null;
  var armedType = null;

  function byId(id) { return document.getElementById(id); }

  function make(tag, props, children) {
    var element = document.createElement(tag);
    Object.keys(props || {}).forEach(function (key) {
      if (key === "text") { element.textContent = props[key]; }
      else if (key === "class") { element.className = props[key]; }
      else if (key === "value") { element.value = props[key]; }
      else if (key === "checked") { element.checked = props[key]; }
      else if (key === "disabled") { element.disabled = props[key]; }
      else { element.setAttribute(key, props[key]); }
    });
    (children || []).forEach(function (child) { element.appendChild(child); });
    return element;
  }

  function option(value, label) { return make("option", { value: value, text: label }); }
  function clone(value) { return JSON.parse(JSON.stringify(value)); }

  function showErrors(listId, messages) {
    var list = byId(listId);
    list.textContent = "";
    (messages || []).forEach(function (message) { list.appendChild(make("li", { text: message })); });
    list.hidden = !messages || messages.length === 0;
  }

  function failureToList(problem) {
    return problem.errors && problem.errors.length ? problem.errors : [problem.message];
  }

  function slugify(label, taken) {
    var base = label.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
    if (!base || !/^[a-z]/.test(base)) { base = "slice_" + base; }
    base = base.slice(0, 14).replace(/_+$/, "") || "slice";
    var name = base;
    var counter = 2;
    while (taken.indexOf(name) >= 0 || name.length < 2) {
      name = base.slice(0, 12) + "_" + counter;
      counter++;
    }
    return name;
  }

  function sliceList() { return draft.slicing.slices; }
  function hostNumber(name) { return parseInt(name.slice(1), 10); }
  function hostTitle(host) { return host.label ? host.name.toUpperCase() + " " + host.label : host.name.toUpperCase(); }

  function nextHostName() {
    var used = draft.network.hosts.map(function (host) { return hostNumber(host.name); });
    for (var number = 1; number <= model.limits.max_host_number; number++) {
      if (used.indexOf(number) < 0) { return "h" + number; }
    }
    return null;
  }

  function sliceSelect(selected, onChange) {
    var select = make("select");
    sliceList().forEach(function (slice) { select.appendChild(option(slice.name, slice.label)); });
    select.value = selected;
    select.addEventListener("change", function () { onChange(select.value); });
    return select;
  }

  function typeSelect(selected, onChange) {
    var select = make("select");
    Devices.types.forEach(function (type) { select.appendChild(option(type.id, type.label)); });
    select.value = selected || "pc";
    select.addEventListener("change", function () { onChange(select.value); });
    return select;
  }

  function normaliseHosts() {
    draft.network.hosts.forEach(function (host) {
      host.type = host.type || "pc";
      host.label = host.label || "";
    });
  }

  function moveToSide(host, side) {
    var count = draft.network.hosts.filter(function (item) { return item.side === side && item !== host; }).length;
    if (side !== host.side && count >= model.limits.max_hosts_per_side) {
      App.toast("The " + side + " side already has " + model.limits.max_hosts_per_side + " devices, which is the most it can hold.", "error");
      return false;
    }
    host.side = side;
    return true;
  }

  function changed() {
    renderHosts();
    renderFlows();
    Canvas.render();
    renderInspector();
  }

  function renderHosts() {
    var body = byId("host-rows");
    body.textContent = "";
    draft.network.hosts.forEach(function (host) {
      var side = make("select");
      side.appendChild(option("left", "Left (sender)"));
      side.appendChild(option("right", "Right (receiver)"));
      side.value = host.side;
      side.addEventListener("change", function () { moveToSide(host, side.value); changed(); });
      var label = make("input", { type: "text", value: host.label, maxlength: "24", placeholder: "name", "aria-label": "Name of " + host.name });
      label.addEventListener("change", function () { host.label = label.value.trim(); changed(); });
      var remove = make("button", { type: "button", class: "row-remove", "aria-label": "Remove " + host.name, text: "×" });
      remove.addEventListener("click", function () {
        draft.network.hosts = draft.network.hosts.filter(function (item) { return item !== host; });
        if (selectedHost === host.name) { selectedHost = null; }
        changed();
      });
      body.appendChild(make("tr", {}, [
        make("td", { text: host.name.toUpperCase() }),
        make("td", {}, [label]),
        make("td", {}, [typeSelect(host.type, function (value) { host.type = value; changed(); })]),
        make("td", {}, [side]),
        make("td", {}, [sliceSelect(host.slice, function (value) { host.slice = value; changed(); })]),
        make("td", { text: "10.0.0." + hostNumber(host.name) }),
        make("td", {}, [remove])
      ]));
    });
    byId("capacity-input").value = draft.slicing.link_capacity_kbps / 1000;
  }

  function renderPalette() {
    var palette = byId("palette");
    palette.textContent = "";
    var pointer = make("button", { type: "button", class: "palette-item", "aria-pressed": armedType === null ? "true" : "false", text: "Select / move" });
    pointer.addEventListener("click", function () { setArmed(null); });
    palette.appendChild(pointer);
    Devices.types.forEach(function (type) {
      var button = make("button", { type: "button", class: "palette-item", "aria-pressed": armedType === type.id ? "true" : "false" });
      var icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      icon.setAttribute("viewBox", "-40 -40 80 80");
      icon.setAttribute("width", "30");
      icon.setAttribute("height", "30");
      icon.setAttribute("aria-hidden", "true");
      var group = document.createElementNS("http://www.w3.org/2000/svg", "g");
      icon.appendChild(group);
      Devices.draw(group, type.id).classList.add("up");
      button.appendChild(icon);
      button.appendChild(make("span", { text: type.label }));
      button.addEventListener("click", function () { setArmed(armedType === type.id ? null : type.id); });
      palette.appendChild(button);
    });
    palette.appendChild(make("span", {
      class: "palette-hint",
      text: armedType ? "Click the left or right side of the canvas to place it. Esc cancels." : "Pick a device, then click the canvas."
    }));
  }

  function setArmed(type) {
    armedType = type;
    Canvas.setArmed(type);
    renderPalette();
  }

  function renderInspector() {
    var box = byId("inspector");
    box.textContent = "";
    var host = draft.network.hosts.filter(function (item) { return item.name === selectedHost; })[0];
    if (!host) {
      box.appendChild(make("h3", { text: "Device" }));
      box.appendChild(make("p", {
        class: "hint",
        text: "Click a device on the canvas to rename it, change its type, slice or side. Drag a device to reorder it or move it across."
      }));
      var left = draft.network.hosts.filter(function (item) { return item.side === "left"; }).length;
      box.appendChild(make("p", {
        class: "hint",
        text: left + " sender(s), " + (draft.network.hosts.length - left) + " receiver(s), " + sliceList().length + " slices."
      }));
      return;
    }
    var label = make("input", { type: "text", value: host.label, maxlength: "24", placeholder: "e.g. Reception phone" });
    label.addEventListener("input", function () { host.label = label.value.trim(); renderHosts(); Canvas.render(); });
    var side = make("select");
    side.appendChild(option("left", "Left (sender)"));
    side.appendChild(option("right", "Right (receiver)"));
    side.value = host.side;
    side.addEventListener("change", function () { moveToSide(host, side.value); changed(); });
    var remove = make("button", { type: "button", class: "button secondary", text: "Remove device" });
    remove.addEventListener("click", function () { Canvas.removeSelected(); });
    box.appendChild(make("h3", { text: host.name.toUpperCase() + " · 10.0.0." + hostNumber(host.name) }));
    box.appendChild(make("label", { class: "stack-label" }, [make("span", { text: "Name" }), label]));
    box.appendChild(make("label", { class: "stack-label" }, [
      make("span", { text: "Type" }), typeSelect(host.type, function (value) { host.type = value; changed(); })
    ]));
    box.appendChild(make("label", { class: "stack-label" }, [
      make("span", { text: "Slice" }), sliceSelect(host.slice, function (value) { host.slice = value; changed(); })
    ]));
    box.appendChild(make("label", { class: "stack-label" }, [make("span", { text: "Side" }), side]));
    box.appendChild(remove);
  }

  function shareTotal() {
    return sliceList().reduce(function (sum, slice) { return sum + Number(slice.base_share); }, 0);
  }

  function renderShareTotal() {
    var total = Math.round(shareTotal() * 1000) / 10;
    var label = byId("share-total");
    label.textContent = "shares add up to " + total + "%";
    label.className = Math.abs(total - 100) > 0.05 ? "bad" : "";
  }

  function renderSlices() {
    var container = byId("slice-editor");
    container.textContent = "";
    sliceList().forEach(function (slice) {
      var colour = make("input", { type: "color", value: slice.color, "aria-label": "Colour of " + slice.label });
      colour.addEventListener("input", function () { slice.color = colour.value; Canvas.render(); });
      var label = make("input", { type: "text", value: slice.label, maxlength: "20", "aria-label": "Name of slice" });
      label.addEventListener("input", function () { slice.label = label.value; });
      label.addEventListener("change", function () { changed(); });
      var share = make("input", {
        type: "number", value: Math.round(slice.base_share * 1000) / 10, min: "1", max: "95", step: "1",
        "aria-label": "Starting share of " + slice.label + " in percent"
      });
      share.addEventListener("input", function () {
        slice.base_share = Number(share.value) / 100;
        renderShareTotal();
      });
      var priority = make("input", { type: "radio", name: "priority-slice", "aria-label": slice.label + " is the priority slice" });
      priority.checked = slice.priority === true;
      priority.addEventListener("change", function () {
        sliceList().forEach(function (other) { other.priority = other === slice; });
      });
      var remove = make("button", {
        type: "button", class: "row-remove", "aria-label": "Remove slice " + slice.label, text: "×",
        disabled: sliceList().length <= model.limits.min_slices
      });
      remove.addEventListener("click", function () { removeSlice(slice); });
      container.appendChild(make("div", { class: "slice-edit-row" }, [
        colour, label,
        make("label", { class: "mini" }, [share, make("span", { text: "%" })]),
        make("label", { class: "mini" }, [priority, make("span", { text: "priority" })]),
        remove
      ]));
    });
    var balance = make("button", { type: "button", class: "link-button", text: "Make shares add up to 100%" });
    balance.addEventListener("click", function () {
      var total = shareTotal();
      sliceList().forEach(function (slice) { slice.base_share = Math.round(slice.base_share / total * 1000) / 1000; });
      var drift = 1 - shareTotal();
      sliceList()[0].base_share = Math.round((sliceList()[0].base_share + drift) * 1000) / 1000;
      renderSlices();
    });
    container.appendChild(balance);
    byId("add-slice").disabled = sliceList().length >= model.limits.max_slices;
    renderShareTotal();
  }

  function removeSlice(slice) {
    var remaining = sliceList().filter(function (item) { return item !== slice; });
    if (remaining.length < model.limits.min_slices) { return; }
    draft.network.hosts.forEach(function (host) { if (host.slice === slice.name) { host.slice = remaining[0].name; } });
    flows.forEach(function (flow) { if (flow.slice === slice.name) { flow.slice = remaining[0].name; } });
    draft.slicing.slices = remaining;
    if (!remaining.some(function (item) { return item.priority; })) { remaining[0].priority = true; }
    renderSlices();
    changed();
  }

  function addSlice() {
    if (sliceList().length >= model.limits.max_slices) { return; }
    var taken = sliceList().map(function (slice) { return slice.name; });
    var label = "Slice " + (sliceList().length + 1);
    var share = 0.1;
    sliceList().forEach(function (slice) { slice.base_share = Math.round(slice.base_share * (1 - share) * 1000) / 1000; });
    sliceList().push({
      name: slugify(label, taken), label: label, color: PALETTE[sliceList().length % PALETTE.length],
      base_share: share, priority: false
    });
    var drift = 1 - shareTotal();
    sliceList()[0].base_share = Math.round((sliceList()[0].base_share + drift) * 1000) / 1000;
    renderSlices();
    changed();
  }

  function applyNetwork() {
    showErrors("network-errors", []);
    var payload = { slicing: clone(draft.slicing), network: clone(draft.network) };
    payload.slicing.slices.forEach(function (slice) {
      slice.base_share = Number(slice.base_share);
      slice.priority = slice.priority === true;
    });
    if (App.isBusy()) { return; }
    App.runAction(function () {
      return App.api("/api/network", payload).then(function () { return App.loadModel(); }).catch(function (problem) {
        showErrors("network-errors", failureToList(problem));
        throw problem;
      });
    }, "Network applied. The controller restarted with the new design.");
  }

  function renderParams() {
    var grid = byId("param-grid");
    grid.textContent = "";
    PARAMS.forEach(function (spec) {
      var input = make("input", {
        type: "number", id: "param-" + spec.key, min: String(spec.min), max: String(spec.max), step: String(spec.step),
        value: Math.round(draft.slicing[spec.key] * spec.scale * 1000) / 1000
      });
      input.addEventListener("input", function () { updateSummary(); });
      grid.appendChild(make("label", { class: "param" }, [
        make("span", { class: "param-name", text: spec.label }),
        make("span", { class: "param-input" }, [input, make("span", { class: "unit", text: spec.unit })]),
        make("span", { class: "param-help", text: spec.help })
      ]));
    });
    updateSummary();
  }

  function collectParams() {
    var changes = {};
    PARAMS.forEach(function (spec) {
      var raw = Number(byId("param-" + spec.key).value);
      changes[spec.key] = Math.round(raw / spec.scale * 10000) / 10000;
    });
    return changes;
  }

  function updateSummary() {
    var changes = collectParams();
    var capacity = draft.slicing.link_capacity_kbps;
    byId("param-summary").textContent =
      "With a " + (capacity / 1000) + " Mbps link: each step moves " + (capacity * changes.step_fraction / 1000).toFixed(2) +
      " Mbps, the priority floor is " + (capacity * changes.priority_floor_fraction / 1000).toFixed(2) +
      " Mbps and every other slice keeps at least " + (capacity * changes.hard_floor_fraction / 1000).toFixed(2) + " Mbps.";
  }

  function leftHosts() { return draft.network.hosts.filter(function (host) { return host.side === "left"; }); }
  function rightHosts() { return draft.network.hosts.filter(function (host) { return host.side === "right"; }); }

  function hostSelect(list, selected, onChange) {
    var select = make("select");
    list.forEach(function (host) { select.appendChild(option(host.name, hostTitle(host))); });
    if (list.some(function (host) { return host.name === selected; })) { select.value = selected; }
    else if (list.length) { select.value = list[0].name; onChange(list[0].name); }
    select.addEventListener("change", function () { onChange(select.value); });
    return select;
  }

  function newFlow() {
    var senders = leftHosts();
    var receivers = rightHosts();
    var priority = sliceList().filter(function (slice) { return slice.priority; })[0];
    return {
      src: senders[0] ? senders[0].name : "",
      dst: receivers[0] ? receivers[0].name : "",
      slice: priority ? priority.name : sliceList()[0].name,
      protocol: "udp",
      rate_mbps: 1,
      start: 0,
      duration: Math.max(5, Number(byId("scenario-duration").value) || 40),
      on_off: false
    };
  }

  function numberInput(value, onChange, min, step, placeholder) {
    var input = make("input", { type: "number", min: String(min), step: String(step), class: "narrow" });
    if (placeholder) { input.setAttribute("placeholder", placeholder); }
    input.value = value === null || value === undefined ? "" : value;
    input.addEventListener("input", function () { onChange(input.value === "" ? null : Number(input.value)); });
    return input;
  }

  function renderFlows() {
    var body = byId("flow-rows");
    body.textContent = "";
    flows.forEach(function (flow, index) {
      var protocol = make("select");
      protocol.appendChild(option("udp", "UDP"));
      protocol.appendChild(option("tcp", "TCP"));
      protocol.value = flow.protocol;
      var rate = numberInput(flow.rate_mbps, function (value) { flow.rate_mbps = value; }, 0.05, 0.5,
        flow.protocol === "tcp" ? "unlimited" : "");
      protocol.addEventListener("change", function () {
        flow.protocol = protocol.value;
        if (flow.protocol === "udp" && (flow.rate_mbps === null || flow.rate_mbps === undefined)) { flow.rate_mbps = 1; }
        renderFlows();
      });
      var onOff = make("input", { type: "checkbox", "aria-label": "Bursty on and off pattern" });
      onOff.checked = Boolean(flow.on_off);
      onOff.addEventListener("change", function () { flow.on_off = onOff.checked; });
      var remove = make("button", { type: "button", class: "row-remove", "aria-label": "Remove flow " + (index + 1), text: "×" });
      remove.addEventListener("click", function () { flows.splice(index, 1); renderFlows(); });
      body.appendChild(make("tr", {}, [
        make("td", {}, [hostSelect(leftHosts(), flow.src, function (value) { flow.src = value; })]),
        make("td", {}, [hostSelect(rightHosts(), flow.dst, function (value) { flow.dst = value; })]),
        make("td", {}, [sliceSelect(flow.slice, function (value) { flow.slice = value; })]),
        make("td", {}, [protocol]),
        make("td", {}, [rate]),
        make("td", {}, [numberInput(flow.start, function (value) { flow.start = value; }, 0, 1)]),
        make("td", {}, [numberInput(flow.duration, function (value) { flow.duration = value; }, 1, 1)]),
        make("td", {}, [onOff]),
        make("td", {}, [remove])
      ]));
    });
    renderProbe();
  }

  function renderProbe() {
    var select = byId("probe-select");
    var previous = select.value;
    select.textContent = "";
    select.appendChild(option("auto", "Automatic (priority slice flow)"));
    var seen = {};
    flows.forEach(function (flow) {
      var key = flow.src + ">" + flow.dst;
      if (!seen[key] && flow.src && flow.dst) {
        seen[key] = true;
        select.appendChild(option(key, flow.src.toUpperCase() + " → " + flow.dst.toUpperCase()));
      }
    });
    select.value = seen[previous] || previous === "auto" ? previous : "auto";
  }

  function buildDefinition() {
    var definition = {
      title: byId("scenario-title").value.trim(),
      duration_s: Number(byId("scenario-duration").value),
      flows: flows.map(function (flow, index) {
        var entry = {
          id: "f" + (index + 1),
          src: flow.src,
          dst: flow.dst,
          slice: flow.slice,
          protocol: flow.protocol,
          rate_mbps: flow.rate_mbps === null || flow.rate_mbps === undefined ? null : Number(flow.rate_mbps),
          start: flow.start === null ? 0 : Number(flow.start),
          duration: flow.duration === null ? 0 : Number(flow.duration)
        };
        if (flow.on_off) { entry.on_off = { on_min: 3, on_max: 6, off_min: 2, off_max: 4 }; }
        return entry;
      })
    };
    var probe = byId("probe-select").value;
    if (probe !== "auto") {
      var parts = probe.split(">");
      definition.probe = { src: parts[0], dst: parts[1] };
    }
    return definition;
  }

  function runDefinition(mode) {
    showErrors("traffic-errors", []);
    var definition = buildDefinition();
    var title = definition.title || "Custom run";
    var key = title.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "run";
    var label = mode === "both" ? "Comparing static and adaptive on " + title : "Started " + title + " in " + mode + " mode";
    if (App.isBusy()) { return; }
    var onFailure = function (problem) { showErrors("traffic-errors", failureToList(problem)); };
    App.startRun({ scenario: key, definition: definition, mode: mode }, label, onFailure).then(function () {
      var snapshot = App.snapshot();
      if (snapshot && snapshot.run && (snapshot.run.active || snapshot.run.state === "starting")) { App.showLive(); }
    });
  }

  function saveScenario() {
    showErrors("traffic-errors", []);
    App.api("/api/scenarios/custom", buildDefinition()).then(function (payload) {
      App.toast("Saved “" + payload.scenario.title + "”. It now appears in the Live view.", "success");
      return App.loadScenarios();
    }).catch(function (problem) {
      showErrors("traffic-errors", failureToList(problem));
      App.toast("Not saved: " + problem.message, "error");
    });
  }

  function loadPreset() {
    var id = byId("preset-select").value;
    var found = scenarios.filter(function (item) { return item.id === id; })[0];
    if (!found) { return; }
    byId("scenario-title").value = found.title + (found.custom ? "" : " copy");
    byId("scenario-duration").value = found.duration_s;
    flows = found.flows.map(function (flow) {
      return {
        src: flow.src, dst: flow.dst, slice: flow.slice, protocol: flow.protocol,
        rate_mbps: flow.rate_mbps, start: flow.start, duration: flow.duration, on_off: Boolean(flow.on_off)
      };
    });
    renderFlows();
    if (found.probe) { byId("probe-select").value = found.probe.src + ">" + found.probe.dst; }
  }

  function setScenarios(list) {
    scenarios = list;
    var select = byId("preset-select");
    select.textContent = "";
    select.appendChild(option("", "Blank"));
    list.forEach(function (item) { select.appendChild(option(item.id, item.title)); });
  }

  function seedFlows() {
    var senders = leftHosts();
    var receivers = rightHosts();
    if (!senders.length || !receivers.length) { flows = []; return; }
    var first = newFlow();
    first.rate_mbps = 2;
    var other = sliceList().filter(function (slice) { return !slice.priority; })[0];
    var second = newFlow();
    second.slice = other ? other.name : first.slice;
    second.protocol = "tcp";
    second.rate_mbps = null;
    second.src = (senders[1] || senders[0]).name;
    second.dst = (receivers[1] || receivers[0]).name;
    second.start = 5;
    second.duration = 25;
    flows = [first, second];
  }

  function setModel(payload) {
    model = payload;
    draft = { slicing: clone(payload.slicing), network: clone(payload.network) };
    normaliseHosts();
    selectedHost = null;
    renderSlices();
    renderParams();
    if (!initialised || flows.length === 0) { seedFlows(); }
    flows.forEach(function (flow) {
      if (!draft.network.hosts.some(function (host) { return host.name === flow.src; })) { flow.src = ""; }
      if (!draft.network.hosts.some(function (host) { return host.name === flow.dst; })) { flow.dst = ""; }
      if (!sliceList().some(function (slice) { return slice.name === flow.slice; })) { flow.slice = sliceList()[0].name; }
    });
    flows = flows.filter(function (flow) { return flow.src && flow.dst; });
    if (flows.length === 0) { seedFlows(); }
    initialised = true;
    renderPalette();
    changed();
    showErrors("network-errors", []);
  }

  function renderTemplates(list) {
    var grid = byId("template-list");
    grid.textContent = "";
    list.forEach(function (item) {
      var chips = make("div", { class: "chip-row" });
      item.slices.forEach(function (slice) {
        var chip = make("span", { class: "slice-chip", text: slice.label + (slice.priority ? " *" : "") });
        chip.style.background = slice.color;
        chips.appendChild(chip);
      });
      var use = make("button", { type: "button", class: "button", text: "Use this template" });
      use.addEventListener("click", function () {
        flows = [];
        App.runAction(function () {
          return App.api("/api/templates/apply", { id: item.id }).then(function () { return App.loadModel(); });
        }, "Template “" + item.title + "” applied. Its ready-made scenario is in the Live view.");
      });
      grid.appendChild(make("article", { class: "template" }, [
        make("h3", { text: item.title }),
        make("p", { class: "hint", text: item.description }),
        chips,
        make("p", { class: "hint", text: item.hosts + " devices · " + (item.capacity_kbps / 1000) + " Mbps link · scenario: " + item.scenarios.join(", ") }),
        use
      ]));
    });
  }

  function exportDesign() {
    App.api("/api/export").then(function (payload) {
      var blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      var link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = "sdn-slicing-design.json";
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(function () { URL.revokeObjectURL(link.href); }, 1000);
      App.toast("Design exported", "success");
    }).catch(function (problem) {
      App.toast("Export failed: " + problem.message, "error");
    });
  }

  function importDesign(file) {
    var reader = new FileReader();
    reader.onload = function () {
      var parsed;
      try { parsed = JSON.parse(reader.result); } catch (problem) {
        App.toast("That file is not valid JSON.", "error");
        return;
      }
      flows = [];
      App.runAction(function () {
        return App.api("/api/import", parsed).then(function () { return App.loadModel(); }).catch(function (problem) {
          showErrors("network-errors", failureToList(problem));
          throw problem;
        });
      }, "Design imported");
    };
    reader.readAsText(file);
  }

  function onSnapshot(snapshot) {
    var active = snapshot.run.active;
    var reachable = snapshot.controller.reachable;
    ["apply-network", "reset-network", "controller-restart"].forEach(function (id) {
      byId(id).disabled = active || App.isBusy();
    });
    document.querySelectorAll(".template button").forEach(function (button) { button.disabled = active || App.isBusy(); });
    ["run-static", "run-adaptive", "run-both"].forEach(function (id) {
      byId(id).disabled = active || App.isBusy() || !reachable;
    });
    var supervisor = snapshot.controller.supervisor || {};
    byId("controller-state").textContent = reachable
      ? "Controller is running. It has been restarted " + (supervisor.restarts || 0) + " time(s) after unexpected exits."
      : (supervisor.wanted ? "Controller is starting or restarting." : "Controller is stopped.");
  }

  function init() {
    Canvas.init(byId("editor"), {
      maxPerSide: function () { return model.limits.max_hosts_per_side; },
      notify: function (message) { App.toast(message, "error"); },
      getDraft: function () { return draft; },
      nextName: nextHostName,
      onChange: changed,
      onSelect: function (name) { selectedHost = name; renderInspector(); },
      onArmChange: function (type) { setArmed(type); }
    });
    byId("add-slice").addEventListener("click", addSlice);
    byId("capacity-input").addEventListener("input", function () {
      var value = Number(byId("capacity-input").value);
      if (value > 0) { draft.slicing.link_capacity_kbps = Math.round(value * 1000); updateSummary(); Canvas.render(); }
    });
    byId("apply-network").addEventListener("click", applyNetwork);
    byId("reset-network").addEventListener("click", function () {
      flows = [];
      App.runAction(function () {
        return App.api("/api/network/reset", {}).then(function () { return App.loadModel(); });
      }, "Defaults restored");
    });
    byId("apply-params").addEventListener("click", function () {
      showErrors("param-errors", []);
      App.api("/api/params", collectParams()).then(function (payload) {
        draft.slicing = clone(payload.slicing);
        model.slicing = clone(payload.slicing);
        renderParams();
        App.toast("Algorithm settings applied live", "success");
      }).catch(function (problem) {
        showErrors("param-errors", failureToList(problem));
        App.toast("Not applied: " + problem.message, "error");
      });
    });
    byId("revert-params").addEventListener("click", function () {
      draft.slicing = clone(model.slicing);
      renderParams();
    });
    byId("add-flow").addEventListener("click", function () {
      if (!leftHosts().length || !rightHosts().length) { App.toast("Add devices on both sides first.", "error"); return; }
      flows.push(newFlow());
      renderFlows();
    });
    byId("preset-select").addEventListener("change", loadPreset);
    byId("run-static").addEventListener("click", function () { runDefinition("static"); });
    byId("run-adaptive").addEventListener("click", function () { runDefinition("adaptive"); });
    byId("run-both").addEventListener("click", function () { runDefinition("both"); });
    byId("save-scenario").addEventListener("click", saveScenario);
    byId("controller-restart").addEventListener("click", function () {
      App.runAction(function () { return App.api("/api/controller", { action: "restart" }); }, "Controller restarted");
    });
    byId("export-design").addEventListener("click", exportDesign);
    byId("import-file").addEventListener("change", function () {
      var file = byId("import-file").files[0];
      if (file) { importDesign(file); }
      byId("import-file").value = "";
    });
    App.api("/api/templates").then(function (payload) { renderTemplates(payload.templates); }).catch(function () {});
    App.onSnapshot(onSnapshot);
  }

  window.Designer = { init: init, setModel: setModel, setScenarios: setScenarios };
})();
