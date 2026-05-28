// Lampia GUI — vanilla JS. Bootstraps token from URL fragment, persists in sessionStorage.

const TOKEN_KEY = "lampia.token";

function bootstrapToken() {
  const hash = window.location.hash;
  const match = hash.match(/token=([0-9a-fA-F]+)/);
  if (match) {
    sessionStorage.setItem(TOKEN_KEY, match[1]);
    history.replaceState(null, "", window.location.pathname + window.location.search);
  }
  return sessionStorage.getItem(TOKEN_KEY);
}

let TOKEN = bootstrapToken();
if (!TOKEN) {
  const t = prompt("Lampia token (run `lampia status --token` to retrieve):");
  if (t) {
    sessionStorage.setItem(TOKEN_KEY, t.trim());
    TOKEN = t.trim();
  }
}

async function api(method, path, body) {
  const opts = {
    method,
    headers: {
      "Authorization": "Bearer " + TOKEN,
    },
  };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const resp = await fetch(path, opts);
  const text = await resp.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status}: ${typeof data === "string" ? data : JSON.stringify(data)}`);
  }
  return data;
}

// ---- Tab switching ----
document.querySelectorAll(".tabs button").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("tab-" + btn.dataset.tab).classList.add("active");
  });
});

// ---- Status strip ----
function updateStatus(status) {
  if (!status) return;
  const pillBle = document.getElementById("pill-ble");
  const pillDev = document.getElementById("pill-device");
  const pillState = document.getElementById("pill-state");
  const pillEffect = document.getElementById("pill-effect");
  pillBle.textContent = "ble: " + (status.ble_status || "?");
  pillBle.className = "pill " + (status.ble_status === "connected" ? "good" : "warn");
  pillDev.textContent = "device: " + (status.device ? `${status.device.name || status.device.address} (${status.device.driver})` : "(none)");
  pillState.textContent = "state: " + (status.current_state || "(none)");
  const e = status.current_effect;
  pillEffect.textContent = "effect: " + (e ? effectSummary(e) : "(none)");
  document.getElementById("advanced-toggle").checked = !!status.advanced_mode;
  document.getElementById("advanced-banner").classList.toggle("hidden", !!status.advanced_mode);
  document.getElementById("playground-body").classList.toggle("hidden", !status.advanced_mode);
}

function effectSummary(e) {
  if (!e) return "(none)";
  if (e.type === "off") return "off";
  if (e.type === "color") return `color(${e.rgb.join(",")})`;
  if (e.type === "pattern") return `pattern(${e.name})`;
  return e.type;
}

function rgbToHex([r, g, b]) {
  return "#" + [r, g, b].map((v) => v.toString(16).padStart(2, "0")).join("");
}

function hexToRgb(hex) {
  const m = hex.replace("#", "").match(/^([0-9a-f]{6})$/i);
  if (!m) return [255, 255, 255];
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 0xff, (n >> 8) & 0xff, n & 0xff];
}

// ---- Discovery ----
document.getElementById("scan-btn").addEventListener("click", async () => {
  const prefix = document.getElementById("scan-prefix").value.trim() || null;
  const btn = document.getElementById("scan-btn");
  btn.disabled = true; btn.textContent = "Scanning…";
  try {
    const result = await api("POST", "/scan", { timeout: 6.0, prefix });
    renderDeviceTable(result.devices);
  } catch (e) {
    alert(e.message);
  } finally {
    btn.disabled = false; btn.textContent = "Scan (6s)";
  }
});

function renderDeviceTable(devices) {
  const tbody = document.querySelector("#device-table tbody");
  tbody.innerHTML = "";
  for (const d of devices) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${(d.name || "(unnamed)")}</td>
      <td><code>${d.address}</code></td>
      <td>${d.rssi}</td>
      <td><button class="probe-btn">Probe</button></td>
    `;
    tr.querySelector(".probe-btn").addEventListener("click", () => probeDevice(d));
    tbody.appendChild(tr);
  }
}

async function probeDevice(device) {
  const card = document.getElementById("probe-result");
  const body = document.getElementById("probe-body");
  document.getElementById("probe-title").textContent = `Probe: ${device.name || device.address}`;
  body.innerHTML = "<em>Probing…</em>";
  card.classList.remove("hidden");
  try {
    const r = await api("POST", "/probe", { address: device.address });
    let html = "<div class='row'><strong>Chosen:</strong> " + (r.chosen ? r.chosen : "(none — manual override below)") + "</div>";
    html += "<table><thead><tr><th>Driver</th><th>Confidence</th><th>Resolves</th><th></th></tr></thead><tbody>";
    for (const c of r.candidates) {
      html += `<tr><td>${c.driver}</td><td>${c.confidence}</td><td>${c.resolves ? "✓" : "—"}</td>
        <td>
          <button class="try-btn" data-driver="${c.driver}" data-addr="${device.address}" ${c.resolves ? "" : "disabled"}>Try dim blue</button>
          <button class="use-btn primary" data-driver="${c.driver}" data-addr="${device.address}" data-name="${device.name || ""}" ${c.resolves ? "" : "disabled"}>Use this lamp</button>
        </td></tr>`;
    }
    html += "</tbody></table>";
    body.innerHTML = html;
    body.querySelectorAll(".try-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true; btn.textContent = "Trying…";
        try {
          await api("POST", "/try", { address: btn.dataset.addr, driver: btn.dataset.driver, command: "color", args: { r: 0, g: 0, b: 50 } });
          alert("Wrote dim-blue. Did the lamp react? If yes, click 'Use this lamp'.");
        } catch (e) { alert(e.message); }
        finally { btn.disabled = false; btn.textContent = "Try dim blue"; }
      });
    });
    body.querySelectorAll(".use-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api("POST", "/select_device", { address: btn.dataset.addr, name: btn.dataset.name || null, driver: btn.dataset.driver });
        alert("Saved!");
      });
    });
  } catch (e) {
    body.innerHTML = `<div class="warn">${e.message}</div>`;
  }
}

// ---- Tester ----
async function renderTester() {
  const cfg = await api("GET", "/config");
  let events = {};
  try {
    const r = await api("GET", "/hook-events");
    events = r.events || {};
  } catch (e) { /* ignore */ }
  const keys = new Set([...Object.keys(cfg.event_to_state), ...Object.keys(events)]);
  const grid = document.getElementById("tester-grid");
  grid.innerHTML = "";
  for (const key of [...keys].sort()) {
    const stateName = cfg.event_to_state[key] || "(unmapped)";
    const spec = cfg.states[stateName];
    const colorSwatch = spec && spec.effect.type === "color"
      ? `<span class="preview-swatch" style="background:${rgbToHex(spec.effect.rgb)}"></span>`
      : "";
    const btn = document.createElement("button");
    btn.className = "tester-btn";
    btn.innerHTML = `<span class="event-key">${key} ${colorSwatch}</span><span class="state-name">→ ${stateName}</span>`;
    btn.addEventListener("click", async (ev) => {
      const mode = ev.shiftKey ? "direct" : "normal";
      try {
        if (mode === "normal") {
          await api("POST", "/test", { event: key, mode: "normal" });
        } else {
          await api("POST", "/test", { state: stateName, mode: "direct" });
        }
      } catch (e) {
        alert(e.message);
      }
    });
    grid.appendChild(btn);
  }
}

function appendEventLog(entry) {
  const ul = document.getElementById("event-log");
  const li = document.createElement("li");
  const ts = new Date((entry.at || Date.now() / 1000) * 1000).toLocaleTimeString();
  li.textContent = `${ts}  ${entry.event} → ${entry.decided_state || "(no mapping)"}${entry.effect_skipped ? "  [skipped — no device]" : ""}`;
  ul.prepend(li);
  while (ul.children.length > 50) ul.removeChild(ul.lastChild);
}

// ---- Mapping ----
async function renderMapping() {
  const cfg = await api("GET", "/config");
  const stateNames = Object.keys(cfg.states).sort();

  const evTbody = document.querySelector("#event-state-table tbody");
  evTbody.innerHTML = "";
  for (const ev of Object.keys(cfg.event_to_state).sort()) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td><code>${ev}</code></td><td><select data-event="${ev}">${stateNames.map((s) => `<option value="${s}" ${cfg.event_to_state[ev] === s ? "selected" : ""}>${s}</option>`).join("")}</select></td>`;
    evTbody.appendChild(tr);
  }

  const stTbody = document.querySelector("#state-effect-table tbody");
  stTbody.innerHTML = "";
  for (const st of stateNames) {
    const spec = cfg.states[st];
    const e = spec.effect;
    const swatch = e.type === "color" ? `<span class="preview-swatch" style="background:${rgbToHex(e.rgb)}"></span>` : "";
    let effectControls = "";
    if (e.type === "color") {
      effectControls = `<input type="color" data-state="${st}" data-field="color" value="${rgbToHex(e.rgb)}" />`;
    } else if (e.type === "pattern") {
      effectControls = `<input type="text" data-state="${st}" data-field="pattern" value="${e.name}" />`;
    } else {
      effectControls = `off`;
    }
    const tr = document.createElement("tr");
    tr.innerHTML = `<td><code>${st}</code></td>
      <td>${spec.kind}${spec.kind === "transient" ? ` (${spec.duration_ms}ms)` : ""}</td>
      <td>${effectControls}</td>
      <td>${swatch}</td>`;
    stTbody.appendChild(tr);
  }
}

document.getElementById("save-config").addEventListener("click", async () => {
  const cfg = await api("GET", "/config");
  document.querySelectorAll("#event-state-table select").forEach((sel) => {
    cfg.event_to_state[sel.dataset.event] = sel.value;
  });
  document.querySelectorAll("#state-effect-table input").forEach((inp) => {
    const st = inp.dataset.state;
    if (inp.dataset.field === "color") {
      cfg.states[st].effect.rgb = hexToRgb(inp.value);
    } else if (inp.dataset.field === "pattern") {
      cfg.states[st].effect.name = inp.value;
    }
  });
  cfg.advanced_mode = document.getElementById("advanced-toggle").checked;
  try {
    await api("PUT", "/config", cfg);
    document.getElementById("save-status").textContent = "saved at " + new Date().toLocaleTimeString();
    renderTester();
    renderMapping();
  } catch (e) {
    document.getElementById("save-status").textContent = "error: " + e.message;
  }
});

document.getElementById("advanced-toggle").addEventListener("change", async (ev) => {
  const cfg = await api("GET", "/config");
  cfg.advanced_mode = ev.target.checked;
  await api("PUT", "/config", cfg);
});

// ---- Playground ----
document.getElementById("raw-send").addEventListener("click", async () => {
  const hexd = document.getElementById("raw-hex").value.trim();
  const char = document.getElementById("raw-char").value.trim() || null;
  if (!hexd) return;
  try {
    await api("POST", "/raw", { data_hex: hexd, char_uuid: char });
    const ul = document.getElementById("raw-log");
    const li = document.createElement("li");
    li.textContent = new Date().toLocaleTimeString() + "  " + hexd;
    ul.prepend(li);
  } catch (e) { alert(e.message); }
});

document.querySelectorAll(".quick-cmd").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const cmd = btn.dataset.cmd;
    try {
      const cfg = await api("GET", "/config");
      const driver = cfg.device && cfg.device.driver;
      if (!driver) { alert("No device selected"); return; }
      if (cmd === "on" || cmd === "off") {
        await api("POST", "/try", { address: cfg.device.address, driver, command: cmd, args: {} });
      } else if (cmd === "color") {
        await api("POST", "/try", { address: cfg.device.address, driver, command: "color", args: { r: +btn.dataset.r, g: +btn.dataset.g, b: +btn.dataset.b } });
      }
    } catch (e) { alert(e.message); }
  });
});

// ---- WebSocket live status ----
function openWs() {
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${window.location.host}/ws?token=${TOKEN}`);
  ws.onmessage = (msg) => {
    try {
      const data = JSON.parse(msg.data);
      if (data.status) updateStatus(data.status);
      if (data.type === "event" && data.entry) appendEventLog(data.entry);
    } catch (e) { /* ignore */ }
  };
  ws.onclose = () => setTimeout(openWs, 2000);
}

// ---- Init ----
(async function init() {
  try {
    const status = await api("GET", "/status");
    updateStatus(status);
  } catch (e) {
    document.querySelector("main").innerHTML = `<div class="warn">Cannot reach daemon: ${e.message}</div>`;
    return;
  }
  await renderTester();
  await renderMapping();
  openWs();
})();
