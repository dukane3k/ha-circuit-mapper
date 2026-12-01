/*
 * Circuit Mapper frontend: the sidebar panel (circuit-mapper-panel) and the
 * dashboard card (custom:circuit-mapper-card). Both wrap the same view, which
 * talks to the integration over its websocket API.
 *
 * Plain custom elements with no build step or dependencies.
 */
const CM_VERSION = "0.2.0";
const UNLABELED = "Unlabeled location";

const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]
  );

const watts = (w) =>
  w === null || w === undefined ? "–" : `${Math.round(w).toLocaleString()} W`;

const timeOf = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? "" : d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
};

const STYLE = `
  :host { display: block; color: var(--primary-text-color); }
  * { box-sizing: border-box; }
  section { margin-bottom: 20px; }
  h2 { font-size: 1.05rem; font-weight: 500; margin: 0 0 8px; display: flex; gap: 8px; align-items: center; }
  h2 .count { background: var(--primary-color); color: var(--text-primary-color, #fff);
              border-radius: 10px; padding: 0 8px; font-size: .8rem; }
  .muted { color: var(--secondary-text-color); font-size: .9rem; }
  .box { background: var(--card-background-color, #fff); border: 1px solid var(--divider-color);
         border-radius: 12px; padding: 12px; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .grow { flex: 1 1 180px; min-width: 0; }
  input[type=text] { width: 100%; font: inherit; font-size: 1rem; padding: 10px 12px; border-radius: 8px;
         border: 1px solid var(--divider-color); background: var(--secondary-background-color, transparent);
         color: var(--primary-text-color); }
  input[type=text]:focus { outline: 2px solid var(--primary-color); border-color: transparent; }
  button { font: inherit; font-size: .95rem; border: none; border-radius: 8px; padding: 10px 14px; cursor: pointer;
           background: var(--secondary-background-color, #eee); color: var(--primary-text-color); }
  button.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  button.ok { background: var(--success-color, #43a047); color: #fff; }
  button.danger { background: transparent; color: var(--error-color, #db4437); border: 1px solid var(--error-color, #db4437); }
  button.link { background: none; padding: 4px 6px; color: var(--primary-color); }
  button:disabled { opacity: .5; cursor: default; }
  .toggle { width: 100%; font-size: 1.05rem; padding: 14px; }
  .toggle.on { background: var(--error-color, #db4437); color: #fff; }
  .status { margin-top: 10px; padding: 10px 12px; border-radius: 8px; background: var(--secondary-background-color, #f5f5f5); }
  .status.live { background: rgba(255, 152, 0, .15); }
  .id { display: inline-block; min-width: 2.4em; text-align: center; font-weight: 600; font-size: .85rem;
        padding: 2px 6px; border-radius: 6px; background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .pending { border-left: 4px solid var(--warning-color, #ff9800); margin-bottom: 10px; }
  .pending .title { font-size: 1.05rem; font-weight: 500; }
  .pending .actions { margin-top: 10px; display: flex; gap: 8px; }
  .pending .actions button { flex: 1; }
  .circuit { padding: 10px 0; border-top: 1px solid var(--divider-color); }
  .circuit:first-child { border-top: none; }
  .circuit .name { font-weight: 500; }
  .circuit.unmapped .name::after { content: " · not mapped yet"; color: var(--secondary-text-color); font-weight: 400; font-size: .85rem; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .chip { display: inline-flex; align-items: center; gap: 2px; padding: 2px 4px 2px 10px; border-radius: 14px;
          background: var(--secondary-background-color, #eee); font-size: .9rem; }
  .chip button { padding: 2px 6px; background: none; color: var(--secondary-text-color); }
  .rename { margin-top: 8px; }
  .hint { font-size: .8rem; color: var(--secondary-text-color); margin-top: 4px; }
  .error { color: var(--error-color, #db4437); margin: 8px 0; }
  .toast { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); background: #323232; color: #fff;
           padding: 10px 16px; border-radius: 8px; z-index: 10; font-size: .9rem; }
`;

class CircuitMapperView extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._snap = null;
    this._unsub = null;
    this._subscribing = false;
    this._drafts = {}; // uid -> location typed on a pending card
    this._renaming = null; // entity_id being renamed
    this._renameDraft = "";
    this._locTimer = null;
    this._built = false;
  }

  set hass(hass) {
    this._hass = hass;
    this._maybeSubscribe();
  }

  get hass() {
    return this._hass;
  }

  set entryId(id) {
    if (id === this._entryId) return;
    this._entryId = id;
    this._unsubscribe();
    this._snap = null;
    this._maybeSubscribe();
    this._render();
  }

  connectedCallback() {
    this._build();
    this._maybeSubscribe();
  }

  disconnectedCallback() {
    this._unsubscribe();
  }

  async _maybeSubscribe() {
    if (!this.isConnected || !this._hass || !this._entryId || this._unsub || this._subscribing) return;
    this._subscribing = true;
    const entryId = this._entryId;
    try {
      const unsub = await this._hass.connection.subscribeMessage(
        (snap) => {
          this._snap = snap;
          this._render();
        },
        { type: "circuit_mapper/subscribe", entry_id: entryId }
      );
      if (entryId !== this._entryId || !this.isConnected) unsub();
      else this._unsub = unsub;
      this._error = null;
    } catch (err) {
      this._error = err.message || String(err);
      this._render();
    } finally {
      this._subscribing = false;
    }
  }

  _unsubscribe() {
    if (this._unsub) {
      try {
        this._unsub();
      } catch (_e) {
        /* connection already closed */
      }
      this._unsub = null;
    }
  }

  _call(type, data = {}) {
    return this._hass
      .callWS({ type: `circuit_mapper/${type}`, entry_id: this._entryId, ...data })
      .catch((err) => {
        this._toast(err.message || String(err));
        throw err;
      });
  }

  _toast(text) {
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = text;
    this.shadowRoot.appendChild(el);
    setTimeout(() => el.remove(), 3500);
  }

  // ----- DOM -----------------------------------------------------------------

  _build() {
    if (this._built) return;
    this._built = true;
    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <div id="error" class="error" hidden></div>
      <section>
        <button id="toggle" class="toggle primary">Start mapping</button>
        <div style="margin-top:12px">
          <label class="muted" for="location">Where is the test load plugged in?</label>
          <input id="location" type="text" maxlength="100" autocomplete="off"
                 placeholder="e.g. Kitchen, left of sink" style="margin-top:4px">
          <div class="hint">Type this before switching the load on.</div>
        </div>
        <div id="status" class="status muted"></div>
      </section>
      <section id="pending-section" hidden>
        <h2>To confirm <span id="pending-count" class="count"></span></h2>
        <div id="pending"></div>
      </section>
      <section>
        <h2>Circuits</h2>
        <div id="circuits" class="box"></div>
      </section>
      <section id="unmonitored-section" hidden>
        <h2>Not on a monitored circuit</h2>
        <div id="unmonitored" class="box"></div>
      </section>
    `;
    const root = this.shadowRoot;
    root.getElementById("toggle").addEventListener("click", () => {
      if (!this._snap) return;
      this._call("set_mapping", { enabled: !this._snap.enabled });
    });
    const loc = root.getElementById("location");
    loc.addEventListener("input", () => {
      clearTimeout(this._locTimer);
      this._locTimer = setTimeout(() => this._sendLocation(), 500);
    });
    loc.addEventListener("change", () => this._sendLocation());
    root.addEventListener("click", (ev) => this._onClick(ev));
    root.addEventListener("input", (ev) => {
      const t = ev.target;
      if (t.dataset.draft) this._drafts[t.dataset.draft] = t.value;
      if (t.dataset.rename !== undefined) this._renameDraft = t.value;
    });
    root.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter") return;
      const t = ev.target;
      if (t.dataset.draft) this._confirm(t.dataset.draft);
      if (t.dataset.rename !== undefined) this._saveRename();
    });
    // Lists are not redrawn while you type in them, or while a button is being
    // pressed (redrawing would swallow the click); catch up afterwards.
    root.addEventListener("pointerdown", () => {
      this._pressing = true;
    });
    const release = () => {
      this._pressing = false;
      setTimeout(() => this._render(), 50);
    };
    root.addEventListener("pointerup", release);
    root.addEventListener("pointercancel", release);
    root.addEventListener("focusout", () => setTimeout(() => this._render(), 300));
    this._render();
  }

  _sendLocation() {
    clearTimeout(this._locTimer);
    const value = this.shadowRoot.getElementById("location").value;
    if (this._snap && value !== this._snap.location) {
      this._call("set_location", { location: value }).catch(() => {});
    }
  }

  _focusedIn(id) {
    const active = this.shadowRoot.activeElement;
    return active && this.shadowRoot.getElementById(id)?.contains(active);
  }

  _render() {
    if (!this._built) return;
    const root = this.shadowRoot;
    const err = root.getElementById("error");
    err.hidden = !this._error;
    err.textContent = this._error || "";
    const snap = this._snap;
    if (!snap) {
      root.getElementById("status").textContent = this._entryId ? "Connecting…" : "No Circuit Mapper set up yet.";
      return;
    }
    this._renderControls(snap);
    if (this._pressing) return;
    if (!this._focusedIn("pending")) this._renderPending(snap);
    if (!this._focusedIn("circuits")) this._renderCircuits(snap);
    this._renderUnmonitored(snap);
  }

  _renderControls(snap) {
    const root = this.shadowRoot;
    const toggle = root.getElementById("toggle");
    toggle.textContent = snap.enabled ? "Stop mapping" : "Start mapping";
    toggle.classList.toggle("on", snap.enabled);
    const loc = root.getElementById("location");
    if (root.activeElement !== loc) loc.value = snap.location || "";
    const status = root.getElementById("status");
    status.classList.toggle("live", snap.enabled && snap.active.length > 0);
    if (!snap.enabled) {
      status.innerHTML = `Mapping is off. Watching ${snap.watching} sensors when on.`;
    } else if (snap.active.length) {
      const names = snap.active.map((c) => `<span class="id">${esc(c.short_id)}</span> ${esc(c.name)}`).join(", ");
      const logged = snap.active.every((c) => (snap.logged || []).includes(c.entity_id));
      status.innerHTML = logged
        ? `Logged ${names}. Switch the load off, wait for it to drop, then move to the next outlet.`
        : `Load seen on ${names}. Logging in about ${Math.round(snap.settle_s)} s… Leave it on.`;
    } else {
      status.innerHTML = `Waiting for a jump of ${Math.round(snap.threshold_w)} W or more on ${snap.watching} sensors.`;
    }
  }

  _renderPending(snap) {
    const root = this.shadowRoot;
    root.getElementById("pending-section").hidden = snap.pending.length === 0;
    root.getElementById("pending-count").textContent = snap.pending.length;
    const live = new Set(snap.pending.map((p) => p.uid));
    for (const uid of Object.keys(this._drafts)) if (!live.has(uid)) delete this._drafts[uid];
    root.getElementById("pending").innerHTML = snap.pending
      .map((p) => {
        const target =
          p.kind === "branch"
            ? p.channels.map((c) => `<span class="id">${esc(c.short_id)}</span> ${esc(c.name)}`).join(" + ")
            : "Unmonitored circuit";
        const ids = p.channels.map((c) => c.entity_id).join(", ");
        const value = this._drafts[p.uid] ?? (p.location === UNLABELED ? "" : p.location);
        const legs = p.legs.length ? ` · leg ${esc(p.legs.join(" + "))}` : "";
        return `
          <div class="box pending">
            <div class="title">${target}</div>
            <div class="muted">+${Math.round(p.delta_w).toLocaleString()} W${legs} · ${esc(timeOf(p.time))}</div>
            ${ids ? `<div class="hint">${esc(ids)}</div>` : ""}
            <input type="text" maxlength="100" data-draft="${esc(p.uid)}" value="${esc(value)}"
                   placeholder="Where is this outlet?" style="margin-top:8px">
            <div class="actions">
              <button class="ok" data-action="confirm" data-uid="${esc(p.uid)}">Confirm</button>
              <button class="danger" data-action="discard" data-uid="${esc(p.uid)}">Discard</button>
            </div>
          </div>`;
      })
      .join("");
  }

  _renderCircuits(snap) {
    const root = this.shadowRoot;
    root.getElementById("circuits").innerHTML = snap.circuits
      .map((c) => {
        const chips = c.records
          .map(
            (r) => `<span class="chip">${esc(r.location)}
              <button title="Remove" data-action="remove" data-uid="${esc(r.uid)}">✕</button></span>`
          )
          .join("");
        const renaming = this._renaming === c.entity_id;
        const pending = c.pending ? ` · ${c.pending} to confirm` : "";
        return `
          <div class="circuit ${c.records.length ? "" : "unmapped"}">
            <div class="row">
              <span class="id">${esc(c.short_id)}</span>
              <span class="name grow">${esc(c.name)}</span>
              <span class="muted">${watts(c.power_w)}${pending}</span>
              ${renaming ? "" : `<button class="link" data-action="rename" data-entity="${esc(c.entity_id)}">Rename</button>`}
            </div>
            ${chips ? `<div class="chips">${chips}</div>` : ""}
            ${
              renaming
                ? `<div class="rename">
                    <div class="row">
                      <input class="grow" type="text" maxlength="100" data-rename value="${esc(this._renameDraft)}">
                      <button class="primary" data-action="save-rename">Save</button>
                      <button data-action="cancel-rename">Cancel</button>
                    </div>
                    <div class="hint">Renames all of this circuit's sensors (power, current, energy…) in Home Assistant.</div>
                  </div>`
                : ""
            }
          </div>`;
      })
      .join("");
    if (this._renaming) {
      const input = root.querySelector("input[data-rename]");
      if (input && !this._renameFocused) {
        input.focus();
        input.select();
        this._renameFocused = true;
      }
    }
  }

  _renderUnmonitored(snap) {
    const root = this.shadowRoot;
    root.getElementById("unmonitored-section").hidden = snap.unmonitored.length === 0;
    root.getElementById("unmonitored").innerHTML = snap.unmonitored
      .map(
        (g) => `
        <div class="circuit">
          <div class="name">${g.legs.length ? `Leg ${esc(g.legs.join(" + "))}` : "Unknown leg"}</div>
          <div class="chips">${g.records
            .map(
              (r) => `<span class="chip">${esc(r.location)}
                <button title="Remove" data-action="remove" data-uid="${esc(r.uid)}">✕</button></span>`
            )
            .join("")}</div>
        </div>`
      )
      .join("");
  }

  // ----- actions ---------------------------------------------------------------

  _onClick(ev) {
    const button = ev.target.closest("button[data-action]");
    if (!button) return;
    const { action, uid, entity } = button.dataset;
    if (action === "confirm") this._confirm(uid);
    else if (action === "discard") this._call("discard", { uid }).catch(() => {});
    else if (action === "remove") {
      if (confirm("Remove this location from the circuit map?")) this._call("discard", { uid }).catch(() => {});
    } else if (action === "rename") this._startRename(entity);
    else if (action === "save-rename") this._saveRename();
    else if (action === "cancel-rename") {
      this._renaming = null;
      this._render();
    }
  }

  _confirm(uid) {
    const typed = (this._drafts[uid] ?? "").trim();
    const data = { uid };
    if (typed) data.location = typed;
    this._call("confirm", data)
      .then(() => {
        delete this._drafts[uid];
      })
      .catch(() => {});
    this.shadowRoot.activeElement?.blur();
  }

  _startRename(entityId) {
    const circuit = this._snap?.circuits.find((c) => c.entity_id === entityId);
    if (!circuit) return;
    this._renaming = entityId;
    this._renameFocused = false;
    // Suggest the confirmed locations; otherwise start from the current name.
    this._renameDraft = circuit.locations.length ? circuit.locations.join(" + ") : circuit.base_name;
    this._renderCircuits(this._snap);
  }

  _saveRename() {
    const name = this._renameDraft.trim();
    const entityId = this._renaming;
    if (!name || !entityId) return;
    this._call("rename_circuit", { entity_id: entityId, name })
      .then((res) => {
        this._renaming = null;
        this._toast(`Renamed ${res.renamed.length} sensor${res.renamed.length === 1 ? "" : "s"}`);
        this.shadowRoot.activeElement?.blur();
        this._render();
      })
      .catch(() => {});
  }
}

/** Picks the first Circuit Mapper entry unless told which one to show. */
async function cmEntries(hass) {
  return hass.callWS({ type: "circuit_mapper/entries" });
}

class CircuitMapperPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; min-height: 100vh; background: var(--primary-background-color); }
        .toolbar { display: flex; align-items: center; gap: 8px; height: var(--header-height, 56px); padding: 0 12px;
                   background: var(--app-header-background-color, var(--primary-color));
                   color: var(--app-header-text-color, var(--text-primary-color, #fff));
                   position: sticky; top: 0; z-index: 2; }
        .toolbar .title { font-size: 20px; flex: 1; }
        select { font: inherit; padding: 6px; border-radius: 6px; }
        .content { max-width: 720px; margin: 0 auto; padding: 16px; }
      </style>
      <div class="toolbar">
        <ha-menu-button></ha-menu-button>
        <div class="title">Circuit Mapper</div>
        <select id="entry" hidden></select>
      </div>
      <div class="content"><circuit-mapper-view></circuit-mapper-view></div>
    `;
    this._view = this.shadowRoot.querySelector("circuit-mapper-view");
    this.shadowRoot.getElementById("entry").addEventListener("change", (ev) => {
      this._view.entryId = ev.target.value;
    });
  }

  set hass(hass) {
    this._hass = hass;
    const menu = this.shadowRoot.querySelector("ha-menu-button");
    menu.hass = hass;
    menu.narrow = this._narrow;
    this._view.hass = hass;
    if (!this._loaded) {
      this._loaded = true;
      cmEntries(hass).then((entries) => {
        const select = this.shadowRoot.getElementById("entry");
        select.hidden = entries.length < 2;
        select.innerHTML = entries
          .map((e) => `<option value="${esc(e.entry_id)}">${esc(e.title)}</option>`)
          .join("");
        if (entries.length) this._view.entryId = entries[0].entry_id;
        else this._view.entryId = null;
      });
    }
  }

  set narrow(narrow) {
    this._narrow = narrow;
    const menu = this.shadowRoot.querySelector("ha-menu-button");
    if (menu) menu.narrow = narrow;
  }

  set panel(_panel) {}
  set route(_route) {}
}

class CircuitMapperCard extends HTMLElement {
  setConfig(config) {
    this._config = config || {};
    if (!this._card) {
      this.innerHTML = `<ha-card><div style="padding:16px"><circuit-mapper-view></circuit-mapper-view></div></ha-card>`;
      this._card = this.querySelector("ha-card");
      this._view = this.querySelector("circuit-mapper-view");
    }
    this._card.header = this._config.title ?? "Circuit Mapper";
    if (this._config.entry_id) this._view.entryId = this._config.entry_id;
  }

  set hass(hass) {
    this._view.hass = hass;
    if (!this._config.entry_id && !this._picked) {
      this._picked = true;
      cmEntries(hass).then((entries) => {
        if (entries.length) this._view.entryId = entries[0].entry_id;
      });
    }
  }

  getCardSize() {
    return 8;
  }

  static getStubConfig() {
    return {};
  }
}

if (!customElements.get("circuit-mapper-view")) customElements.define("circuit-mapper-view", CircuitMapperView);
if (!customElements.get("circuit-mapper-panel")) customElements.define("circuit-mapper-panel", CircuitMapperPanel);
if (!customElements.get("circuit-mapper-card")) {
  customElements.define("circuit-mapper-card", CircuitMapperCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "circuit-mapper-card",
    name: "Circuit Mapper",
    description: "Map outlets to panel circuits with a test load, confirm results and rename circuits.",
  });
  console.info(`%c CIRCUIT-MAPPER %c ${CM_VERSION} `, "background:#03a9f4;color:#fff", "");
}
