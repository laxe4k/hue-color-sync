const $ = (id) => document.getElementById(id);
const MODES = { off: "arrêt", normal: "Normal", pause: "Continu" };

let settings = null;
let resourcesFor = null; // pont dont les lumières sont affichées
let position = { raw: null, at: 0 };

async function api(path, method = "GET", body) {
  const res = await fetch(path, {
    method,
    headers: body && { "content-type": "application/json" },
    body: body && JSON.stringify(body),
  });
  if (res.status === 401) location.replace("/login"); // session expirée
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Erreur ${res.status}`);
  return data;
}

let toastTimer;
function toast(message) {
  $("toast").textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("toast").textContent = ""), 5000);
}

/** Enregistre puis réaffiche ; en cas d'échec, l'affichage revient à l'état réel. */
async function save(patch, message) {
  try {
    settings = await api("/api/settings", "PATCH", patch);
    if (message) toast(message);
    return true;
  } catch (e) {
    toast(e.message);
    return false;
  } finally {
    showSettings();
  }
}

function setText(id, text) {
  if ($(id).textContent !== text) $(id).textContent = text;
}

// --- État en direct ---

function textColorOn(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 ? "#000000" : "#ffffff";
}

const clock = (ms) => {
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

/** Teinte la favicon ; ne la remplace que si la couleur a changé. */
function tintIcon(color) {
  const icon = document.querySelector("link[rel=icon]");
  const href = icon.href.replace(/%23[0-9a-f]{6}/i, `%23${color.slice(1)}`);
  if (icon.href !== href) icon.href = href;
}

function showTrack({ now, color }) {
  setText("playback", now.playing ? "En lecture" : now.title ? "En pause" : "Aucune lecture");
  setText("title", now.title ?? "Hue Color Sync");
  setText("artist", now.artist ?? "");
  setText("album", now.album ?? "");

  const img = $("artwork");
  if (now.artwork && img.getAttribute("src") !== now.artwork) img.src = now.artwork;
  img.hidden = !now.artwork;

  if (color) {
    document.documentElement.style.setProperty("--glow", color);
    document.documentElement.style.setProperty("--on-glow", textColorOn(color));
    tintIcon(color);
  }

  $("timeline").hidden = !(now.duration_ms && now.position_ms != null);
  if (!$("timeline").hidden) {
    if (position.raw !== now.position_ms) position = { raw: now.position_ms, at: Date.now() };
    const elapsed = now.playing ? Date.now() - position.at : 0;
    const current = Math.min(position.raw + elapsed, now.duration_ms);
    $("progress").value = current / now.duration_ms;
    setText("time", `${clock(current)} / ${clock(now.duration_ms)}`);
  }
}

function showProblems(state) {
  const problems = [
    settings && !settings.api_url && "Ajoutez le lien de l'API musicale dans Connexions.",
    state.music_error && `API musicale : ${state.music_error}`,
    state.ha_error && `Home Assistant : ${state.ha_error}`,
    state.bridge_error && `Pont Hue : ${state.bridge_error}`,
  ].filter(Boolean);
  // Ne réécrit que si nécessaire, sinon les lecteurs d'écran répètent l'annonce.
  if ($("problems").dataset.shown === problems.join("\n")) return;
  $("problems").dataset.shown = problems.join("\n");
  $("problems").replaceChildren(
    ...problems.map((p) => Object.assign(document.createElement("li"), { textContent: p })),
  );
}

async function showBridge({ bridge, paired }) {
  $("pairing").hidden = Boolean(bridge) || (paired && !$("problems").childElementCount);
  $("lighting").hidden = !bridge;
  setText("bridge", bridge ? `Pont Hue ${bridge.model} connecté à l'adresse ${bridge.ip}.` : "");
  const key = bridge && `${bridge.ip} ${bridge.model}`;
  if (key === resourcesFor) return;
  resourcesFor = key;
  if (!bridge) return;
  try {
    showResources(await api("/api/hue"));
  } catch (e) {
    resourcesFor = null; // nouvel essai au prochain passage
    toast(e.message);
  }
}

// Tourne aussi onglet masqué : la favicon y reste visible.
async function refresh() {
  try {
    if (!settings) {
      settings = await api("/api/settings");
      showSettings();
      fillConnections();
    }
    const state = await api("/api/state");
    $("logout").hidden = !state.login_required;
    showTrack(state);
    showProblems(state);
    setText("ha-mode", settings.control === "home_assistant"
      ? `Mode actuel : ${MODES[state.mode]}` : "Suit vos interrupteurs");
    await showBridge(state);
  } catch {
    setText("playback", "Serveur injoignable, nouvel essai…");
  }
  setTimeout(refresh, 1000);
}

// --- Réglages ---

const sameName = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase();

function showSettings() {
  if (!settings) return;
  for (const input of document.getElementsByName("control")) input.checked = input.value === settings.control;
  $("brightness").value = settings.brightness;
  $("default-color").value = settings.default_color;
  $("brightness-value").value = `${Math.round(settings.brightness)} %`;
  for (const input of document.getElementsByName("light")) {
    input.checked = settings.lights.some((n) => sameName(n, input.value));
  }
  // Une scène peut être enregistrée par identifiant ou, via l'environnement, par nom.
  const options = [...$("scene").options];
  const scene = options.find((o) => o.value === settings.scene)
    ?? options.find((o) => sameName(o.dataset.name ?? "", settings.scene));
  $("scene").value = scene ? scene.value : "";
}

function fillConnections() {
  $("api-url").value = settings.api_url;
  $("ha-url").value = settings.ha_url;
  $("ha-token").value = "";
  $("ha-token").placeholder = settings.ha_token_set ? "Enregistré, laissez vide pour le garder" : "";
}

function checkbox(name, value, label) {
  const wrapper = document.createElement("label");
  const input = Object.assign(document.createElement("input"), { type: "checkbox", name, value });
  const span = document.createElement("span");
  span.textContent = label;
  wrapper.append(input, span);
  return wrapper;
}

function showResources({ lights, scenes }) {
  $("lights").replaceChildren(
    ...lights.map((l) => checkbox("light", l.name, l.color ? l.name : `${l.name} (blanc)`)),
  );
  const none = new Option("Aucune (couleur par défaut)", "");
  const options = scenes.map((s) => {
    const option = new Option(s.room ? `${s.name}, ${s.room}` : s.name, s.id);
    option.dataset.name = s.name;
    return option;
  });
  $("scene").replaceChildren(none, ...options);
  showSettings();
}

$("modes").addEventListener("change", (e) => save({ control: e.target.value }));
$("default-color").addEventListener("change", (e) => save({ default_color: e.target.value }));
$("scene").addEventListener("change", (e) => save({ scene: e.target.value }));
$("brightness").addEventListener("input", (e) => ($("brightness-value").value = `${e.target.value} %`));
$("brightness").addEventListener("change", (e) => save({ brightness: Number(e.target.value) }));
$("lights").addEventListener("change", () => {
  const inputs = [...document.getElementsByName("light")];
  // Garde les lumières enregistrées que le pont ne signale pas en ce moment.
  const missing = settings.lights.filter((n) => !inputs.some((i) => sameName(i.value, n)));
  save({ lights: [...missing, ...inputs.filter((i) => i.checked).map((i) => i.value)] });
});

$("connections").addEventListener("submit", async (e) => {
  e.preventDefault();
  const patch = { api_url: $("api-url").value.trim(), ha_url: $("ha-url").value.trim() };
  const token = $("ha-token").value.trim();
  if (token) patch.ha_token = token;
  else if (!patch.ha_url) patch.ha_token = "";
  if (await save(patch, "Connexions enregistrées")) fillConnections();
});

$("logout").addEventListener("click", async () => {
  try {
    await api("/api/logout", "POST", {});
    location.replace("/login");
  } catch (e) {
    toast(e.message);
  }
});

$("pair-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const button = $("pair-button");
  const status = $("pair-status");
  button.disabled = true;
  status.textContent = "Recherche du pont…";
  let ip = $("bridge-ip").value.trim() || null;
  const deadline = Date.now() + 30_000;
  try {
    while (Date.now() < deadline) {
      const result = await api("/api/hue/pair", "POST", { ip });
      if (result.status === "paired") {
        status.textContent = "Pont appairé.";
        return;
      }
      ip = result.ip;
      setText("pair-status", `Pont trouvé (${ip}). Appuyez sur son bouton maintenant.`);
      await new Promise((r) => setTimeout(r, 1000));
    }
    status.textContent = "Le bouton n'a pas été pressé à temps. Relancez l'appairage.";
  } catch (err) {
    status.textContent = err.message;
  } finally {
    button.disabled = false;
  }
});

refresh();
