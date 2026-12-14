(function () {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";

  var TYPES = [
    { id: "pc", label: "PC" },
    { id: "laptop", label: "Laptop" },
    { id: "server", label: "Server" },
    { id: "phone", label: "IP phone" },
    { id: "camera", label: "Camera" }
  ];

  function node(name, attributes, parent) {
    var element = document.createElementNS(SVG_NS, name);
    Object.keys(attributes || {}).forEach(function (key) { element.setAttribute(key, attributes[key]); });
    if (parent) { parent.appendChild(element); }
    return element;
  }

  function drawPc(group) {
    node("rect", { x: -30, y: -30, width: 60, height: 42, rx: 5, "class": "pt-monitor" }, group);
    var screen = node("rect", { x: -25, y: -25, width: 50, height: 32, rx: 2, "class": "pt-screen" }, group);
    node("rect", { x: -6, y: 12, width: 12, height: 7, "class": "pt-monitor" }, group);
    node("rect", { x: -26, y: 19, width: 52, height: 8, rx: 3, "class": "pt-keyboard" }, group);
    return screen;
  }

  function drawLaptop(group) {
    node("rect", { x: -24, y: -30, width: 48, height: 34, rx: 4, "class": "pt-monitor" }, group);
    var screen = node("rect", { x: -20, y: -26, width: 40, height: 26, rx: 2, "class": "pt-screen" }, group);
    node("path", { d: "M-32,8 L32,8 L26,20 L-26,20 Z", "class": "pt-keyboard" }, group);
    node("rect", { x: -8, y: 12, width: 16, height: 3, rx: 1.5, "class": "pt-slot" }, group);
    return screen;
  }

  function drawServer(group) {
    var first = null;
    [-34, -12, 10].forEach(function (offset) {
      var rack = node("rect", { x: -28, y: offset + 4, width: 56, height: 19, rx: 4, "class": "pt-server" }, group);
      first = first || rack;
      node("circle", { cx: -19, cy: offset + 13.5, r: 3, "class": "pt-led" }, group);
      node("circle", { cx: -10, cy: offset + 13.5, r: 3, "class": "pt-led off" }, group);
      node("rect", { x: 2, y: offset + 11.5, width: 20, height: 4, rx: 2, "class": "pt-slot" }, group);
    });
    return first;
  }

  function drawPhone(group) {
    node("rect", { x: -26, y: -24, width: 52, height: 42, rx: 8, "class": "pt-monitor" }, group);
    var screen = node("rect", { x: -20, y: -19, width: 40, height: 13, rx: 2, "class": "pt-screen" }, group);
    for (var row = 0; row < 2; row++) {
      for (var column = 0; column < 4; column++) {
        node("circle", { cx: -15 + column * 10, cy: -0.5 + row * 9, r: 2.6, "class": "pt-keyboard" }, group);
      }
    }
    node("path", { d: "M-30,-14 Q-36,-2 -30,10", "class": "pt-cable" }, group);
    return screen;
  }

  function drawCamera(group) {
    node("rect", { x: -26, y: -20, width: 52, height: 30, rx: 8, "class": "pt-monitor" }, group);
    node("circle", { cx: 0, cy: -5, r: 14, "class": "pt-keyboard" }, group);
    var lens = node("circle", { cx: 0, cy: -5, r: 9, "class": "pt-screen" }, group);
    node("circle", { cx: 3, cy: -8, r: 2.5, fill: "#ffffff", opacity: "0.8" }, group);
    node("rect", { x: -5, y: 10, width: 10, height: 12, "class": "pt-monitor" }, group);
    node("rect", { x: -16, y: 21, width: 32, height: 5, rx: 2.5, "class": "pt-keyboard" }, group);
    return lens;
  }

  var DRAWERS = { pc: drawPc, laptop: drawLaptop, server: drawServer, phone: drawPhone, camera: drawCamera };

  function draw(group, type) {
    var drawer = DRAWERS[type] || drawPc;
    return drawer(group);
  }

  function label(type) {
    for (var index = 0; index < TYPES.length; index++) {
      if (TYPES[index].id === type) { return TYPES[index].label; }
    }
    return "PC";
  }

  window.Devices = { draw: draw, types: TYPES, label: label };
})();
