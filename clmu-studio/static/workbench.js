let overview = null;
let detail = null;
let surface = null;
let brush = null;
let drag = null;
let overlay = null;

function workbenchWindow() {
  if (!brush) return null;
  return {start: brush.start, end: brush.end};
}

async function refreshWorkbench() {
  await loadSurface();
  const dataset = document.querySelector("#dataset").value;
  if (!dataset) {
    overview = null;
    detail = null;
    document.querySelector("#schema").textContent = "Synthetic clear-sky weather has no archived forcing series.";
    document.querySelector("#brush-label").textContent = "Choose an uploaded CSV or the Kings College NetCDF to bind a time window.";
    clearCanvas(document.querySelector("#force-overview"));
    for (const id of ["detail-tair", "detail-sw", "detail-precip", "detail-wind"]) clearCanvas(document.querySelector("#" + id));
    writeBinding();
    return;
  }
  const response = await fetch("/api/forcing/series?id=" + encodeURIComponent(dataset) + "&points=720");
  overview = await response.json();
  if (!response.ok) {
    document.querySelector("#schema").textContent = overview.error || "Could not read the forcing.";
    return;
  }
  const missing = overview.missing || [];
  const place = overview.latitude == null ? "" : ` · ${overview.latitude.toFixed(2)}°, ${overview.longitude.toFixed(2)}°`;
  document.querySelector("#schema").textContent =
    `${overview.n_times} steps${place}` + (missing.length ? ` · missing ${missing.join(", ")}` : " · temperature, shortwave, precipitation and wind are present");
  brush = overview.clock === "utc" ? overview.suggested : {start: overview.series.time[0], end: overview.series.time[Math.min(24, overview.series.time.length - 1)]};
  document.querySelector("#run-start").value = brush.start;
  drawOverview();
  await loadDetail();
}

async function loadSurface() {
  const box = document.querySelector("#surface-set");
  if (!box.dataset.ready) {
    box.innerHTML = "";
    for (const item of meta.surface_sets || []) {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = item.label;
      box.appendChild(option);
    }
    box.dataset.ready = "1";
    box.addEventListener("change", async () => {
      await loadSurface();
      applySurfaceToColumn();
    });
  }
  const response = await fetch(`/api/surface-sets?id=${encodeURIComponent(box.value || "kcl-urban")}&mode=${encodeURIComponent(mode)}`);
  surface = await response.json();
  const card = document.querySelector("#param-card");
  card.innerHTML = (surface.groups || []).map(group => `
    <section>
      <h3>${group.label}</h3>
      ${group.fields.map(field => `
        <label>${field.label}${field.overridden ? " <em>mode</em>" : ""}
          <input data-group="${group.id}" data-key="${field.key}" data-unit="${field.unit || ""}" type="number" step="0.001" value="${field.value}" ${field.overridden ? "disabled" : ""}>
        </label>`).join("")}
    </section>`).join("") + `<p class="help">${surface.mode_note || ""}</p>`;
  writeBinding();
}

function applySurfaceToColumn() {
  if (!surface || mode !== "clmu") return;
  const value = key => {
    for (const group of surface.groups) {
      const field = group.fields.find(item => item.key === key);
      if (field) return Number(field.value);
    }
    return null;
  };
  const assign = (name, number) => {
    if (number == null || Number.isNaN(number) || !form.elements[name]) return;
    form.elements[name].value = String(number);
  };
  assign("canyon_hwr", value("hwr"));
  assign("ht_roof", value("hgt"));
  assign("alb_wall", value("albwl"));
  assign("alb_improad", value("albrd"));
  assign("em_wall", value("emisw"));
  assign("em_improad", value("emisr"));
  const canyon = value("wrr");
  if (canyon != null && canyon > 0 && canyon < 1) assign("wtlunit_roof", 1 - canyon);
  if (typeof schedule === "function") schedule();
}

async function loadDetail() {
  if (!overview || overview.clock !== "utc") {
    detail = overview;
    drawDetails();
    writeBinding();
    return;
  }
  const query = new URLSearchParams({id: overview.dataset.id, start: brush.start, end: brush.end, points: "400"});
  const response = await fetch("/api/forcing/series?" + query.toString());
  detail = await response.json();
  if (!response.ok) {
    document.querySelector("#brush-label").textContent = detail.error || "Could not read that window.";
    return;
  }
  drawDetails();
  writeBinding();
}

function writeBinding() {
  const setLabel = surface ? surface.label : "surface set";
  const hwr = surface ? fieldValue(surface, "hwr") : "";
  const modeLabel = (meta.modes.find(item => item.id === mode) || {}).label || mode;
  const span = brush ? `${brush.start} → ${brush.end}` : "no time window";
  const dataLabel = overview ? overview.dataset.label : "synthetic clear-sky day";
  document.querySelector("#binding").textContent =
    `${dataLabel} · ${span}  ×  ${setLabel}${hwr === "" ? "" : ` (H/W ${hwr})`}  ×  ${modeLabel}`;
}

function fieldValue(item, key) {
  for (const group of item.groups || []) {
    const field = group.fields.find(entry => entry.key === key);
    if (field) return field.value;
  }
  return "";
}

function drawOverview() {
  const canvas = document.querySelector("#force-overview");
  const series = overview.series;
  const mark = series.time.map(time => brush && time >= brush.start && time < brush.end);
  drawSeries(canvas, series.time, [{name: "Air temperature", color: "#b8431f", values: series.tair_c}], "°C", mark);
  document.querySelector("#brush-label").textContent = `Selected ${brush.start} → ${brush.end}. Drag the air-temperature overview to move the window.`;
}

function drawDetails() {
  const series = (detail && detail.series) || {time: [], tair_c: [], sw_down: [], precip_mm_h: [], wind: []};
  drawSeries(document.querySelector("#detail-tair"), series.time, [
    {name: "Air", color: "#4d6d8a", values: series.tair_c || []},
    overlayLine(series.time)
  ].filter(Boolean), "°C");
  drawSeries(document.querySelector("#detail-sw"), series.time, [
    {name: "Shortwave", color: "#c47b2b", values: series.sw_down || []}
  ], "W/m²");
  drawSeries(document.querySelector("#detail-precip"), series.time, [
    {name: "Precipitation", color: "#1f6b45", values: series.precip_mm_h || []}
  ], "mm/h");
  drawSeries(document.querySelector("#detail-wind"), series.time, [
    {name: "Wind", color: "#6b4c7a", values: series.wind || []}
  ], "m/s");
}

function overlayLine(times) {
  if (!overlay) return null;
  const values = times.map(time => {
    const key = time.slice(0, 13);
    return Object.prototype.hasOwnProperty.call(overlay, key) ? overlay[key] : null;
  });
  if (values.every(value => value == null)) return null;
  return {name: "JULES 1.5 m", color: "#b8431f", values};
}

function showRunOverlay(panel) {
  overlay = {};
  (panel.time || []).forEach((time, index) => {
    overlay[String(time).replace("T", " ").slice(0, 13)] = panel.values[index];
  });
  drawDetails();
}

function drawSeries(canvas, times, series, unit, mark) {
  const ctx = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  ctx.clearRect(0, 0, width, height);
  const values = series.flatMap(item => (item.values || []).filter(value => value != null));
  ctx.fillStyle = "#6c6458";
  ctx.font = "12px sans-serif";
  if (!values.length) {
    ctx.fillText("No values", 16, 28);
    return;
  }
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  if (hi - lo < 1e-6) hi = lo + 1;
  const left = 46, right = 10, top = 16, bottom = 22;
  const count = Math.max(1, times.length - 1);
  const x = index => left + (width - left - right) * (index / count);
  const y = value => top + (height - top - bottom) * (1 - (value - lo) / (hi - lo));
  if (mark) {
    ctx.fillStyle = "rgba(184, 67, 31, 0.16)";
    mark.forEach((on, index) => { if (on) ctx.fillRect(x(index), top, Math.max(1, x(1) - x(0)), height - top - bottom); });
  }
  ctx.strokeStyle = "#eadfce";
  ctx.beginPath();
  ctx.moveTo(left, top);
  ctx.lineTo(left, height - bottom);
  ctx.stroke();
  ctx.fillStyle = "#6c6458";
  ctx.fillText(`${hi.toFixed(1)} ${unit}`, 4, top + 10);
  ctx.fillText(`${lo.toFixed(1)}`, 4, height - bottom);
  series.forEach((item, index) => {
    ctx.beginPath();
    let started = false;
    (item.values || []).forEach((value, index) => {
      if (value == null) { started = false; return; }
      if (!started) { ctx.moveTo(x(index), y(value)); started = true; }
      else ctx.lineTo(x(index), y(value));
    });
    ctx.strokeStyle = item.color;
    ctx.lineWidth = 1.6;
    ctx.stroke();
    ctx.fillStyle = item.color;
    ctx.fillText(item.name, left + index * 130, 12);
  });
}

function clearCanvas(canvas) {
  canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
}

function indexAt(event) {
  const canvas = document.querySelector("#force-overview");
  const rect = canvas.getBoundingClientRect();
  const x = (event.clientX - rect.left) / rect.width * canvas.width;
  const left = 46, right = 10;
  const count = overview.series.time.length;
  const fraction = (x - left) / (canvas.width - left - right);
  return Math.max(0, Math.min(count - 1, Math.round(fraction * (count - 1))));
}

document.querySelector("#force-overview").addEventListener("mousedown", event => {
  if (!overview || overview.clock !== "utc") return;
  drag = {start: indexAt(event), end: indexAt(event)};
});
window.addEventListener("mousemove", event => {
  if (!drag) return;
  drag.end = indexAt(event);
  const times = overview.series.time;
  const lo = Math.min(drag.start, drag.end);
  const hi = Math.min(times.length - 1, Math.max(drag.start, drag.end) + 1);
  brush = {start: times[lo], end: hi + 1 < times.length ? times[hi] : addHours(times[hi], 24)};
  document.querySelector("#run-start").value = brush.start;
  drawOverview();
});
window.addEventListener("mouseup", async () => {
  if (!drag) return;
  drag = null;
  await loadDetail();
});

document.querySelector("#save-set").addEventListener("click", async () => {
  const id = document.querySelector("#set-id").value.trim();
  const groups = [];
  for (const input of document.querySelectorAll("#param-card input")) {
    let group = groups.find(item => item.id === input.dataset.group);
    if (!group) {
      group = {id: input.dataset.group, label: input.dataset.group, fields: []};
      groups.push(group);
    }
    group.fields.push({
      key: input.dataset.key,
      label: input.parentElement.childNodes[0].textContent.trim(),
      value: Number(input.value),
      unit: input.dataset.unit
    });
  }
  const response = await fetch("/api/surface-sets", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({id, label: id, groups})
  });
  const payload = await response.json();
  if (!response.ok) {
    document.querySelector("#binding").textContent = payload.error || "Could not save the surface set.";
    return;
  }
  meta.surface_sets.push(payload);
  const box = document.querySelector("#surface-set");
  const option = document.createElement("option");
  option.value = payload.id;
  option.textContent = payload.label;
  box.appendChild(option);
  box.value = payload.id;
  await loadSurface();
});

function addHours(stamp, hours) {
  const date = new Date(stamp.replace(" ", "T") + "Z");
  date.setUTCHours(date.getUTCHours() + hours);
  return date.toISOString().slice(0, 19).replace("T", " ");
}
