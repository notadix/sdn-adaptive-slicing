(function () {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";
  var MAX_PACKETS_PER_LANE = 40;
  var LEFT_X = 90;
  var RIGHT_X = 810;
  var SWITCH_X = { s1: 330, s2: 570 };
  var CONTROLLER = { x: 450, y: 70 };
  var FIRST_HOST_Y = 110;
  var WIDTH = 900;

  var model = null;
  var layout = null;
  var lanes = [];
  var lights = [];
  var parts = {};
  var lastFrame = 0;
  var running = false;
  var capacityKbps = 10000;
  var reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function node(name, attributes, parent) {
    var element = document.createElementNS(SVG_NS, name);
    Object.keys(attributes || {}).forEach(function (key) { element.setAttribute(key, attributes[key]); });
    if (parent) { parent.appendChild(element); }
    return element;
  }

  function text(parent, x, y, content, className) {
    var element = node("text", { x: x, y: y, "text-anchor": "middle", "class": className || "pt-label" }, parent);
    element.textContent = content;
    return element;
  }

  function mbps(kbps) { return (kbps / 1000).toFixed(2); }

  function sliceInfo(name) {
    for (var index = 0; index < model.slices.length; index++) {
      if (model.slices[index].name === name) { return model.slices[index]; }
    }
    return { name: name, label: name, color: "#8a93a0" };
  }

  function computeLayout() {
    var left = model.hosts.filter(function (host) { return host.side === "left"; });
    var right = model.hosts.filter(function (host) { return host.side === "right"; });
    var most = Math.max(left.length, right.length);
    var gap = most <= 3 ? 145 : 110;
    var extent = most > 1 ? (most - 1) * gap : 0;
    var height = Math.max(470, FIRST_HOST_Y + extent + 110);
    var centerY = FIRST_HOST_Y + extent / 2;
    var positions = {};
    [[left, LEFT_X], [right, RIGHT_X]].forEach(function (pair) {
      var list = pair[0];
      list.forEach(function (host, index) {
        var y = list.length === 1 ? centerY : FIRST_HOST_Y + index * (extent / (list.length - 1));
        positions[host.name] = { x: pair[1], y: y };
      });
    });
    return { left: left, right: right, positions: positions, height: height, centerY: centerY, most: most };
  }

  function drawComputer(layer, host, position) {
    var info = sliceInfo(host.slice);
    var group = node("g", { "class": "pt-device", transform: "translate(" + position.x + "," + position.y + ")" }, layer);
    var screen = Devices.draw(group, host.type || "pc");
    var title = host.label ? host.label : host.name.toUpperCase();
    text(group, 0, 46, title.length > 16 ? title.slice(0, 15) + "…" : title, "pt-name");
    text(group, 0, 61, (host.label ? host.name.toUpperCase() + " · " : "") + host.ip, "pt-sub");
    var role = text(group, 0, 75, info.label, "pt-role");
    role.style.fill = info.color;
    parts["screen_" + host.name] = screen;
  }

  function drawSwitch(layer, name, x, y, boxHeight) {
    var group = node("g", { "class": "pt-device", transform: "translate(" + x + "," + y + ")" }, layer);
    var half = boxHeight / 2;
    var box = node("rect", { x: -42, y: -half, width: 84, height: boxHeight, rx: 8, "class": "pt-switch" }, group);
    [-10, 10].forEach(function (offset) {
      node("path", { d: "M-24," + offset + " H24 M16," + (offset - 5) + " L24," + offset + " L16," + (offset + 5), "class": "pt-arrow" }, group);
    });
    text(group, 0, half + 20, name, "pt-name");
    text(group, 0, half + 35, "OpenFlow 1.3", "pt-sub");
    parts["box_" + name] = box;
  }

  function drawController(layer) {
    var group = node("g", { "class": "pt-device", transform: "translate(" + CONTROLLER.x + "," + CONTROLLER.y + ")" }, layer);
    var first = null;
    [-34, -12, 10].forEach(function (offset) {
      var rack = node("rect", { x: -38, y: offset, width: 76, height: 20, rx: 4, "class": "pt-server" }, group);
      first = first || rack;
      node("circle", { cx: -28, cy: offset + 10, r: 3, "class": "pt-led" }, group);
      node("circle", { cx: -18, cy: offset + 10, r: 3, "class": "pt-led off" }, group);
      node("rect", { x: 2, y: offset + 8, width: 28, height: 4, rx: 2, "class": "pt-slot" }, group);
    });
    text(group, 0, 44, "Ryu controller", "pt-name");
    parts.controller = first;
  }

  function addLight(layer, x, y) {
    var light = node("circle", { cx: x, cy: y, r: 5, "class": "pt-light" }, layer);
    lights.push(light);
  }

  function makeLane(layer, slice, d, width) {
    var base = node("path", { d: d, "class": "pt-link", "stroke-width": width }, layer);
    var path = node("path", { d: d, fill: "none", stroke: "none" }, layer);
    var lane = {
      slice: slice,
      path: path,
      base: base,
      length: path.getTotalLength(),
      kbps: 0,
      packets: [],
      accumulator: 0,
      label: null
    };
    lanes.push(lane);
    return lane;
  }

  function spread(count, index, limit) {
    if (count <= 1) { return 0; }
    var step = Math.min(14, limit / (count - 1));
    return (index - (count - 1) / 2) * step;
  }

  function build(newModel) {
    model = newModel;
    capacityKbps = model.capacity_kbps;
    layout = computeLayout();
    var canvas = document.getElementById("topology");
    canvas.setAttribute("viewBox", "0 0 " + WIDTH + " " + layout.height);
    canvas.textContent = "";
    lanes = [];
    lights = [];
    parts = {};

    var defs = node("defs", {}, canvas);
    var pattern = node("pattern", { id: "pt-grid", width: 30, height: 30, patternUnits: "userSpaceOnUse" }, defs);
    node("path", { d: "M30,0 H0 V30", "class": "pt-grid-line" }, pattern);
    node("rect", { x: 0, y: 0, width: WIDTH, height: layout.height, rx: 14, "class": "pt-canvas" }, canvas);
    node("rect", { x: 0, y: 0, width: WIDTH, height: layout.height, rx: 14, fill: "url(#pt-grid)" }, canvas);

    var linkLayer = node("g", {}, canvas);
    var packetLayer = node("g", {}, canvas);
    var deviceLayer = node("g", {}, canvas);
    var labelLayer = node("g", {}, canvas);
    parts.packetLayer = packetLayer;

    var switchHeight = Math.max(48, layout.most * 14 + 22);
    var switchY = layout.centerY;

    ["s1", "s2"].forEach(function (name) {
      node("path", {
        d: "M" + CONTROLLER.x + "," + (CONTROLLER.y + 34) + " L" + SWITCH_X[name] + "," + (switchY - switchHeight / 2 - 2),
        "class": "pt-control"
      }, linkLayer);
    });

    [["left", layout.left, SWITCH_X.s1], ["right", layout.right, SWITCH_X.s2]].forEach(function (group) {
      var side = group[0];
      var hosts = group[1];
      var switchX = group[2];
      hosts.forEach(function (host, index) {
        var position = layout.positions[host.name];
        var attachY = switchY + spread(hosts.length, index, switchHeight - 18);
        var d;
        if (side === "left") {
          d = "M" + (position.x + 34) + "," + (position.y - 3) + " L" + (switchX - 44) + "," + attachY;
        } else {
          d = "M" + (switchX + 44) + "," + attachY + " L" + (position.x - 34) + "," + (position.y - 3);
        }
        var lane = makeLane(linkLayer, host.slice, d, 4);
        var start = lane.path.getPointAtLength(0);
        var end = lane.path.getPointAtLength(lane.length);
        addLight(linkLayer, start.x, start.y);
        addLight(linkLayer, end.x, end.y);
        var middle = lane.path.getPointAtLength(lane.length / 2);
        var pill = node("g", { transform: "translate(" + middle.x + "," + (middle.y - 12) + ")" }, labelLayer);
        node("rect", { x: -34, y: -11, width: 68, height: 18, rx: 9, "class": "pt-pill" }, pill);
        lane.label = text(pill, 0, 3, "idle", "pt-pill-text");
        lane.label.style.fill = sliceInfo(host.slice).color;
        lane.host = host.name;
        lane.side = side;
        drawComputer(deviceLayer, host, position);
      });
    });

    var count = model.slices.length;
    model.slices.forEach(function (slice, index) {
      var y = switchY + (index - (count - 1) / 2) * 16;
      var d = "M" + (SWITCH_X.s1 + 44) + "," + y + " L" + (SWITCH_X.s2 - 44) + "," + y;
      var lane = makeLane(linkLayer, slice.name, d, 9);
      lane.base.style.stroke = slice.color;
      lane.base.style.opacity = "0.28";
      lane.trunk = true;
    });
    addLight(linkLayer, SWITCH_X.s1 + 44, switchY);
    addLight(linkLayer, SWITCH_X.s2 - 44, switchY);

    drawSwitch(deviceLayer, "s1", SWITCH_X.s1, switchY, switchHeight);
    drawSwitch(deviceLayer, "s2", SWITCH_X.s2, switchY, switchHeight);
    drawController(deviceLayer);

    var mid = (SWITCH_X.s1 + SWITCH_X.s2) / 2;
    var laneTop = switchY - (count - 1) * 8;
    var laneBottom = switchY + (count - 1) * 8;
    text(labelLayer, mid, laneTop - 36, "Bottleneck link", "pt-name");
    parts.trunkRate = text(labelLayer, mid, laneTop - 20, mbps(capacityKbps) + " Mbps capacity", "pt-sub");
    model.slices.forEach(function (slice, index) {
      var line = text(labelLayer, mid, laneBottom + 26 + index * 15, slice.label + " 0.00", "pt-sub");
      line.style.fill = slice.color;
      line.style.fontWeight = "700";
      parts["trunk_text_" + slice.name] = line;
    });
    parts.drops = text(labelLayer, mid, laneBottom + 34 + count * 15, "", "pt-drops");

    var legend = document.getElementById("topology-legend");
    legend.textContent = "";
    model.slices.forEach(function (slice) {
      var item = document.createElement("li");
      var swatch = document.createElement("i");
      swatch.style.background = slice.color;
      item.appendChild(swatch);
      item.appendChild(document.createTextNode(slice.label + (slice.priority ? " (priority)" : "")));
      legend.appendChild(item);
    });
    var note = document.createElement("li");
    note.textContent = "Link rates are measured per switch port and per queue; reverse ACK traffic is not drawn.";
    legend.appendChild(note);

    if (!reducedMotion && !running) {
      running = true;
      requestAnimationFrame(frame);
    }
  }

  function spawn(lane) {
    if (lane.packets.length >= MAX_PACKETS_PER_LANE) { return; }
    var element = node("rect", { width: 11, height: 8, rx: 2, "class": "pt-packet" }, parts.packetLayer);
    element.style.fill = sliceInfo(lane.slice).color;
    lane.packets.push({ element: element, position: 0 });
  }

  function frame(timestamp) {
    var delta = lastFrame ? Math.min(0.1, (timestamp - lastFrame) / 1000) : 0;
    lastFrame = timestamp;
    lanes.forEach(function (lane) {
      var load = Math.min(1, lane.kbps / capacityKbps);
      var speed = 70 + 230 * load;
      if (lane.kbps >= 50) {
        lane.accumulator += delta * Math.min(16, lane.kbps / (capacityKbps / 50));
        while (lane.accumulator >= 1) {
          lane.accumulator -= 1;
          spawn(lane);
        }
      } else {
        lane.accumulator = 0;
      }
      for (var index = lane.packets.length - 1; index >= 0; index--) {
        var packet = lane.packets[index];
        packet.position += speed * delta;
        if (packet.position >= lane.length) {
          packet.element.remove();
          lane.packets.splice(index, 1);
          continue;
        }
        var point = lane.path.getPointAtLength(packet.position);
        packet.element.setAttribute("x", (point.x - 5.5).toFixed(1));
        packet.element.setAttribute("y", (point.y - 4).toFixed(1));
      }
    });
    requestAnimationFrame(frame);
  }

  function render(controller, capacity) {
    if (!model) { return; }
    capacityKbps = capacity;
    var latest = controller && controller.latest;
    var through = latest ? latest.smoothed_kbps : {};
    var drops = latest ? latest.drops : {};
    var hostRates = latest && latest.host_kbps ? latest.host_kbps : {};
    var switches = controller && controller.switches ? controller.switches : [];
    var live = Boolean(latest) && switches.length === 2;

    var total = 0;
    model.slices.forEach(function (slice) { total += through[slice.name] || 0; });

    lanes.forEach(function (lane) {
      lane.kbps = live ? (lane.host ? (hostRates[lane.host] || 0) : (through[lane.slice] || 0)) : 0;
      lane.base.classList.toggle("up", live);
      if (lane.label) {
        lane.label.textContent = live ? mbps(lane.kbps) + " Mbps" : "idle";
      }
    });
    lights.forEach(function (light) { light.classList.toggle("up", live); });

    model.slices.forEach(function (slice) {
      var span = parts["trunk_text_" + slice.name];
      if (span) { span.textContent = slice.label + " " + mbps(live ? (through[slice.name] || 0) : 0); }
    });
    parts.trunkRate.textContent = live
      ? mbps(total) + " of " + mbps(capacity) + " Mbps used"
      : mbps(capacity) + " Mbps capacity";

    var dropping = model.slices.filter(function (slice) { return live && (drops[slice.name] || 0) > 0; });
    parts.drops.textContent = dropping.length
      ? "Packets dropped: " + dropping.map(function (slice) { return slice.label + " " + drops[slice.name] + "/s"; }).join(", ")
      : "";

    parts.box_s1.classList.toggle("up", switches.indexOf(1) >= 0);
    parts.box_s2.classList.toggle("up", switches.indexOf(2) >= 0);
    parts.controller.classList.toggle("up", Boolean(controller));
    model.hosts.forEach(function (host) {
      var screen = parts["screen_" + host.name];
      if (screen) { screen.classList.toggle("up", live); }
    });
  }

  window.Topology = { build: build, render: render };
})();
