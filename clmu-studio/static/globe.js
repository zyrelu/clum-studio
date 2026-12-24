(function () {
  var canvas = document.getElementById("globe");
  var ctx = canvas.getContext("2d");
  var lon0 = 105;
  var lat0 = 28;
  var marker = { lat: 39.9, lon: 116.41 };
  var place = {
    name: "Beijing, China",
    label: "Beijing, China",
    country: "China",
    country_id: "cn",
    lat: 39.9,
    lon: 116.41,
    cities: []
  };
  var scaleId = "point";
  var preset = "USURF";
  var engine = "clmu";
  var rings = [];
  var texture = null;
  var extras = [];
  var markerColor = "#ffb703";
  var drag = null;
  var result = null;
  var runFx = { on: false, t0: 0, frame: 0 };

  var SCALES = [
    ["point", "Point", "One U-Surf cell at this spot"],
    ["district", "District", "One U-Surf 1 km cell"],
    ["city", "City", "City-centre U-Surf cell"],
    ["country", "Country", "Several cities, each with U-Surf and weather"]
  ];
  var forcingId = "open-meteo";
  var sources = [];
  var pendingRun = false;
  var spinupDays = 3;

  function formatSpinup(days) {
    days = Number(days) || 0;
    if (!days) return "none";
    if (days >= 365 && days % 365 === 0) return (days / 365) + " y";
    if (days >= 365) return (days / 365).toFixed(1) + " y";
    return days + " d";
  }
  var FORCE_GROUPS = [
    ["reanalysis", "Reanalysis"],
    ["forecast", "Historical forecast"],
    ["keyed", "Needs an API key"]
  ];

  function bootScales() {
    var box = document.getElementById("scale-pick");
    SCALES.forEach(function (item) {
      var button = document.createElement("button");
      button.type = "button";
      button.dataset.scale = item[0];
      button.innerHTML = "<strong>" + item[1] + "</strong><small>" + item[2] + "</small>";
      button.addEventListener("click", function () {
        scaleId = item[0];
        paintScales();
      });
      box.appendChild(button);
    });
    paintScales();
    bootForcing();
  }

  function paintScales() {
    document.querySelectorAll("#scale-pick button").forEach(function (button) {
      button.classList.toggle("active", button.dataset.scale === scaleId);
    });
  }

  function currentSource() {
    return sources.filter(function (item) { return item.id === forcingId; })[0] || {
      id: forcingId,
      label: "Open-Meteo ERA5",
      needs_key: false,
      hint: "Public hourly archive."
    };
  }

  async function bootForcing() {
    try {
      var body = await (await fetch("/api/forcing/sources")).json();
      sources = body.sources || [];
    } catch (error) {
      sources = [
        { id: "open-meteo", label: "Open-Meteo ERA5", needs_key: false, hint: "Public hourly archive." },
        { id: "nasa-power", label: "NASA POWER", needs_key: false, hint: "No key." },
        { id: "open-meteo-key", label: "Open-Meteo (API key)", needs_key: true, hint: "Customer key required.", signup: "https://open-meteo.com/" },
        { id: "visualcrossing", label: "Visual Crossing", needs_key: true, hint: "Timeline API key required.", signup: "https://www.visualcrossing.com/weather-api" },
        { id: "cds-era5", label: "Copernicus CDS ERA5", needs_key: true, hint: "CDS token required.", signup: "https://cds.climate.copernicus.eu/how-to-api" }
      ];
    }
    var box = document.getElementById("forcing-pick");
    var keySelect = document.getElementById("key-source");
    box.innerHTML = "";
    keySelect.innerHTML = "";
    function addSourceButton(item) {
      var button = document.createElement("button");
      button.type = "button";
      button.dataset.source = item.id;
      button.innerHTML = "<strong>" + item.label + "</strong><small>" +
        (item.needs_key ? (item.has_key ? "Key saved" : "Needs API key") : "No key") + "</small>";
      button.addEventListener("click", function () {
        forcingId = item.id;
        paintForcing();
        fillSummary();
        paintEngine();
      });
      box.appendChild(button);
      if (item.needs_key) {
        var option = document.createElement("option");
        option.value = item.id;
        option.textContent = item.label;
        keySelect.appendChild(option);
      }
    }
    FORCE_GROUPS.forEach(function (pair) {
      var grouped = sources.filter(function (item) { return (item.group || "reanalysis") === pair[0]; });
      if (!grouped.length) return;
      var heading = document.createElement("p");
      heading.className = "force-group";
      heading.textContent = pair[1];
      box.appendChild(heading);
      grouped.forEach(addSourceButton);
    });
    sources.filter(function (item) {
      return FORCE_GROUPS.every(function (pair) { return (item.group || "reanalysis") !== pair[0]; });
    }).forEach(addSourceButton);
    paintForcing();
    paintEngine();
  }

  function paintForcing() {
    document.querySelectorAll("#forcing-pick button").forEach(function (button) {
      button.classList.toggle("active", button.dataset.source === forcingId);
      var match = sources.filter(function (item) { return item.id === button.dataset.source; })[0];
      button.classList.toggle("key-needed", !!(match && match.needs_key && !match.has_key));
    });
    var hint = document.getElementById("forcing-hint");
    var source = currentSource();
    if (hint) {
      hint.textContent = source.hint + (source.needs_key && !source.has_key ? " Save a key before download." : "");
    }
  }

  function project(lat, lon) {
    var phi = lat * Math.PI / 180;
    var lam = lon * Math.PI / 180;
    var phi0 = lat0 * Math.PI / 180;
    var lam0 = lon0 * Math.PI / 180;
    var dlam = lam - lam0;
    var cosPhi = Math.cos(phi);
    var sinPhi = Math.sin(phi);
    return {
      x: cosPhi * Math.sin(dlam),
      y: sinPhi * Math.cos(phi0) - cosPhi * Math.sin(phi0) * Math.cos(dlam),
      z: sinPhi * Math.sin(phi0) + cosPhi * Math.cos(phi0) * Math.cos(dlam)
    };
  }

  function geometry() {
    var w = canvas.width;
    var h = canvas.height;
    var radius = Math.min(w, h) * 0.42;
    return { w: w, h: h, radius: radius, cx: w * 0.5, cy: h * 0.5 };
  }

  function unproject(clientX, clientY) {
    var rect = canvas.getBoundingClientRect();
    var g = geometry();
    var x = ((clientX - rect.left) * (canvas.width / rect.width) - g.cx) / g.radius;
    var y = (g.cy - (clientY - rect.top) * (canvas.height / rect.height)) / g.radius;
    if (x * x + y * y > 1) return null;
    var z = Math.sqrt(1 - x * x - y * y);
    var phi0 = lat0 * Math.PI / 180;
    var lam0 = lon0 * Math.PI / 180;
    var phi = Math.asin(Math.max(-1, Math.min(1, y * Math.cos(phi0) + z * Math.sin(phi0))));
    var lam = lam0 + Math.atan2(x, z * Math.cos(phi0) - y * Math.sin(phi0));
    var lon = lam * 180 / Math.PI;
    lon = ((lon + 540) % 360) - 180;
    return { lat: phi * 180 / Math.PI, lon: lon };
  }

  function toScreen(point, g) {
    g = g || geometry();
    return { x: g.cx + point.x * g.radius, y: g.cy - point.y * g.radius, z: point.z };
  }

  var stars = [];
  var hovering = false;
  (function seedStars() {
    var seed = 23;
    function rnd() {
      seed = (seed * 48271) % 2147483647;
      return (seed - 1) / 2147483646;
    }
    for (var i = 0; i < 160; i++) {
      stars.push({ x: rnd(), y: rnd(), r: 0.4 + rnd() * 1.5, a: 0.2 + rnd() * 0.7 });
    }
  })();

  var mask = null;
  var earth = null;
  var sphereCanvas = document.createElement("canvas");
  var spherePen = sphereCanvas.getContext("2d", { willReadFrequently: true });

  function buildMask(data) {
    rings = data.rings;
    var off = document.createElement("canvas");
    off.width = 2048;
    off.height = 1024;
    var pen = off.getContext("2d", { willReadFrequently: true });
    pen.fillStyle = "#ffffff";
    data.rings.forEach(function (ring) {
      pen.beginPath();
      ring.forEach(function (pt, index) {
        var x = ((pt[0] + 180) / 360) * off.width;
        var y = ((90 - pt[1]) / 180) * off.height;
        if (index === 0) pen.moveTo(x, y);
        else pen.lineTo(x, y);
      });
      pen.closePath();
      pen.fill();
    });
    mask = pen.getImageData(0, 0, off.width, off.height);
  }

  function loadEarth() {
    var img = new Image();
    img.onload = function () {
      var off = document.createElement("canvas");
      off.width = 1024;
      off.height = 512;
      var pen = off.getContext("2d", { willReadFrequently: true });
      pen.drawImage(img, 0, 0, off.width, off.height);
      earth = pen.getImageData(0, 0, off.width, off.height);
      sphereKey = "";
      draw(140);
    };
    img.src = "/assets/earth.jpg";
  }

  function sampleEarth(lat, lon) {
    var w = earth.width;
    var h = earth.height;
    var fx = (((lon + 180) / 360) * w % w + w) % w;
    var fy = Math.max(0, Math.min(h - 1.001, ((90 - lat) / 180) * (h - 1)));
    var x0 = Math.floor(fx) % w;
    var y0 = Math.floor(fy);
    var x1 = (x0 + 1) % w;
    var y1 = Math.min(h - 1, y0 + 1);
    var tx = fx - Math.floor(fx);
    var ty = fy - y0;
    function at(x, y) {
      var i = (y * w + x) * 4;
      return [earth.data[i], earth.data[i + 1], earth.data[i + 2]];
    }
    var a = at(x0, y0);
    var b = at(x1, y0);
    var c = at(x0, y1);
    var d = at(x1, y1);
    function mix(i) {
      return (a[i] * (1 - tx) + b[i] * tx) * (1 - ty) + (c[i] * (1 - tx) + d[i] * tx) * ty;
    }
    return [mix(0), mix(1), mix(2)];
  }

  function landCover(lat, lon) {
    if (!mask) return 0;
    var w = mask.width;
    var h = mask.height;
    var fx = (((lon + 180) / 360) * w % w + w) % w;
    var fy = ((90 - lat) / 180) * h;
    if (fy <= 0 || fy >= h - 1) return 0;
    var x0 = Math.floor(fx) % w;
    var y0 = Math.floor(fy);
    var x1 = (x0 + 1) % w;
    var y1 = y0 + 1;
    var tx = fx - Math.floor(fx);
    var ty = fy - y0;
    function sample(x, y) { return mask.data[(y * w + x) * 4] / 255; }
    var top = sample(x0, y0) * (1 - tx) + sample(x1, y0) * tx;
    var bottom = sample(x0, y1) * (1 - tx) + sample(x1, y1) * tx;
    return top * (1 - ty) + bottom * ty;
  }

  function latLon(nx, ny, nz) {
    var phi0 = lat0 * Math.PI / 180;
    var lam0 = lon0 * Math.PI / 180;
    var phi = Math.asin(Math.max(-1, Math.min(1, ny * Math.cos(phi0) + nz * Math.sin(phi0))));
    var lam = lam0 + Math.atan2(nx, nz * Math.cos(phi0) - ny * Math.sin(phi0));
    return { lat: phi * 180 / Math.PI, lon: ((lam * 180 / Math.PI + 540) % 360) - 180 };
  }

  var sphereKey = "";
  function paintSphere(size) {
    sphereCanvas.width = size;
    sphereCanvas.height = size;
    var image = spherePen.createImageData(size, size);
    var pixels = image.data;
    var lx = -0.36;
    var ly = 0.5;
    var lz = 0.79;
    var half = size / 2;
    for (var y = 0; y < size; y++) {
      var ny = (half - y) / half;
      var row = y * size;
      for (var x = 0; x < size; x++) {
        var nx = (x - half) / half;
        var r2 = nx * nx + ny * ny;
        var offset = (row + x) * 4;
        if (r2 > 1) continue;
        var nz = Math.sqrt(1 - r2);
        var geo = latLon(nx, ny, nz);
        var ndot = nx * lx + ny * ly + nz * lz;
        if (ndot < 0) ndot = 0;
        var shade = 0.45 + 0.55 * Math.pow(ndot, 0.9);
        var hx = lx;
        var hy = ly;
        var hz = lz + 1;
        var hl = Math.hypot(hx, hy, hz) || 1;
        var specBase = Math.pow(Math.max(0, (nx * hx + ny * hy + nz * hz) / hl), 64);
        var edge = r2 > 0.985 ? Math.max(0, (1 - r2) / 0.015) : 1;
        var red;
        var green;
        var blue;
        if (earth) {
          var rgb = sampleEarth(geo.lat, geo.lon);
          var ocean = rgb[2] > rgb[0] + 8 && rgb[2] > rgb[1] + 4;
          var spec = specBase * (ocean ? 1 : 0.15);
          red = rgb[0] * shade + 90 * spec;
          green = rgb[1] * shade + 120 * spec;
          blue = rgb[2] * shade + 140 * spec;
        } else {
          var cover = landCover(geo.lat, geo.lon);
          var seaR = 10 + 78 * shade;
          var seaG = 42 + 128 * shade;
          var seaB = 78 + 140 * shade;
          var landR = 22 + 78 * shade;
          var landG = 86 + 112 * shade;
          var landB = 52 + 42 * shade;
          var spec = specBase * (1 - cover);
          red = seaR * (1 - cover) + landR * cover + 120 * spec;
          green = seaG * (1 - cover) + landG * cover + 150 * spec;
          blue = seaB * (1 - cover) + landB * cover + 170 * spec;
        }
        pixels[offset] = Math.min(255, red);
        pixels[offset + 1] = Math.min(255, green);
        pixels[offset + 2] = Math.min(255, blue);
        pixels[offset + 3] = Math.round(255 * edge);
      }
    }
    spherePen.putImageData(image, 0, 0);
  }

  function paintSphereCached(size) {
    var key = size + ":" + Math.round(lon0 / 2) * 2 + ":" + Math.round(lat0) + ":" + (earth ? "e" : "m");
    if (key === sphereKey && sphereCanvas.width === size) return;
    paintSphere(size);
    sphereKey = key;
  }

  function fit() {
    canvas.style.width = "236px";
    canvas.style.height = "236px";
  }

  function draw(detail) {
    fit();
    var g = geometry();
    var size = detail || (drag || fly ? 140 : 96);
    ctx.clearRect(0, 0, g.w, g.h);
    stars.forEach(function (star) {
      ctx.beginPath();
      ctx.arc(star.x * g.w, star.y * g.h, star.r * (g.w / 900), 0, Math.PI * 2);
      ctx.fillStyle = "rgba(226, 238, 248, " + star.a + ")";
      ctx.fill();
    });
    ctx.beginPath();
    ctx.ellipse(g.cx, g.cy + g.radius * 1.02, g.radius * 0.58, g.radius * 0.055, 0, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(0, 0, 0, 0.32)";
    ctx.fill();
    var halo = ctx.createRadialGradient(g.cx, g.cy, g.radius * 0.9, g.cx, g.cy, g.radius * 1.28);
    halo.addColorStop(0, "rgba(132, 206, 236, 0)");
    halo.addColorStop(0.62, "rgba(148, 214, 240, 0.45)");
    halo.addColorStop(1, "rgba(148, 214, 240, 0)");
    ctx.beginPath();
    ctx.arc(g.cx, g.cy, g.radius * 1.28, 0, Math.PI * 2);
    ctx.fillStyle = halo;
    ctx.fill();
    if (earth || mask) {
      paintSphereCached(size);
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(sphereCanvas, g.cx - g.radius, g.cy - g.radius, g.radius * 2, g.radius * 2);
    }
    ctx.save();
    ctx.beginPath();
    ctx.arc(g.cx, g.cy, g.radius - 1, 0, Math.PI * 2);
    ctx.clip();
    drawGraticule(g, earth ? "rgba(255,255,255,0.10)" : "rgba(255,255,255,0.18)");
    if (!earth) {
      ctx.strokeStyle = "rgba(244, 255, 248, 0.34)";
      ctx.lineWidth = Math.max(1.1, g.radius * 0.0035);
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      rings.forEach(function (ring) { strokeCoast(ring, g); });
    }
    ctx.restore();
    ctx.beginPath();
    ctx.arc(g.cx, g.cy, g.radius, 0, Math.PI * 2);
    ctx.strokeStyle = "rgba(214, 242, 255, 0.85)";
    ctx.lineWidth = Math.max(1.6, g.radius * 0.009);
    ctx.stroke();
    drawMarker(marker.lat, marker.lon, markerColor, g.radius * 0.02);
    extras.forEach(function (item) {
      drawMarker(item.lat, item.lon, item.color || "#fff7e6", g.radius * 0.012);
    });
    if (runFx.on) drawDownloadFx(g);
  }

  function strokeCoast(ring, g) {
    var projected = ring.map(function (pt) { return project(pt[1], pt[0]); });
    ctx.beginPath();
    var open = false;
    projected.forEach(function (point) {
      if (point.z < 0.02) {
        open = false;
        return;
      }
      var screen = toScreen(point, g);
      if (!open) ctx.moveTo(screen.x, screen.y);
      else ctx.lineTo(screen.x, screen.y);
      open = true;
    });
    ctx.stroke();
  }

  function drawGraticule(g, color) {
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = Math.max(0.8, g.radius * 0.0025);
    [-60, -30, 0, 30, 60].forEach(function (lat) {
      strokeLine(function (step) { return [lat, -180 + step * 12]; }, 30);
    });
    [-120, -60, 0, 60, 120, 180].forEach(function (lon) {
      strokeLine(function (step) { return [-80 + step * 10, lon]; }, 16);
    });
    ctx.restore();
  }

  function strokeLine(at, count) {
    ctx.beginPath();
    var open = false;
    for (var step = 0; step <= count; step++) {
      var pair = at(step);
      var point = project(pair[0], pair[1]);
      if (point.z < 0.02) {
        open = false;
        continue;
      }
      var screen = toScreen(point);
      if (!open) ctx.moveTo(screen.x, screen.y);
      else ctx.lineTo(screen.x, screen.y);
      open = true;
    }
    ctx.stroke();
  }

  function drawMarker(lat, lon, color, size) {
    var point = project(lat, lon);
    if (point.z < 0.04) return;
    var screen = toScreen(point);
    var halo = ctx.createRadialGradient(screen.x, screen.y, size * 0.2, screen.x, screen.y, size * 3.2);
    halo.addColorStop(0, "rgba(255, 196, 70, 0.55)");
    halo.addColorStop(1, "rgba(255, 196, 70, 0)");
    ctx.beginPath();
    ctx.arc(screen.x, screen.y, size * 3.2, 0, Math.PI * 2);
    ctx.fillStyle = halo;
    ctx.fill();
    ctx.beginPath();
    ctx.arc(screen.x, screen.y, size, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();
    ctx.lineWidth = Math.max(1.5, size * 0.28);
    ctx.strokeStyle = "#fffaf0";
    ctx.stroke();
  }

  function setPlace(next) {
    place = next;
    marker = { lat: next.lat, lon: next.lon };
    document.getElementById("lat").value = Number(next.lat).toFixed(2);
    document.getElementById("lon").value = Number(next.lon).toFixed(2);
    document.getElementById("place-name").textContent = next.label || next.name || "Selected point";
    var caption = (next.country || "Open ocean") + "  ·  " + Number(next.lat).toFixed(2) + ", " + Number(next.lon).toFixed(2);
    document.getElementById("globe-caption").textContent = caption;
    flyTo(next.lat, next.lon);
  }

  var fly = null;
  function flyTo(lat, lon) {
    fly = {
      fromLon: lon0,
      fromLat: lat0,
      toLon: lon,
      toLat: Math.max(-70, Math.min(70, lat)),
      t: 0
    };
  }

  function stepFly() {
    if (!fly) return;
    fly.t = Math.min(1, fly.t + 0.06);
    var ease = 1 - Math.pow(1 - fly.t, 3);
    var dlon = ((fly.toLon - fly.fromLon + 540) % 360) - 180;
    lon0 = fly.fromLon + dlon * ease;
    lat0 = fly.fromLat + (fly.toLat - fly.fromLat) * ease;
    if (fly.t >= 1) fly = null;
  }

  async function lookup(lat, lon) {
    var response = await fetch("/api/places?lat=" + lat + "&lon=" + lon);
    var body = await response.json();
    setPlace(body);
  }

  function readPlaceFromFields() {
    place.lat = Number(document.getElementById("lat").value);
    place.lon = Number(document.getElementById("lon").value);
    place.label = document.getElementById("place-name").textContent;
    return place;
  }

  function pointsForRun() {
    readPlaceFromFields();
    if (scaleId === "country" && place.cities && place.cities.length) {
      return place.cities.map(function (city) {
        return { name: city.name, lat: city.lat, lon: city.lon };
      });
    }
    return [{ name: place.label || place.name, lat: place.lat, lon: place.lon }];
  }

  async function askIntent() {
    var text = document.getElementById("ask-text").value.trim();
    var reply = document.getElementById("ask-reply");
    if (!text) {
      reply.textContent = "Describe what you want to simulate first.";
      return;
    }
    reply.textContent = "Planning…";
    paintWorkflow([]);
    document.getElementById("ask-send").disabled = true;
    var payload = {
      text: text,
      place: place,
      scale: scaleId,
      preset: preset,
      engine: engine,
      spinup_days: spinupDays,
      start: document.getElementById("start-date").value,
      end: document.getElementById("end-date").value
    };
    try {
      var body = await streamWorkflow(payload, function (steps) {
        paintWorkflow(steps);
        var last = steps[steps.length - 1];
        if (last && last.detail) reply.textContent = (last.agent || "crew") + " · " + last.detail;
      });
      if (body && body.needs_key) {
        applyIntent(body);
        pendingRun = true;
        openKeyDialog(body.source);
        return;
      }
      applyIntent(body);
    } catch (error) {
      reply.textContent = error.message || String(error);
    } finally {
      document.getElementById("ask-send").disabled = false;
    }
  }

  async function streamWorkflow(payload, onSteps) {
    var steps = [];
    var response = await fetch("/api/workflow?stream=1", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/x-ndjson" },
      body: JSON.stringify(payload)
    });
    if (!response.ok && response.status !== 401) {
      var failed = {};
      try { failed = await response.json(); } catch (ignore) {}
      throw new Error(failed.error || "Could not read that.");
    }
    if (!response.body || !response.body.getReader) {
      var fallback = await response.json();
      if (fallback.steps) onSteps(fallback.steps);
      return fallback;
    }
    var reader = response.body.getReader();
    var decoder = new TextDecoder();
    var buf = "";
    var body = null;
    while (true) {
      var chunk = await reader.read();
      if (chunk.done) break;
      buf += decoder.decode(chunk.value, { stream: true });
      var nl;
      while ((nl = buf.indexOf("\n")) >= 0) {
        var line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (!line) continue;
        var event = JSON.parse(line);
        if (event.event === "step") {
          steps.push({
            agent: event.agent,
            tool: event.tool,
            ok: event.ok !== false,
            detail: event.detail
          });
          onSteps(steps);
        } else if (event.event === "done") {
          body = event.body || {};
          if (body.steps && body.steps.length) onSteps(body.steps);
        } else if (event.event === "error") {
          throw new Error(event.error || "Could not read that.");
        }
      }
    }
    if (!body) throw new Error("The crew did not finish.");
    return body;
  }

  function applyIntent(body) {
    var replyText = body.reply || "";
    document.getElementById("ask-reply").textContent = replyText +
      (body.framework ? "  ·  " + body.framework : "") +
      (body.source && body.source !== body.framework ? "  ·  " + body.source : "");
    paintWorkflow(body.steps || []);
    var bits = [];
    if (body.place) bits.push(body.place.label);
    if (body.start && body.end) bits.push(body.start + " → " + body.end);
    if (body.scale) bits.push(body.scale);
    if (body.preset) bits.push(body.preset);
    if (body.weather) bits.push(body.weather);
    if (body.forcing) bits.push(body.forcing);
    if (body.spinup_days != null) bits.push("spin-up " + formatSpinup(body.spinup_days));
    if (body.engine) bits.push(body.engine);
    document.getElementById("ask-intent").textContent = bits.join(" · ");
    if (body.place) setPlace(body.place);
    if (body.start) document.getElementById("start-date").value = body.start;
    if (body.end) document.getElementById("end-date").value = body.end;
    if (body.scale) scaleId = body.scale;
    if (body.preset) preset = "USURF";
    if (body.forcing) forcingId = body.forcing;
    if (body.spinup_days != null) {
      spinupDays = Number(body.spinup_days);
      paintSpinup();
    }
    if (body.engine) engine = body.engine;
    paintScales();
    paintForcing();
    paintEngine();
    if (body.needs_key) {
      pendingRun = body.action === "run";
      openKeyDialog(body.source);
      return;
    }
    if (body.result) {
      result = body.result;
      extras = body.result.scale === "country" ? body.result.points || [] : [];
      showResult(body.result);
      showStep(4);
      draw(140);
      return;
    }
    if (body.action === "run" && (body.place || engine !== "clmu")) {
      showStep(3);
      fillSummary();
      run(body.weather === "archive");
      return;
    }
    if (body.place || body.start || body.scale || body.engine) showStep(3);
  }

  function paintWorkflow(steps) {
    var box = document.getElementById("ask-workflow");
    if (!box) return;
    if (!steps || !steps.length) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    box.hidden = false;
    box.innerHTML = steps.map(function (step) {
      return "<li class=\"" + (step.ok ? "ok" : "err") + "\"><b>" +
        (step.agent || "crew") + "</b>" + (step.tool || "") +
        (step.detail ? " — " + step.detail : "") + "</li>";
    }).join("");
  }

  function sleep(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  function setRunStage(index, weatherText, surfaceText, columnText, chartText, spinupText) {
    var track = document.getElementById("run-track");
    if (!track) return;
    track.hidden = false;
    track.querySelectorAll("li").forEach(function (item, itemIndex) {
      item.classList.toggle("active", itemIndex === index);
      item.classList.toggle("done", itemIndex < index);
    });
    if (weatherText) document.getElementById("stage-weather").textContent = weatherText;
    if (surfaceText) document.getElementById("stage-surface").textContent = surfaceText;
    if (columnText) document.getElementById("stage-column").textContent = columnText;
    if (chartText) document.getElementById("stage-charts").textContent = chartText;
    if (spinupText && document.getElementById("stage-spinup")) {
      document.getElementById("stage-spinup").textContent = spinupText;
    }
  }

  function startRunFx() {
    runFx.on = true;
    runFx.t0 = performance.now();
    if (!runFx.frame) runFx.frame = requestAnimationFrame(tickRunFx);
  }

  function stopRunFx() {
    runFx.on = false;
    if (runFx.frame) {
      cancelAnimationFrame(runFx.frame);
      runFx.frame = 0;
    }
  }

  function tickRunFx() {
    if (!runFx.on) {
      runFx.frame = 0;
      return;
    }
    lon0 += 0.55;
    draw(110);
    runFx.frame = requestAnimationFrame(tickRunFx);
  }

  function drawDownloadFx(g) {
    var point = project(marker.lat, marker.lon);
    if (point.z < 0.04) return;
    var screen = toScreen(point);
    var t = (performance.now() - runFx.t0) / 1000;
    for (var i = 0; i < 3; i++) {
      var phase = (t * 0.75 + i / 3) % 1;
      ctx.beginPath();
      ctx.arc(screen.x, screen.y, 6 + phase * g.radius * 0.62, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(240, 193, 75, " + (0.62 * (1 - phase)) + ")";
      ctx.lineWidth = 2;
      ctx.stroke();
    }
    for (var k = 0; k < 10; k++) {
      var u = (t * 0.6 + k / 10) % 1;
      var ang = -Math.PI / 2 + (k - 4.5) * 0.22;
      var dist = (1 - u) * g.radius * 0.95;
      ctx.beginPath();
      ctx.arc(screen.x + Math.cos(ang) * dist, screen.y + Math.sin(ang) * dist, 1.6 + 1.4 * u, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(126, 184, 212, " + (0.12 + 0.88 * u) + ")";
      ctx.fill();
    }
  }

  async function run(useArchive) {
    var status = document.getElementById("run-status");
    var buttonA = document.getElementById("run-archive");
    var buttonB = document.getElementById("run-clear");
    if (useArchive && engine === "clmu") {
      var needed = currentSource();
      if (needed.needs_key && !needed.has_key) {
        pendingRun = true;
        status.textContent = needed.label + " needs an API key. Paste it in the popup.";
        openKeyDialog(needed.id);
        return;
      }
    }
    buttonA.disabled = true;
    buttonB.disabled = true;
    document.body.classList.add("running");
    startRunFx();
    setRunStage(
      0,
      useArchive ? (currentSource().label + "…") : "Clear-sky day…",
      "U-Surf 1 km cell",
      engine === "clmu" ? "CLMU canyon" : "JULES point",
      "Waiting"
    );
    var started = performance.now();
    try {
      var payload = {
        engine: engine,
        scale: scaleId,
        preset: preset,
        start: document.getElementById("start-date").value,
        end: document.getElementById("end-date").value,
        place: place,
        weather: useArchive ? "archive" : "clear-sky",
        forcing: forcingId,
        source: forcingId,
        spinup_days: spinupDays
      };
      if (engine === "clmu") {
        status.textContent = useArchive
          ? "Fetching hourly weather on this server…"
          : "Building a clear-sky day and sampling the surface…";
      } else {
        status.textContent = "Starting JULES at Kings College (ERA5, 1 day)…";
        payload.dataset_id = "kcl-era5";
        payload.run_start = "2012-04-01 00:00:00";
        payload.run_end = "2012-04-02 00:00:00";
      }
      var pending = fetch("/api/globe/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }).then(function (response) {
        return response.json().then(function (body) {
          if (response.status === 401 && body.needs_key) {
            var denied = new Error(body.error || "This archive needs an API key.");
            denied.needsKey = true;
            denied.source = body.source || forcingId;
            throw denied;
          }
          if (!response.ok) throw new Error(body.error || "The run failed.");
          return body;
        });
      });
      var body = await pending;
      var ms = Math.round(performance.now() - started);
      var hours = ((body.composite || (body.members && body.members[0]) || {}).hours || []).length;
      var reused = !!(body.library && body.library.cached);
      setRunStage(
        1,
        useArchive
          ? (reused ? "Library hit · " + (ms / 1000).toFixed(1) + " s" : "Downloaded " + (hours || "") + " h · " + (ms / 1000).toFixed(1) + " s")
          : "Clear-sky · " + (ms / 1000).toFixed(1) + " s",
        body.surface && body.surface.ht_roof
          ? "H " + body.surface.ht_roof + " m · H/W " + body.surface.canyon_hwr
          : null
      );
      await sleep(reused || !useArchive ? 420 : 280);
      var spunHours = body.spinup_hours || (spinupDays * 24);
      setRunStage(
        2,
        null,
        null,
        null,
        null,
        engine === "clmu"
          ? (spinupDays ? formatSpinup(spinupDays) + " · " + spunHours + " h" : "Skipped")
          : "JULES dump / namelist"
      );
      await sleep(280);
      setRunStage(3, null, null, hours ? hours + " h analysis" : "Integrating");
      await sleep(360);
      result = body;
      extras = body.scale === "country" ? body.points || [] : [];
      var stack = document.querySelector(".chart-stack");
      if (stack) stack.classList.remove("reveal");
      showResult(body);
      if (stack) {
        stack.classList.add("reveal");
      }
      setRunStage(4, null, null, null, "Ready");
      await sleep(280);
      status.textContent = engine === "clmu"
        ? (useArchive
          ? (reused ? "Reused " + currentSource().label + " from the library. " : "Downloaded " + currentSource().label + ". ")
          : "Clear-sky forcing applied. ") +
          (hours ? hours + " hours. " : "") +
          (ms < 1000 ? ms + " ms." : (ms / 1000).toFixed(1) + " s.")
        : "JULES " + (body.run && body.run.status ? body.run.status : "finished") + ".";
      showStep(4);
      draw(140);
    } catch (error) {
      setRunStage(0);
      status.textContent = error.message || String(error);
      if (error.needsKey) {
        pendingRun = true;
        openKeyDialog(error.source);
      }
    } finally {
      document.body.classList.remove("running");
      stopRunFx();
      draw(140);
      buttonA.disabled = false;
      buttonB.disabled = false;
    }
  }

  var STEPS = ["Place", "Dates", "Scale", "Run", "Result"];
  var step = 0;

  function showStep(index) {
    step = Math.max(0, Math.min(STEPS.length - 1, index));
    document.querySelectorAll(".step").forEach(function (panel) {
      panel.hidden = false;
      panel.classList.toggle("current", Number(panel.dataset.step) === step);
    });
    document.querySelectorAll("#rail button").forEach(function (button, buttonIndex) {
      button.classList.toggle("active", buttonIndex === step);
      button.classList.toggle("done", buttonIndex < step);
    });
    var bar = document.getElementById("flow-bar");
    if (bar) bar.style.width = ((step + 1) / STEPS.length * 100) + "%";
    if (step === 3) fillSummary();
    var current = document.querySelector(".step.current");
    if (current) current.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function fillSummary() {
    var line = document.getElementById("binding-line");
    if (!line) return;
    var names = { point: "Point", district: "District", city: "City", country: "Country" };
    var engineNames = { clmu: "CLMU", urban_heat: "JULES+heat", urban_fabric: "JULES fabric", urban_simple: "JULES simple" };
    line.textContent = document.getElementById("place-name").textContent + "  ·  " +
      document.getElementById("start-date").value + " → " + document.getElementById("end-date").value +
      "  ·  " + (names[scaleId] || scaleId) + "  ·  U-Surf  ·  " +
      currentSource().label + "  ·  spin-up " + formatSpinup(spinupDays) + "  ·  " + (engineNames[engine] || engine);
  }

  function paintEngine() {
    document.querySelectorAll("#engine-pick button").forEach(function (button) {
      button.classList.toggle("active", button.dataset.engine === engine);
    });
    var archive = document.getElementById("run-archive");
    var clear = document.getElementById("run-clear");
    if (engine === "clmu") {
      archive.textContent = "Download " + currentSource().label + " and run";
      clear.textContent = "Run with clear-sky forcing";
      clear.hidden = false;
    } else {
      archive.textContent = "Run JULES (KCL ERA5, 1 day)";
      clear.hidden = true;
      flyTo(51.511, -0.116);
    }
  }

  function showResult(body) {
    var stats = body.stats || {};
    var isJules = body.engine === "jules";
    document.getElementById("result-stats").innerHTML = [
      [(stats.mean_canyon_c == null ? (stats.mean_air_c == null ? "—" : stats.mean_air_c + "°C") : stats.mean_canyon_c + "°C"), isJules ? "1.5 m air" : "Canyon"],
      [(stats.mean_air_c == null ? "—" : stats.mean_air_c + "°C"), "Forcing air"],
      [(stats.mean_uhi_c == null ? "—" : (stats.mean_uhi_c >= 0 ? "+" : "") + stats.mean_uhi_c + " K"), "Mean UHI"],
      [(stats.peak_canyon_c == null ? "—" : stats.peak_canyon_c + "°C"), "Peak canyon"]
    ].map(function (item) {
      return "<div class=\"stat\"><b>" + item[0] + "</b><span>" + item[1] + "</span></div>";
    }).join("");
    var title = ((body.place && body.place.name) || "Place") + " · " + (isJules ? body.mode : body.scale) + " · " + body.start + " → " + body.end;
    document.getElementById("result-title").textContent = title;
    document.getElementById("result-kicker").textContent = body.note || "";
    document.getElementById("result-note").textContent = isJules
      ? ""
      : (body.checks && body.checks.physics ? body.checks.physics + ". " : "") +
        (body.checks && body.checks.air_follows_forcing ? "Hourly canyon air is driven by the downloaded forcing." : "");
    paintForcingCard(body);
    paintSurfaceCard(body);
    if (isJules && body.charts && body.charts.panels && body.charts.panels.length) {
      var air = body.charts.panels.find(function (panel) { return panel.variable === "t1p5m_gb"; }) || body.charts.panels[0];
      renderChart("chart-temp", "legend-temp", {
        unit: "°C",
        lines: [{ name: air.long_name || "1.5 m air", color: "#f0c14b", values: air.values || air.diurnal || [] }]
      });
      ["chart-uhi", "chart-qh", "chart-sw", "chart-met"].forEach(function (id) {
        renderChart(id, id.replace("chart-", "legend-"), { unit: "", lines: [] });
      });
      document.getElementById("member-list").innerHTML = "<div class=\"member\"><b>" + (body.dataset && body.dataset.label || "JULES") + "</b><span>" + (body.run && body.run.run_id || "") + " · " + (body.run_start || "") + " → " + (body.run_end || "") + "</span></div>";
      document.getElementById("temp-legend").hidden = false;
      if (body.stats && body.stats.mean_air_c != null) markerColor = colorForTemp(body.stats.mean_air_c);
      draw(140);
      return;
    }
    var hours = (body.composite || (body.members && body.members[0]) || {}).hours || [];
    var times = hours.map(function (row) { return row.time; });
    var tempLines;
    if (body.composite) {
      tempLines = [
        { name: "City-mix canyon", color: "#f0c14b", values: body.composite.hours.map(function (row) { return row.t_canyon_c; }) },
        { name: "Forcing air", color: "#7eb8d4", values: body.composite.hours.map(function (row) { return row.t_air_c; }) },
        { name: "Rural", color: "#7dcea0", values: body.composite.hours.map(function (row) { return row.t_rural_c; }) }
      ];
    } else if (body.members.length === 1) {
      tempLines = [
        { name: "Canyon", color: "#f0c14b", values: hours.map(function (row) { return row.t_canyon_c; }) },
        { name: "Roof", color: "#d6452b", values: hours.map(function (row) { return row.t_roof_c; }) },
        { name: "Forcing air", color: "#7eb8d4", values: hours.map(function (row) { return row.t_air_c; }) },
        { name: "Rural", color: "#7dcea0", values: hours.map(function (row) { return row.t_rural_c; }) }
      ];
    } else {
      var colors = ["#f0c14b", "#7dcea0", "#7eb8d4", "#e07a5f", "#c9ada7", "#81b29a", "#e9c46a", "#f4a261"];
      tempLines = body.members.map(function (member, index) {
        return { name: member.name, color: colors[index % colors.length], values: member.hours.map(function (row) { return row.t_canyon_c; }) };
      });
    }
    renderChart("chart-temp", "legend-temp", { unit: "°C", times: times, fill: true, lines: tempLines });
    renderChart("chart-uhi", "legend-uhi", {
      unit: "K",
      times: times,
      zero: true,
      lines: seriesFor(body, "uhi_canyon_c", "Canyon − forcing air", "#e07a5f")
    });
    renderChart("chart-qh", "legend-qh", {
      unit: "W/m²",
      times: times,
      zero: true,
      lines: seriesFor(body, "qh", "Sensible heat", "#f0c14b")
    });
    renderChart("chart-sw", "legend-sw", {
      unit: "W/m²",
      times: times,
      fill: true,
      lines: seriesFor(body, "sw_down", "Shortwave down", "#f4a261")
    });
    renderChart("chart-met", "legend-met", {
      unit: "",
      times: times,
      lines: [
        { name: "Humidity %", color: "#7eb8d4", values: hours.map(function (row) { return row.rh_pct; }) },
        { name: "Wind m/s", color: "#e9c46a", values: hours.map(function (row) { return row.wind; }) },
        { name: "Rain mm", color: "#81b29a", values: hours.map(function (row) { return row.precip_mm; }) }
      ]
    });
    markerColor = colorForTemp(body.stats.mean_canyon_c);
    if (body.scale === "country") {
      extras = body.members.map(function (member) {
        return { lat: member.lat, lon: member.lon, color: colorForTemp(member.stats.mean_canyon_c) };
      });
    }
    document.getElementById("temp-legend").hidden = false;
    draw(140);
    document.getElementById("member-list").innerHTML = body.members.map(function (member) {
      var surface = member.surface || {};
      return "<div class=\"member\"><b>" + member.name + "</b><span>" + member.preset_label +
        " · H/W " + (surface.canyon_hwr != null ? surface.canyon_hwr : "—") +
        " · canyon " + member.stats.mean_canyon_c + "°C · peak " + member.stats.peak_canyon_c + "°C" +
        (member.checks && member.checks.air_follows_forcing ? " · forcing OK" : "") +
        "</span></div>";
    }).join("");
  }

  function seriesFor(body, key, singleName, singleColor) {
    if (body.scale === "country" && body.members.length > 1) {
      var palette = ["#f0c14b", "#7dcea0", "#7eb8d4", "#e07a5f", "#c9ada7", "#81b29a", "#e9c46a", "#f4a261"];
      return body.members.map(function (member, index) {
        return { name: member.name, color: palette[index % palette.length], values: member.hours.map(function (row) { return row[key]; }) };
      });
    }
    var hours = (body.composite || body.members[0]).hours;
    return [{ name: singleName, color: singleColor, values: hours.map(function (row) { return row[key]; }) }];
  }

  function paintForcingCard(body) {
    var card = document.getElementById("forcing-card");
    if (!card) return;
    var archive = body.weather === "archive" || body.engine === "jules";
    var hours = ((body.composite || (body.members && body.members[0]) || {}).hours || []).length;
    card.innerHTML = "<h3>Forcing <span class=\"badge" + (archive ? "" : " warn") + "\">" +
      (archive ? "observed archive" : "clear-sky") + "</span></h3>" +
      "<p>" + (body.weather_provider || (archive ? "Hourly meteorological driving data" : "Diagnostic clear-sky weather")) + "</p>" +
      "<dl>" +
      "<dt>Period</dt><dd>" + body.start + " → " + body.end + (hours ? " · " + hours + " h" : "") + "</dd>" +
      "<dt>Place</dt><dd>" + ((body.place && body.place.name) || "—") +
      (body.place && body.place.lat != null ? " · " + Number(body.place.lat).toFixed(2) + "°, " + Number(body.place.lon).toFixed(2) + "°" : "") + "</dd>" +
      "<dt>Fields</dt><dd>" + (body.engine === "jules" ? "JULES NetCDF ERA5 at Kings College" : "2 m T, RH, 10 m wind, SW, rain · UTC") + "</dd>" +
      (body.library && body.library.path ? "<dt>Stored</dt><dd>" + shortPath(body.library.path) + (body.library.cached ? " · reused" : " · new download") + "</dd>" : "") +
      (body.engine === "clmu" ? "<dt>Spin-up</dt><dd>" + (body.spinup_note || (body.spinup_days ? formatSpinup(body.spinup_days) + " (" + (body.spinup_hours || body.spinup_days * 24) + " h discarded)" : "none")) +
        (body.spinup_rmse_c != null ? " · last-cycle RMSE " + body.spinup_rmse_c + " K" : "") + "</dd>" : "") +
      "</dl>";
  }

  function paintSurfaceCard(body) {
    var card = document.getElementById("surface-card");
    if (!card) return;
    if (body.engine === "jules") {
      card.innerHTML = "<h3>Surface <span class=\"badge\">KCL urban</span></h3>" +
        "<p>JULES urban tiles at Kings College London. Geometry comes from the KCL namelist, not from U-Surf.</p>";
      return;
    }
    var surface = body.surface || body.local_surface || (body.members && body.members[0] && body.members[0].surface) || {};
    card.innerHTML = "<h3>Surface <span class=\"badge\">" + (surface.preset || surface.source || "") + "</span></h3>" +
      "<p>" + (surface.kind || "Urban canyon morphology and fabric albedo — not a land-cover map.") + "</p>" +
      canyonSvg(surface) +
      "<dl>" +
      "<dt>Fabric</dt><dd>" + (surface.label || "—") + (surface.class ? " · class " + surface.class : "") + "</dd>" +
      "<dt>H/W</dt><dd>" + fmt(surface.canyon_hwr) + "</dd>" +
      "<dt>Roof height</dt><dd>" + fmt(surface.ht_roof) + " m</dd>" +
      "<dt>Roof fraction</dt><dd>" + pct(surface.wtlunit_roof) + "</dd>" +
      "<dt>Pervious road</dt><dd>" + pct(surface.wtroad_perv) + "</dd>" +
      "<dt>Albedo</dt><dd>roof " + fmt(surface.alb_roof) + " · wall " + fmt(surface.alb_wall) + " · road " + fmt(surface.alb_improad) + "</dd>" +
      (surface.lat != null ? "<dt>Grid</dt><dd>" + Number(surface.lat).toFixed(4) + "°, " + Number(surface.lon).toFixed(4) + "°</dd>" : "") +
      (surface.path ? "<dt>Stored</dt><dd>" + shortPath(surface.path) + "</dd>" : "") +
      "</dl>";
  }

  function canyonSvg(surface) {
    var hwr = Number(surface.canyon_hwr) || 1.6;
    var perv = Math.max(0.04, Number(surface.wtroad_perv) || 0.15);
    var road = 90;
    var wall = Math.max(28, Math.min(62, road * hwr * 0.42));
    var roof = 48;
    var ground = 78;
    var left = 18;
    var right = left + roof + road;
    var sky = ground - wall;
    var green = road * perv;
    return "<svg class=\"canyon-mini\" viewBox=\"0 0 220 96\" preserveAspectRatio=\"xMidYMid meet\">" +
      "<rect x=\"" + left + "\" y=\"" + sky + "\" width=\"" + roof + "\" height=\"" + wall + "\" fill=\"#c47a5a\" stroke=\"#1d2430\"/>" +
      "<rect x=\"" + left + "\" y=\"" + (sky - 10) + "\" width=\"" + roof + "\" height=\"10\" fill=\"#8d4a3a\" stroke=\"#1d2430\"/>" +
      "<rect x=\"" + right + "\" y=\"" + sky + "\" width=\"" + roof + "\" height=\"" + wall + "\" fill=\"#9a6a58\" stroke=\"#1d2430\"/>" +
      "<rect x=\"" + right + "\" y=\"" + (sky - 10) + "\" width=\"" + roof + "\" height=\"10\" fill=\"#8d4a3a\" stroke=\"#1d2430\"/>" +
      "<rect x=\"" + (left + roof) + "\" y=\"" + (ground - 10) + "\" width=\"" + (road - green) + "\" height=\"10\" fill=\"#5d5a56\" stroke=\"#1d2430\"/>" +
      "<rect x=\"" + (left + roof + road - green) + "\" y=\"" + (ground - 10) + "\" width=\"" + green + "\" height=\"10\" fill=\"#3f6b45\" stroke=\"#1d2430\"/>" +
      "<text x=\"18\" y=\"14\" font-size=\"11\" fill=\"#1d2430\">H/W " + hwr.toFixed(2) + " · " + (surface.ht_roof != null ? Number(surface.ht_roof).toFixed(0) + " m roof" : "") + "</text>" +
      "</svg>";
  }

  function shortPath(path) {
    var text = String(path || "");
    var mark = text.lastIndexOf("/library/");
    return mark >= 0 ? text.slice(mark + 1) : text.split("/").slice(-3).join("/");
  }

  function fmt(value) {
    return value == null || value === "" ? "—" : String(value);
  }

  function pct(value) {
    return value == null ? "—" : Math.round(Number(value) * 100) + "%";
  }

  function renderChart(canvasId, legendId, spec) {
    var canvas = document.getElementById(canvasId);
    var legend = document.getElementById(legendId);
    var lines = (spec.lines || []).filter(function (line) { return line && line.values && line.values.length; });
    if (legend) {
      legend.innerHTML = lines.map(function (line) {
        return "<span><i style=\"background:" + line.color + "\"></i>" + line.name + "</span>";
      }).join("");
    }
    if (!canvas) return;
    drawChart(canvas, { unit: spec.unit || "", times: spec.times || [], lines: lines, fill: spec.fill, zero: spec.zero });
  }

  function colorForTemp(value) {
    var t = Math.max(0, Math.min(1, (Number(value) - 0) / 40));
    var r = Math.round(28 + 196 * t);
    var g = Math.round(110 + 70 * Math.sin(Math.PI * t));
    var b = Math.round(196 * (1 - t));
    return "rgb(" + r + "," + g + "," + b + ")";
  }

  function drawChart(target, spec) {
    var cssW = Math.max(280, target.clientWidth || 640);
    var cssH = Math.max(140, target.clientHeight || 180);
    var dpr = Math.min(2, window.devicePixelRatio || 1);
    target.width = Math.round(cssW * dpr);
    target.height = Math.round(cssH * dpr);
    var pen = target.getContext("2d");
    pen.setTransform(dpr, 0, 0, dpr, 0, 0);
    var w = cssW;
    var h = cssH;
    pen.clearRect(0, 0, w, h);
    pen.fillStyle = "#161d27";
    pen.fillRect(0, 0, w, h);
    var lines = spec.lines || [];
    var values = [];
    lines.forEach(function (line) {
      line.values.forEach(function (value) {
        if (value != null && isFinite(value)) values.push(value);
      });
    });
    var left = 46;
    var right = 14;
    var top = 14;
    var bottom = 28;
    if (!values.length) {
      pen.fillStyle = "#6b7785";
      pen.font = "12px sans-serif";
      pen.fillText("No series", left, h / 2);
      return;
    }
    var min = Math.min.apply(null, values);
    var max = Math.max.apply(null, values);
    if (spec.zero) {
      min = Math.min(min, 0);
      max = Math.max(max, 0);
    }
    var pad = (max - min) || 1;
    min -= pad * 0.08;
    max += pad * 0.08;
    if (max - min < 1) {
      max = min + 1;
    }
    function xOf(index, n) {
      return left + (w - left - right) * (n <= 1 ? 0.5 : index / (n - 1));
    }
    function yOf(value) {
      return top + (h - top - bottom) * (1 - (value - min) / (max - min));
    }
    pen.strokeStyle = "rgba(255,255,255,0.08)";
    pen.fillStyle = "#8b98a5";
    pen.font = "11px sans-serif";
    pen.textAlign = "right";
    var ticks = 4;
    for (var t = 0; t <= ticks; t++) {
      var frac = t / ticks;
      var gy = top + (h - top - bottom) * frac;
      var gv = max - (max - min) * frac;
      pen.beginPath();
      pen.moveTo(left, gy);
      pen.lineTo(w - right, gy);
      pen.stroke();
      pen.fillText(formatTick(gv, spec.unit), left - 6, gy + 4);
    }
    if (spec.zero && min < 0 && max > 0) {
      pen.strokeStyle = "rgba(255,255,255,0.28)";
      pen.beginPath();
      pen.moveTo(left, yOf(0));
      pen.lineTo(w - right, yOf(0));
      pen.stroke();
    }
    lines.forEach(function (line, lineIndex) {
      var n = line.values.length;
      if (spec.fill && lineIndex === 0) {
        pen.beginPath();
        line.values.forEach(function (value, index) {
          var x = xOf(index, n);
          var y = yOf(value == null ? min : value);
          if (index === 0) pen.moveTo(x, y);
          else pen.lineTo(x, y);
        });
        pen.lineTo(xOf(n - 1, n), yOf(Math.max(0, min)));
        pen.lineTo(xOf(0, n), yOf(Math.max(0, min)));
        pen.closePath();
        pen.fillStyle = hexAlpha(line.color, 0.18);
        pen.fill();
      }
      pen.beginPath();
      var started = false;
      line.values.forEach(function (value, index) {
        if (value == null || !isFinite(value)) {
          started = false;
          return;
        }
        var x = xOf(index, n);
        var y = yOf(value);
        if (!started) {
          pen.moveTo(x, y);
          started = true;
        } else {
          pen.lineTo(x, y);
        }
      });
      pen.strokeStyle = line.color;
      pen.lineWidth = lineIndex === 0 ? 2.4 : 1.8;
      pen.stroke();
    });
    var times = spec.times || [];
    if (times.length) {
      pen.fillStyle = "#8b98a5";
      pen.textAlign = "center";
      pen.font = "10px sans-serif";
      timeLabels(times).forEach(function (item) {
        pen.fillText(item.label, xOf(item.index, times.length), h - 8);
      });
    }
    pen.textAlign = "left";
  }

  function formatTick(value, unit) {
    var abs = Math.abs(value);
    var text = abs >= 100 ? value.toFixed(0) : abs >= 10 ? value.toFixed(1) : value.toFixed(1);
    return unit ? text : text;
  }

  function hexAlpha(color, alpha) {
    if (color.charAt(0) === "#" && (color.length === 7)) {
      var r = parseInt(color.slice(1, 3), 16);
      var g = parseInt(color.slice(3, 5), 16);
      var b = parseInt(color.slice(5, 7), 16);
      return "rgba(" + r + "," + g + "," + b + "," + alpha + ")";
    }
    return color;
  }

  function timeLabels(times) {
    if (!times.length) return [];
    var marks = [];
    function stamp(text) {
      var iso = String(text || "");
      var day = iso.slice(0, 10);
      var hour = iso.slice(11, 16);
      return { day: day, hour: hour, label: hour === "00:00" || !hour ? day.slice(5) : hour };
    }
    var first = stamp(times[0]);
    var last = stamp(times[times.length - 1]);
    marks.push({ index: 0, label: first.day.slice(5) + " " + (first.hour || "") });
    var mid = Math.floor((times.length - 1) / 2);
    if (mid > 0) marks.push({ index: mid, label: stamp(times[mid]).label });
    if (times.length > 1) marks.push({ index: times.length - 1, label: last.day.slice(5) + " " + (last.hour || "") });
    return marks;
  }

  canvas.addEventListener("pointerenter", function () { hovering = true; draw(140); });
  canvas.addEventListener("pointerleave", function () { hovering = false; });
  canvas.addEventListener("pointerdown", function (event) {
    drag = { x: event.clientX, y: event.clientY, lon: lon0, lat: lat0, moved: false };
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointermove", function (event) {
    if (!drag) return;
    var dx = event.clientX - drag.x;
    var dy = event.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 4) drag.moved = true;
    lon0 = drag.lon - dx * 0.35;
    lat0 = Math.max(-70, Math.min(70, drag.lat + dy * 0.25));
    draw();
  });
  canvas.addEventListener("pointerup", function (event) {
    var moved = drag && drag.moved;
    drag = null;
    if (moved) {
      draw(140);
      return;
    }
    var hit = unproject(event.clientX, event.clientY);
    if (!hit) return;
    marker = hit;
    draw(140);
    lookup(hit.lat, hit.lon);
  });

  document.getElementById("place-query").addEventListener("input", async function (event) {
    var box = document.getElementById("place-hits");
    var text = event.target.value.trim();
    if (text.length < 1) {
      box.innerHTML = "";
      return;
    }
    var body = await (await fetch("/api/places?q=" + encodeURIComponent(text))).json();
    box.innerHTML = (body.matches || []).map(function (match, index) {
      return "<button type=\"button\" data-index=\"" + index + "\">" + match.label + "</button>";
    }).join("");
    box.querySelectorAll("button").forEach(function (button) {
      button.addEventListener("click", function () {
        var match = body.matches[Number(button.dataset.index)];
        setPlace(match);
        if (match.kind === "country") scaleId = "country";
        if (match.preset) preset = match.preset;
        paintScales();
        box.innerHTML = "";
        event.target.value = match.label;
      });
    });
  });

  document.getElementById("lat").addEventListener("change", function () { lookup(document.getElementById("lat").value, document.getElementById("lon").value); });
  document.getElementById("lon").addEventListener("change", function () { lookup(document.getElementById("lat").value, document.getElementById("lon").value); });
  document.getElementById("globe-form").addEventListener("submit", function (event) { event.preventDefault(); });
  document.getElementById("ask-send").addEventListener("click", askIntent);
  document.getElementById("ask-text").addEventListener("keydown", function (event) {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) askIntent();
  });
  function openKeyDialog(sourceId) {
    var dialog = document.getElementById("key-dialog");
    var select = document.getElementById("key-source");
    var hint = document.getElementById("key-hint");
    var status = document.getElementById("key-status");
    var signup = document.getElementById("key-signup");
    if (sourceId && select.querySelector('option[value="' + sourceId + '"]')) {
      select.value = sourceId;
      forcingId = sourceId;
      paintForcing();
    } else if (!sourceId || !currentSource().needs_key) {
      if (select.options.length) {
        select.value = select.options[0].value;
        forcingId = select.value;
        paintForcing();
      }
    }
    var source = currentSource();
    hint.textContent = pendingRun
      ? source.label + " will download as soon as the key is saved. " + (source.hint || "")
      : (source.hint || "Paste the archive API key.");
    if (signup) {
      signup.href = source.signup || "https://open-meteo.com/";
      signup.textContent = "Get a " + source.label + " key";
      signup.hidden = !source.signup && !source.needs_key;
    }
    status.textContent = "";
    document.getElementById("key-value").value = "";
    dialog.showModal();
    document.getElementById("key-value").focus();
  }

  async function saveKey() {
    var status = document.getElementById("key-status");
    var source = document.getElementById("key-source").value;
    var key = document.getElementById("key-value").value.trim();
    status.textContent = "";
    if (!key) {
      status.textContent = "Paste the API key first.";
      return;
    }
    try {
      var response = await fetch("/api/keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source: source, key: key })
      });
      var body = await response.json();
      if (!response.ok) throw new Error(body.error || "Could not save the key.");
      document.getElementById("key-dialog").close();
      await bootForcing();
      forcingId = source;
      paintForcing();
      paintEngine();
      fillSummary();
      document.getElementById("run-status").textContent = "API key saved for " + currentSource().label + ".";
      if (pendingRun) {
        pendingRun = false;
        run(true);
      }
    } catch (error) {
      status.textContent = error.message || String(error);
    }
  }

  document.getElementById("open-key").addEventListener("click", function () { openKeyDialog(forcingId); });
  document.getElementById("key-save").addEventListener("click", function () { saveKey(); });
  document.getElementById("key-value").addEventListener("keydown", function (event) {
    if (event.key === "Enter") {
      event.preventDefault();
      saveKey();
    }
  });
  document.getElementById("key-source").addEventListener("change", function () {
    forcingId = this.value;
    paintForcing();
    var source = currentSource();
    var hint = document.getElementById("key-hint");
    var signup = document.getElementById("key-signup");
    hint.textContent = source.hint || "Paste the archive API key.";
    if (signup) {
      signup.href = source.signup || "https://open-meteo.com/";
      signup.textContent = "Get a " + source.label + " key";
    }
  });
  document.getElementById("key-cancel").addEventListener("click", function () {
    pendingRun = false;
    document.getElementById("key-dialog").close();
  });
  document.getElementById("key-dialog").addEventListener("cancel", function () { pendingRun = false; });
  document.getElementById("run-archive").addEventListener("click", function () { run(engine === "clmu"); });
  document.getElementById("run-clear").addEventListener("click", function () { run(false); });
  document.querySelectorAll("#engine-pick button").forEach(function (button) {
    button.addEventListener("click", function () {
      engine = button.dataset.engine;
      paintEngine();
      fillSummary();
      showStep(3);
    });
  });
  paintEngine();

  bootScales();
  var rail = document.getElementById("rail");
  if (rail) {
    STEPS.forEach(function (label, index) {
      var button = document.createElement("button");
      button.type = "button";
      button.innerHTML = "<b>" + (index + 1) + "</b><span>" + label + "</span>";
      button.addEventListener("click", function () { showStep(index); });
      rail.appendChild(button);
    });
    document.getElementById("step-back").addEventListener("click", function () { showStep(step - 1); });
    document.getElementById("step-next").addEventListener("click", function () { showStep(step + 1); });
    showStep(0);
  }
  function paintSpinup() {
    document.querySelectorAll("#spinup-chips button").forEach(function (button) {
      button.classList.toggle("active", Number(button.dataset.days) === Number(spinupDays));
    });
    var years = document.getElementById("spinup-years");
    if (years && document.activeElement !== years) {
      years.value = (spinupDays >= 365 && spinupDays % 365 === 0) ? String(spinupDays / 365) : "";
    }
  }
  document.querySelectorAll("#spinup-chips button").forEach(function (button) {
    button.addEventListener("click", function () {
      spinupDays = Number(button.dataset.days);
      paintSpinup();
      fillSummary();
    });
  });
  var spinupYears = document.getElementById("spinup-years");
  if (spinupYears) {
    spinupYears.addEventListener("change", function () {
      var years = Number(this.value);
      if (!years || years < 1) return;
      spinupDays = Math.min(30, Math.max(1, Math.round(years))) * 365;
      paintSpinup();
      fillSummary();
    });
  }
  paintSpinup();
  document.querySelectorAll("#date-chips button").forEach(function (button) {
    button.addEventListener("click", function () {
      var when = new Date(document.getElementById("start-date").value + "T00:00:00Z");
      when.setUTCDate(when.getUTCDate() + Number(button.dataset.days) - 1);
      var month = String(when.getUTCMonth() + 1);
      var day = String(when.getUTCDate());
      document.getElementById("end-date").value = when.getUTCFullYear() + "-" + (month.length < 2 ? "0" : "") + month + "-" + (day.length < 2 ? "0" : "") + day;
      document.querySelectorAll("#date-chips button").forEach(function (item) {
        item.classList.toggle("active", item === button);
      });
    });
  });
  var advanced = document.getElementById("advanced");
  document.getElementById("open-advanced").addEventListener("click", function () { advanced.showModal(); });
  document.getElementById("close-advanced").addEventListener("click", function () { advanced.close(); });
  draw(80);
  loadEarth();
  setTimeout(function () {
    fetch("/assets/land.json").then(function (response) { return response.json(); }).then(function (data) {
      buildMask(data);
      if (!earth) draw(96);
    });
  }, 50);
  var flyFrame = 0;
  function tickFly() {
    if (!fly) {
      flyFrame = 0;
      return;
    }
    stepFly();
    draw(140);
    flyFrame = requestAnimationFrame(tickFly);
  }
  setInterval(function () {
    if (hovering || drag || fly || runFx.on) return;
    lon0 += 1.2;
    draw(80);
  }, 180);
  canvas.addEventListener("pointerdown", function () {
    if (flyFrame) cancelAnimationFrame(flyFrame);
  });
  var _flyTo = flyTo;
  flyTo = function (lat, lon) {
    _flyTo(lat, lon);
    if (!flyFrame) flyFrame = requestAnimationFrame(tickFly);
  };
})();
