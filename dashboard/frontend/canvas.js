(function () {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";
  var WIDTH = 900;
  var LEFT_X = 130;
  var RIGHT_X = 770;
  var SWITCH_X = { s1: 340, s2: 560 };
  var CENTER_X = WIDTH / 2;
  var FIRST_Y = 130;
  var DRAG_THRESHOLD = 5;

  var svg = null;
  var hooks = null;
  var selected = null;
  var armed = null;
  var drag = null;
  var positions = {};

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

  function draft() { return hooks.getDraft(); }

  function hostsOn(side) {
    return draft().network.hosts.filter(function (host) { return host.side === side; });
  }

  function sliceColor(name) {
    var list = draft().slicing.slices;
    for (var index = 0; index < list.length; index++) {
      if (list[index].name === name) { return list[index].color; }
    }
    return "#8a93a0";
  }

  function sliceLabel(name) {
    var list = draft().slicing.slices;
    for (var index = 0; index < list.length; index++) {
      if (list[index].name === name) { return list[index].label; }
    }
    return name;
  }

  function computeHeight() {
    var most = Math.max(hostsOn("left").length, hostsOn("right").length, 3);
    return Math.max(470, FIRST_Y + (most - 1) * 140 + 130);
  }

  function pointFromEvent(event) {
    var point = svg.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    var transformed = point.matrixTransform(svg.getScreenCTM().inverse());
    return { x: transformed.x, y: transformed.y };
  }

  function insertHost(host, side, dropY) {
    var hosts = draft().network.hosts;
    var existing = hosts.indexOf(host);
    if (existing >= 0) { hosts.splice(existing, 1); }
    host.side = side;
    var others = hosts.filter(function (item) { return item.side === side; });
    var before = others.filter(function (item) {
      var position = positions[item.name];
      return position && position.y < dropY;
    }).length;
    var index;
    if (before < others.length) { index = hosts.indexOf(others[before]); }
    else if (others.length) { index = hosts.indexOf(others[others.length - 1]) + 1; }
    else { index = hosts.length; }
    hosts.splice(index, 0, host);
  }

  function sideIsFull(side, ignoring) {
    var count = hostsOn(side).filter(function (host) { return host !== ignoring; }).length;
    return count >= hooks.maxPerSide();
  }

  function refuseFullSide(side) {
    hooks.notify("The " + side + " side already has " + hooks.maxPerSide() + " devices, which is the most it can hold.");
  }

  function addDevice(type, side, y) {
    if (sideIsFull(side, null)) { refuseFullSide(side); return; }
    var name = hooks.nextName();
    if (!name) { hooks.notify("No free device numbers are left."); return; }
    var list = draft().slicing.slices;
    var defaultSlice = (list.filter(function (slice) { return !slice.priority; })[0] || list[0]).name;
    var host = { name: name, side: side, slice: defaultSlice, type: type, label: "" };
    insertHost(host, side, y);
    selected = name;
    hooks.onChange();
    hooks.onSelect(name);
  }

  function select(name) {
    selected = name;
    render();
    hooks.onSelect(name);
  }

  function removeSelected() {
    if (!selected) { return; }
    var hosts = draft().network.hosts;
    var index = -1;
    hosts.forEach(function (host, position) { if (host.name === selected) { index = position; } });
    if (index < 0) { return; }
    hosts.splice(index, 1);
    selected = null;
    hooks.onChange();
    hooks.onSelect(null);
  }

  function startDrag(event, host, group) {
    if (event.button !== undefined && event.button !== 0) { return; }
    event.stopPropagation();
    var origin = positions[host.name];
    var pointer = pointFromEvent(event);
    drag = {
      host: host, group: group, moved: false,
      startX: pointer.x, startY: pointer.y,
      offsetX: pointer.x - origin.x, offsetY: pointer.y - origin.y
    };
    group.setPointerCapture(event.pointerId);
  }

  function moveDrag(event) {
    if (!drag) { return; }
    var pointer = pointFromEvent(event);
    if (!drag.moved && Math.abs(pointer.x - drag.startX) + Math.abs(pointer.y - drag.startY) < DRAG_THRESHOLD) { return; }
    drag.moved = true;
    drag.group.setAttribute("transform", "translate(" + (pointer.x - drag.offsetX) + "," + (pointer.y - drag.offsetY) + ")");
    drag.group.classList.add("dragging");
    var side = pointer.x < CENTER_X ? "left" : "right";
    svg.querySelectorAll(".drop-zone").forEach(function (zone) {
      zone.classList.toggle("hot", zone.dataset.side === side);
    });
  }

  function endDrag(event) {
    if (!drag) { return; }
    var current = drag;
    drag = null;
    try { current.group.releasePointerCapture(event.pointerId); } catch (problem) {}
    if (!current.moved) {
      select(current.host.name);
      return;
    }
    var pointer = pointFromEvent(event);
    var targetSide = pointer.x < CENTER_X ? "left" : "right";
    if (targetSide !== current.host.side && sideIsFull(targetSide, current.host)) {
        refuseFullSide(targetSide);
        render();
        return;
    }
    insertHost(current.host, targetSide, pointer.y);
    selected = current.host.name;
    hooks.onChange();
    hooks.onSelect(current.host.name);
  }

  function drawDevice(layer, host, position) {
    var color = sliceColor(host.slice);
    var group = node("g", {
      "class": "pt-device editable" + (host.name === selected ? " selected" : ""),
      transform: "translate(" + position.x + "," + position.y + ")",
      tabindex: "0",
      role: "button",
      "aria-label": (host.label || host.name) + ", " + Devices.label(host.type) + ", slice " + sliceLabel(host.slice) + ", " + host.side + " side"
    }, layer);
    node("rect", { x: -46, y: -44, width: 92, height: 132, rx: 14, "class": "select-ring" }, group);
    Devices.draw(group, host.type || "pc").classList.add("up");
    var title = host.label ? host.label : host.name.toUpperCase();
    text(group, 0, 46, title.length > 14 ? title.slice(0, 13) + "…" : title, "pt-name");
    text(group, 0, 61, "10.0.0." + host.name.slice(1), "pt-sub");
    var chip = node("rect", { x: -34, y: 68, width: 68, height: 16, rx: 8 }, group);
    chip.style.fill = color;
    var chipText = text(group, 0, 80, sliceLabel(host.slice), "chip-text");
    if (chipText.textContent.length > 11) { chipText.textContent = chipText.textContent.slice(0, 10) + "…"; }
    group.addEventListener("pointerdown", function (event) { startDrag(event, host, group); });
    group.addEventListener("pointermove", moveDrag);
    group.addEventListener("pointerup", endDrag);
    group.addEventListener("pointercancel", function () { drag = null; render(); });
    group.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); select(host.name); }
      if (event.key === "Delete" || event.key === "Backspace") { event.preventDefault(); selected = host.name; removeSelected(); }
    });
  }

  function render() {
    if (!svg || !hooks) { return; }
    var slices = draft().slicing.slices;
    var height = computeHeight();
    svg.setAttribute("viewBox", "0 0 " + WIDTH + " " + height);
    svg.textContent = "";
    positions = {};

    var defs = node("defs", {}, svg);
    var pattern = node("pattern", { id: "ed-grid", width: 30, height: 30, patternUnits: "userSpaceOnUse" }, defs);
    node("path", { d: "M30,0 H0 V30", "class": "pt-grid-line" }, pattern);
    node("rect", { x: 0, y: 0, width: WIDTH, height: height, rx: 14, "class": "pt-canvas" }, svg);
    node("rect", { x: 0, y: 0, width: WIDTH, height: height, rx: 14, fill: "url(#ed-grid)" }, svg);

    [["left", 0], ["right", CENTER_X]].forEach(function (zone) {
      var rect = node("rect", { x: zone[1] + 8, y: 8, width: CENTER_X - 16, height: height - 16, rx: 12, "class": "drop-zone" }, svg);
      rect.dataset.side = zone[0];
    });
    text(svg, LEFT_X, 34, "Senders (left)", "zone-label");
    text(svg, RIGHT_X, 34, "Receivers (right)", "zone-label");

    var left = hostsOn("left");
    var right = hostsOn("right");
    var most = Math.max(left.length, right.length, 3);
    var extent = (most - 1) * 140;
    var centerY = FIRST_Y + extent / 2;

    [[left, LEFT_X], [right, RIGHT_X]].forEach(function (pair) {
      pair[0].forEach(function (host, index) {
        positions[host.name] = { x: pair[1], y: FIRST_Y + index * 140 };
      });
    });

    var count = slices.length;
    slices.forEach(function (slice, index) {
      var y = centerY + (index - (count - 1) / 2) * 16;
      var lane = node("path", {
        d: "M" + (SWITCH_X.s1 + 44) + "," + y + " L" + (SWITCH_X.s2 - 44) + "," + y,
        "class": "pt-link", "stroke-width": 9
      }, svg);
      lane.style.stroke = slice.color;
      lane.style.opacity = "0.5";
    });
    ["s1", "s2"].forEach(function (name) {
      var group = node("g", { transform: "translate(" + SWITCH_X[name] + "," + centerY + ")" }, svg);
      node("rect", { x: -42, y: -34, width: 84, height: 68, rx: 8, "class": "pt-switch up" }, group);
      [-10, 10].forEach(function (offset) {
        node("path", { d: "M-24," + offset + " H24 M16," + (offset - 5) + " L24," + offset + " L16," + (offset + 5), "class": "pt-arrow" }, group);
      });
      text(group, 0, 52, name, "pt-name");
    });
    text(svg, CENTER_X, centerY - 52, "Bottleneck", "pt-name");
    text(svg, CENTER_X, centerY - 36, (draft().slicing.link_capacity_kbps / 1000) + " Mbps", "pt-sub");
    var controller = node("g", { transform: "translate(" + CENTER_X + ",58)" }, svg);
    var rack = Devices.draw(controller, "server");
    rack.classList.add("up");
    text(controller, 0, 44, "Ryu controller", "pt-name");
    ["s1", "s2"].forEach(function (name) {
      node("path", {
        d: "M" + CENTER_X + ",98 L" + SWITCH_X[name] + "," + (centerY - 36),
        "class": "pt-control"
      }, svg);
    });

    [["left", left], ["right", right]].forEach(function (pair) {
      var side = pair[0];
      if (pair[1].length === 0) {
        text(svg, side === "left" ? LEFT_X : RIGHT_X, FIRST_Y + 20, "Add or drop a device here", "zone-empty");
      }
      pair[1].forEach(function (host, index) {
        var position = positions[host.name];
        var switchX = side === "left" ? SWITCH_X.s1 : SWITCH_X.s2;
        var spread = pair[1].length > 1 ? (index - (pair[1].length - 1) / 2) * Math.min(12, 56 / (pair[1].length - 1)) : 0;
        var start = side === "left" ? [position.x + 40, position.y - 8] : [switchX + 44, centerY + spread];
        var end = side === "left" ? [switchX - 44, centerY + spread] : [position.x - 40, position.y - 8];
        var cable = node("path", { d: "M" + start[0] + "," + start[1] + " L" + end[0] + "," + end[1], "class": "pt-link up", "stroke-width": 4 }, svg);
        cable.style.stroke = sliceColor(host.slice);
        cable.style.opacity = "0.75";
      });
    });
    var layer = node("g", {}, svg);
    left.concat(right).forEach(function (host) { drawDevice(layer, host, positions[host.name]); });

    svg.classList.toggle("armed", Boolean(armed));
  }

  function onBackgroundPointerDown(event) {
    if (event.target.closest && event.target.closest(".pt-device")) { return; }
    var pointer = pointFromEvent(event);
    if (armed) {
      addDevice(armed, pointer.x < CENTER_X ? "left" : "right", pointer.y);
      return;
    }
    if (selected) {
      selected = null;
      render();
      hooks.onSelect(null);
    }
  }

  function init(element, newHooks) {
    svg = element;
    hooks = newHooks;
    svg.setAttribute("tabindex", "0");
    svg.addEventListener("pointerdown", onBackgroundPointerDown);
    svg.addEventListener("keydown", function (event) {
      if (event.key === "Escape") { armed = null; hooks.onArmChange(null); render(); }
    });
  }

  function setArmed(type) {
    armed = type;
    if (svg) { svg.classList.toggle("armed", Boolean(type)); }
  }

  function setSelected(name) {
    selected = name;
    render();
  }

  window.Canvas = { init: init, render: render, setArmed: setArmed, setSelected: setSelected, removeSelected: removeSelected };
})();
