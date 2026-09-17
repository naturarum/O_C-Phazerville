// o_C custom firmware configurator — no framework, no build step.
//
// Two budgets, both real and both shown live:
//   settings memory (EEPROM) — consumed by apps, a hard limit, exact
//   program space  (flash)   — consumed mostly by applet groups
// Nothing can be submitted that does not fit. That was the whole problem
// with the previous version of this page.

const REPO = "naturarum/O_C-Phazerville";

const state = { target: "T32", apps: new Set(), groups: new Set(), feats: new Set() };
let M = null;

const KB = b => (b / 1024).toFixed(1) + "KB";

async function init() {
  M = await (await fetch("build_manifest.json")).json();
  if (M.schema !== 2) console.warn("unexpected manifest schema", M.schema);
  document.getElementById("repo-link").href = `https://github.com/${REPO}`;
  renderTargets();
  renderApps();
  renderGroups();
  renderFeatures();
  restoreFromHash();
  update();
}

function renderTargets() {
  const el = document.getElementById("targets");
  el.innerHTML = M.targets.map(t => `
    <label class="row">
      <input type="radio" name="target" value="${t.id}" ${t.id === state.target ? "checked" : ""}>
      <span>${t.label}</span>
    </label>`).join("");
  el.addEventListener("change", e => { state.target = e.target.value; update(); });
}

function renderApps() {
  const el = document.getElementById("apps");
  const avail = M.apps.filter(a => a.available !== false && !a.hidden);
  el.innerHTML = avail
    .sort((a, b) => a.name.localeCompare(b.name))
    .map(a => `
    <label class="card" data-app="${a.id}">
      <input type="checkbox" data-kind="app" value="${a.id}">
      <div>
        <strong>${a.name}</strong>
        <div class="cost"><span class="eeprom">${a.eeprom}B settings</span> · ${KB(a.flash)} program</div>
      </div>
    </label>`).join("");
}

function renderGroups() {
  const el = document.getElementById("groups");
  el.innerHTML = M.applet_groups
    .sort((a, b) => a.flash - b.flash)
    .map(g => `
    <label class="card" data-group="${g.id}">
      <input type="checkbox" data-kind="group" value="${g.id}">
      <div>
        <strong>${g.name}</strong> <small>(${g.count} applets)</small>
        <div class="cost">${KB(g.flash)} program · no settings memory</div>
        <details><summary>what's inside</summary><small>${g.applets.join(", ")}</small></details>
      </div>
    </label>`).join("");
}

function renderFeatures() {
  const el = document.getElementById("features");
  el.innerHTML = M.features.map(f => `
    <label class="card">
      <input type="checkbox" data-kind="feat" value="${f.id}">
      <div><strong>${f.name}</strong><br><small>${f.desc}</small></div>
    </label>`).join("");
}

document.addEventListener("change", e => {
  const kind = e.target.dataset && e.target.dataset.kind;
  if (!kind) return;
  const v = e.target.value;
  const set = { app: state.apps, group: state.groups, feat: state.feats }[kind];
  e.target.checked ? set.add(v) : set.delete(v);
  update();
});

function budget() {
  const noHemi = state.feats.has("NO_HEMISPHERE");
  const pool = noHemi ? M.limits.eeprom_pool_no_hemisphere : M.limits.eeprom_pool;
  const eepromAvail = pool - M.limits.baseline_eeprom;

  const pickedApps = M.apps.filter(a => state.apps.has(a.id));
  const pickedGroups = M.applet_groups.filter(g => state.groups.has(g.id));

  const eepromUsed = pickedApps.reduce((s, a) => s + (a.eeprom || 0), 0);
  // NO_HEMISPHERE removes the applet system, so groups stop costing anything.
  const groupFlash = noHemi ? 0 : pickedGroups.reduce((s, g) => s + (g.flash || 0), 0);
  const flashEst = M.limits.baseline_flash
    + pickedApps.reduce((s, a) => s + (a.flash || 0), 0) + groupFlash;

  // Adding costs up always over-estimates (shared code is counted once by the
  // linker, not once per app). So the real size sits somewhere between
  // flashLow and flashEst. Only the actual build knows exactly where.
  const slack = (M.limits.flash_overestimate_pct || 0) / 100;
  const flashLow = Math.round(flashEst * (1 - slack));

  return {
    eepromUsed, eepromAvail,                       // exact
    flashEst, flashLow, flashTotal: M.limits.flash, // estimated
    noHemi, pickedApps,
  };
}

function renderMeters(b) {
  const ePct = Math.min(100, (b.eepromUsed / b.eepromAvail) * 100);
  const fPct = Math.min(100, (b.flashEst / b.flashTotal) * 100);
  const eOver = b.eepromUsed > b.eepromAvail;

  // Three states for flash, because the figure is an estimate:
  //   fits      — even the high estimate is under the limit, so it will build
  //   uncertain — high estimate is over but the low end isn't; only a real
  //               build can settle it, and we let people try
  //   over      — over even at the low end; it cannot fit
  const flashState = b.flashEst <= b.flashTotal ? "fits"
    : b.flashLow <= b.flashTotal ? "uncertain" : "over";

  document.getElementById("meters").innerHTML = `
    <div class="meter ${eOver ? "over" : ePct > 85 ? "warn" : ""}">
      <div class="meter-label">
        <span>Settings memory <small>(apps · exact)</small></span>
        <span>${b.eepromUsed} / ${b.eepromAvail} bytes</span>
      </div>
      <div class="bar"><span style="width:${ePct}%"></span></div>
      ${eOver ? `<div class="meter-msg">Over by ${b.eepromUsed - b.eepromAvail} bytes — remove an app.</div>` : ""}
    </div>
    <div class="meter ${flashState === "over" ? "over" : flashState === "uncertain" || fPct > 90 ? "warn" : ""}">
      <div class="meter-label">
        <span>Program space <small>(applets · estimate)</small></span>
        <span>about ${KB(b.flashEst)} / ${KB(b.flashTotal)}</span>
      </div>
      <div class="bar"><span style="width:${fPct}%"></span></div>
      ${flashState === "over"
        ? `<div class="meter-msg">Too big by at least ${KB(b.flashLow - b.flashTotal)} — remove an applet group.</div>`
        : flashState === "uncertain"
        ? `<div class="meter-note">Close to the limit. This estimate rounds up, so it may well fit — the build will give you the exact figure.</div>`
        : ""}
    </div>
    <p class="estimate-note">Settings memory is exact. Program space is an estimate that
       deliberately rounds up (apps share code, which the compiler counts once), so the
       real firmware is typically a little smaller than shown.</p>`;

  // grey out apps that cannot fit in what's left
  const room = b.eepromAvail - b.eepromUsed;
  M.apps.forEach(a => {
    const card = document.querySelector(`[data-app="${a.id}"]`);
    if (!card) return;
    const tooBig = !state.apps.has(a.id) && (a.eeprom || 0) > room;
    card.classList.toggle("wont-fit", tooBig);
    card.title = tooBig ? `Needs ${a.eeprom}B, only ${room}B left` : "";
  });

  document.querySelectorAll("#groups .card").forEach(c => {
    c.classList.toggle("disabled", b.noHemi);
    c.title = b.noHemi ? "Hemisphere is disabled, so applets are not included" : "";
  });

  // Block only on things we know for certain: the exact EEPROM limit, and
  // flash that cannot fit even at the low end of the estimate. "Uncertain"
  // is allowed through — the build is the arbiter, and it fails cheaply now.
  return { ok: !eOver && flashState !== "over", uncertain: flashState === "uncertain" };
}

function configLine() {
  const p = [`oc-build/2 target=${state.target}`];
  if (state.apps.size) p.push("apps=" + [...state.apps].map(a => "+" + a).join(","));
  if (state.groups.size) p.push("groups=" + [...state.groups].map(g => "+" + g).join(","));
  if (state.feats.size) p.push("feats=" + [...state.feats].map(f => "+" + f).join(","));
  return p.join(" ");
}

function update() {
  const b = budget();
  const { ok, uncertain } = renderMeters(b);
  const line = configLine();
  document.getElementById("config-line").textContent = line;

  const btn = document.getElementById("open-issue");
  const nothing = state.apps.size === 0 && state.groups.size === 0 && state.feats.size === 0;
  if (ok) {
    btn.href = `https://github.com/${REPO}/issues/new?template=custom-build.yml&config=${encodeURIComponent(line)}`;
    btn.classList.remove("disabled");
    btn.textContent = uncertain ? "Request build (tight fit)"
      : nothing ? "Request build (stock firmware)"
      : "Request build on GitHub";
  } else {
    btn.removeAttribute("href");
    btn.classList.add("disabled");
    btn.textContent = "Doesn't fit yet";
  }
  history.replaceState(null, "", "#c=" + btoa(line));
}

function restoreFromHash() {
  if (!location.hash.startsWith("#c=")) return;
  try {
    const line = atob(location.hash.slice(3));
    if (!line.startsWith("oc-build/2")) return;   // old v1 links are not valid here
    const grab = (k, set) => {
      const m = line.match(new RegExp(k + "=(\\S+)"));
      if (m) m[1].split(",").forEach(t => { if (t.startsWith("+")) set.add(t.slice(1)); });
    };
    const t = line.match(/target=(\S+)/);
    if (t) state.target = t[1];
    grab("apps", state.apps); grab("groups", state.groups); grab("feats", state.feats);
    document.querySelectorAll("input[data-kind=app]").forEach(i => i.checked = state.apps.has(i.value));
    document.querySelectorAll("input[data-kind=group]").forEach(i => i.checked = state.groups.has(i.value));
    document.querySelectorAll("input[data-kind=feat]").forEach(i => i.checked = state.feats.has(i.value));
    document.querySelectorAll("input[name=target]").forEach(i => i.checked = i.value === state.target);
  } catch (e) { /* bad hash, ignore */ }
}

document.getElementById("copy-config").addEventListener("click", () =>
  navigator.clipboard.writeText(configLine()));
document.getElementById("copy-link").addEventListener("click", () =>
  navigator.clipboard.writeText(location.href));

init();
