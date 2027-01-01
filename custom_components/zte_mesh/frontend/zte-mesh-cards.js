const TEXT = {
  en: {
    download: "Download", upload: "Upload", month: "This month", down: "down", up: "up",
    good: "good", fair: "fair", weak: "weak", none: "no signal",
    offline: "No internet", paused: "Data paused, the panel is in use", roaming: "Roaming",
    limit: "Data limit reached", update: "Firmware update available", sms: "Unread messages",
    priority: "Traffic priority", lights: "Lights", restart: "Restart", sure: "Restart now?",
    schedule: "Automatic restart", every: (n) => (n === 1 ? "every day" : `every ${n} days`),
    weekly: "weekly", between: (a, b) => `between ${a} and ${b}`, at: (a) => `at ${a}`,
    wired: "Wired or unknown", away: "Not connected", internet: "Internet access",
    cut: "Internet off", empty: "No devices", pick: "Pick a ZTE Mesh router in the card settings.",
    failed: "The change failed", sent: "Restart requested", device: "Router",
    routerCard: "ZTE Mesh: router", routerInfo: "Signal, transfer and router controls",
    devicesCard: "ZTE Mesh: devices", devicesInfo: "Devices by access point, with internet switches",
  },
  pl: {
    download: "Pobieranie", upload: "Wysyłanie", month: "W tym miesiącu", down: "pobrane", up: "wysłane",
    good: "dobry", fair: "średni", weak: "słaby", none: "brak sygnału",
    offline: "Brak internetu", paused: "Dane wstrzymane, panel w użyciu", roaming: "Roaming",
    limit: "Limit danych przekroczony", update: "Dostępna aktualizacja firmware", sms: "Nieprzeczytane SMS-y",
    priority: "Priorytet ruchu", lights: "Diody", restart: "Uruchom ponownie", sure: "Na pewno?",
    schedule: "Automatyczny restart", every: (n) => (n === 1 ? "codziennie" : `co ${n} dni`),
    weekly: "co tydzień", between: (a, b) => `między ${a} a ${b}`, at: (a) => `o ${a}`,
    wired: "Kablem lub nieznane", away: "Poza siecią", internet: "Dostęp do internetu",
    cut: "Internet odcięty", empty: "Brak urządzeń", pick: "Wybierz router ZTE Mesh w ustawieniach karty.",
    failed: "Zmiana się nie powiodła", sent: "Wysłano polecenie restartu", device: "Router",
    routerCard: "ZTE Mesh: router", routerInfo: "Sygnał, transfer i sterowanie routerem",
    devicesCard: "ZTE Mesh: urządzenia", devicesInfo: "Urządzenia według access pointów, z przełącznikami internetu",
  },
};
const words = (hass) => TEXT[(hass?.locale?.language || navigator.language || "en").slice(0, 2)] || TEXT.en;

const STYLE = `
  ha-card { padding: 16px; display: flex; flex-direction: column; gap: 16px; height: 100%; box-sizing: border-box; }
  button, select { font: inherit; color: inherit; }
  button { background: none; border: 0; padding: 0; cursor: pointer; text-align: start; }
  button:focus-visible, select:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .muted { color: var(--secondary-text-color); font-size: 12px; line-height: 16px; }
  .head { display: flex; align-items: center; gap: 12px; }
  .head .grow, .row .grow { flex: 1; min-width: 0; }
  .title { font-size: 16px; font-weight: 500; line-height: 22px; }
  .clip { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .bars { display: flex; align-items: flex-end; gap: 3px; height: 22px; }
  .bars i { width: 5px; border-radius: 2px; background: var(--divider-color); }
  .bars i.on { background: var(--primary-color); }
  .tiles { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; align-items: start; }
  .value { font-size: 20px; line-height: 26px; font-weight: 500; font-variant-numeric: tabular-nums; }
  .value small { font-size: 12px; font-weight: 400; color: var(--secondary-text-color); }
  .signal { display: grid; gap: 6px; width: 100%; }
  .signal .line { display: flex; justify-content: space-between; gap: 8px; font-size: 14px; line-height: 20px; }
  .track { height: 6px; border-radius: 3px; background: var(--divider-color); overflow: hidden; }
  .track i { display: block; height: 100%; border-radius: 3px; }
  .good { background: var(--success-color, #43a047); }
  .fair { background: var(--warning-color, #ffa600); }
  .weak { background: var(--error-color, #db4437); }
  .notes { display: flex; flex-wrap: wrap; gap: 8px; }
  .note { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 14px; font-size: 13px;
    border: 1px solid var(--divider-color); --mdc-icon-size: 16px; }
  .note.bad ha-icon { color: var(--error-color); }
  .note.warn ha-icon { color: var(--warning-color); }
  .controls { display: grid; gap: 12px; border-top: 1px solid var(--divider-color); padding-top: 16px; }
  .row { display: flex; align-items: center; gap: 12px; min-height: 40px; }
  select { background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 8px;
    padding: 8px; max-width: 60%; min-height: 40px; box-sizing: border-box; }
  .action { display: inline-flex; align-items: center; gap: 8px; min-height: 40px; padding: 0 14px; border-radius: 20px;
    border: 1px solid var(--divider-color); --mdc-icon-size: 18px; white-space: nowrap; }
  .action.ask { border-color: var(--error-color); color: var(--error-color); }
  .group { display: grid; grid-template-columns: minmax(0, 1fr); gap: 2px; }
  .group h3 { display: flex; align-items: center; gap: 8px; margin: 0; font-size: 14px; font-weight: 500; line-height: 20px;
    padding-bottom: 4px; border-bottom: 1px solid var(--divider-color); --mdc-icon-size: 18px; }
  .group h3 .count { color: var(--secondary-text-color); font-weight: 400; }
  .badge { font-size: 12px; color: var(--secondary-text-color); white-space: nowrap; font-variant-numeric: tabular-nums; }
  .switch { position: relative; flex: none; width: 40px; height: 40px; }
  .switch::before { content: ""; position: absolute; inset: 10px 2px; border-radius: 10px; background: var(--disabled-color, #9e9e9e); transition: background .15s; }
  .switch::after { content: ""; position: absolute; top: 13px; left: 5px; width: 14px; height: 14px; border-radius: 50%; background: #fff; transition: transform .15s; }
  .switch[aria-checked="true"]::before { background: var(--primary-color); }
  .switch[aria-checked="true"]::after { transform: translateX(16px); }
  .switch[disabled] { opacity: .5; cursor: default; }
  .cut .name { color: var(--error-color); }
  @media (prefers-reduced-motion: reduce) { .switch::before, .switch::after { transition: none; } }
`;

// Device names come from the network, so text is never parsed as HTML.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}
const icon = (name) => el("ha-icon", { icon: name });

class ZteCard extends HTMLElement {
  static getConfigForm() {
    return {
      schema: [{ name: "device", required: true, selector: { device: { integration: "zte_mesh" } } }],
      computeLabel: () => words(document.querySelector("home-assistant")?.hass).device,
    };
  }

  static getStubConfig(hass) {
    const found = Object.values(hass.entities || {}).find(
      (item) => item.platform === "zte_mesh" && item.translation_key === "clients" &&
        Object.values(hass.entities).some((other) => other.device_id === item.device_id && other.translation_key === "node_clients"));
    return { device: found?.device_id || "" };
  }

  setConfig(config) {
    this._config = config;
    this._drawn = undefined;
    this._update();
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  getCardSize() { return 6; }
  getGridOptions() { return { columns: 12, min_columns: 6 }; }

  _entities() {
    const found = { all: [] };
    for (const item of Object.values(this._hass.entities || {})) {
      if (item.platform !== "zte_mesh") continue;
      // Internet switches belong to the tracked devices, not to the router.
      const tracked = item.translation_key === "internet" && item.entity_id.startsWith("switch.");
      if (item.device_id !== this._config.device && !tracked) continue;
      const state = this._hass.states[item.entity_id];
      if (!state) continue;
      const entry = { id: item.entity_id, key: item.translation_key, domain: item.entity_id.split(".")[0], state };
      found.all.push(entry);
      found[`${entry.domain}.${entry.key}`] ??= entry;
    }
    return found;
  }

  _update(force = false) {
    if (!this._hass || !this._config) return;
    const found = this._entities();
    const drawn = [this._ask, this._busy, this._hass.locale?.language, this._hass.devices?.[this._config.device],
      ...found.all.map((entry) => entry.state)];
    if (!force && this._drawn?.length === drawn.length && drawn.every((item, i) => item === this._drawn[i])) return;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const active = this.shadowRoot.activeElement;
    if (!force && active?.tagName === "SELECT") return;
    const focus = active?.dataset?.focus;
    this._drawn = drawn;
    const body = found.all.length ? this._render(found, words(this._hass)) : [el("div", { class: "muted" }, words(this._hass).pick)];
    this.shadowRoot.replaceChildren(el("style", {}, STYLE), el("ha-card", {}, body));
    if (focus) this.shadowRoot.querySelector(`[data-focus="${CSS.escape(focus)}"]`)?.focus();
  }

  _name() {
    const device = this._hass.devices?.[this._config.device];
    return device?.name_by_user || device?.name || "ZTE";
  }

  _more(id) {
    this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: id } }));
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { bubbles: true, composed: true, detail: { message } }));
  }

  async _call(id, domain, service, data = {}, done = undefined) {
    this._busy = id;
    this._update();
    try {
      await this._hass.callService(domain, service, { entity_id: id, ...data });
      if (done) this._toast(done);
    } catch (err) {
      this._toast(`${words(this._hass).failed}: ${err.message || err}`);
    } finally {
      this._busy = undefined;
      this._update(true);
    }
  }

  _toggle(entry, label) {
    const on = entry.state.state === "on";
    const unknown = !["on", "off"].includes(entry.state.state);
    return el("button", {
      class: "switch", role: "switch", "aria-checked": String(on), "aria-label": label, "data-focus": entry.id,
      disabled: unknown || this._busy === entry.id,
      onclick: () => this._call(entry.id, "switch", on ? "turn_off" : "turn_on"),
    });
  }

  _restart(entry, label, t) {
    const asking = this._ask === entry.id;
    return el("button", {
      class: `action${asking ? " ask" : ""}`, "data-focus": entry.id, "aria-label": asking ? undefined : label,
      disabled: entry.state.state === "unavailable" || this._busy === entry.id,
      onclick: () => {
        clearTimeout(this._timer);
        this._ask = asking ? undefined : entry.id;
        if (asking) { this._call(entry.id, "button", "press", {}, t.sent); return; }
        this._timer = setTimeout(() => { this._ask = undefined; this._update(); }, 5000);
        this._update();
      },
    }, icon("mdi:restart"), asking ? t.sure : t.restart);
  }
}

const known = (entry) => entry && !["unknown", "unavailable"].includes(entry.state.state);

class ZteMeshRouterCard extends ZteCard {
  _render(e, t) {
    const show = (entry) => (known(entry) ? this._hass.formatEntityState(entry.state) : "–");
    const sensor = (key) => e[`sensor.${key}`];
    const isOn = (key) => e[`binary_sensor.${key}`]?.state.state === "on";

    const level = known(sensor("signal_bars")) ? Number(sensor("signal_bars").state.state) : 0;
    const head = el("div", { class: "head" }, el("div", { class: "grow" },
      el("div", { class: "title clip" }, this._name()),
      el("div", { class: "muted clip" }, [sensor("operator"), sensor("network_type")].filter(known).map(show).join(" · "))),
      sensor("signal_bars") && el("button", { class: "bars", "data-focus": "bars", "aria-label": `${level}/5`,
        onclick: () => this._more(sensor("signal_bars").id) },
      [1, 2, 3, 4, 5].map((n) => el("i", { class: n <= level ? "on" : "", style: `height:${20 * n}%` }))));

    const number = (entry) => {
      if (!known(entry)) return "–";
      const [value, ...unit] = show(entry).split(/\s+/);
      return [value, " ", el("small", {}, unit.join(" "))];
    };
    const tile = (label, entry, extra) => entry && el("button", { "data-focus": entry.id, onclick: () => this._more(entry.id) },
      el("div", { class: "muted clip" }, label), el("div", { class: "value clip" }, number(entry)), extra && el("div", { class: "muted clip" }, extra));
    const tiles = el("div", { class: "tiles" },
      tile(t.download, sensor("received_rate")), tile(t.upload, sensor("sent_rate")),
      tile(t.month, sensor("month_received"), known(sensor("month_sent")) && `${t.up}: ${show(sensor("month_sent"))}`));

    const signal = (label, prefix) => {
      const power = sensor(`${prefix}_rsrp`);
      if (!power) return null;
      const value = known(power) ? Number(power.state.state) : undefined;
      const quality = value === undefined ? "none" : value >= -90 ? "good" : value >= -105 ? "fair" : "weak";
      const width = value === undefined ? 0 : Math.min(100, Math.max(4, ((value + 120) / 50) * 100));
      const details = [known(power) && show(power), known(sensor(`${prefix}_snr`)) && `SNR ${show(sensor(`${prefix}_snr`))}`, t[quality]];
      return el("button", { class: "signal", "data-focus": power.id, onclick: () => this._more(power.id) },
        el("div", { class: "line" }, el("span", {}, [label, known(sensor(`${prefix}_band`)) && show(sensor(`${prefix}_band`))].filter(Boolean).join(" ")),
          el("span", { class: "muted" }, details.filter(Boolean).join(" · "))),
        el("div", { class: "track" }, el("i", { class: quality, style: `width:${width}%` })));
    };

    const note = (when, kind, image, text, entry) => when && el("button", { class: `note ${kind}`, "data-focus": entry.id,
      onclick: () => this._more(entry.id) }, icon(image), text);
    const binary = (key) => e[`binary_sensor.${key}`];
    const sms = sensor("sms_unread");
    const notes = [
      note(binary("internet")?.state.state === "off", "bad", "mdi:web-off", t.offline, binary("internet")),
      note(isOn("limit_reached"), "bad", "mdi:gauge-full", t.limit, binary("limit_reached")),
      note(isOn("in_use"), "warn", "mdi:pause-circle-outline", t.paused, binary("in_use")),
      note(isOn("roaming"), "warn", "mdi:map-marker-radius-outline", t.roaming, binary("roaming")),
      note(isOn("update"), "", "mdi:package-up", t.update, binary("update")),
      note(known(sms) && Number(sms.state.state) > 0, "", "mdi:message-badge-outline", `${t.sms}: ${sms?.state.state}`, sms),
    ].filter(Boolean);

    const priority = e["select.priority"], lights = e["switch.lights"], restart = e["button.restart"];
    const controls = [
      priority && el("label", { class: "row" }, el("span", { class: "grow" }, t.priority),
        el("select", { "data-focus": priority.id, disabled: !known(priority) || this._busy === priority.id,
          onchange: (event) => { const option = event.target.value; event.target.blur(); this._call(priority.id, "select", "select_option", { option }); },
          onblur: () => this._update() },
        (priority.state.attributes.options || []).map((option) => el("option", { value: option, selected: option === priority.state.state },
          this._hass.formatEntityState(priority.state, option))))),
      lights && el("div", { class: "row" }, el("span", { class: "grow" }, t.lights), this._toggle(lights, t.lights)),
      restart && el("div", { class: "row" }, el("div", { class: "grow" }, this._schedule(sensor("restart_schedule"), t)), this._restart(restart, `${t.restart}: ${this._name()}`, t)),
    ].filter(Boolean);
    if (!restart) {
      const plan = this._schedule(sensor("restart_schedule"), t);
      if (plan) controls.push(plan);
    }
    return [head, notes.length ? el("div", { class: "notes" }, notes) : null, tiles, signal("5G", "nr"), signal("LTE", "lte"),
      controls.length ? el("div", { class: "controls" }, controls) : null].filter(Boolean);
  }

  _schedule(entry, t) {
    if (!known(entry) || entry.state.state === "off") return null;
    const { interval_days: days, time, window_hours: hours } = entry.state.attributes;
    const often = entry.state.state === "weekly" ? t.weekly : days ? t.every(days) : "";
    let when = "";
    if (time) {
      const [hour, minute] = time.split(":");
      when = hours ? t.between(time, `${String((Number(hour) + hours) % 24).padStart(2, "0")}:${minute}`) : t.at(time);
    }
    return el("div", { class: "muted" }, `${t.schedule}: ${[often, when].filter(Boolean).join(", ")}`);
  }
}

class ZteMeshDevicesCard extends ZteCard {
  _render(e, t) {
    const clients = e["sensor.clients"];
    const devices = clients?.state.attributes.devices || [];
    const switches = new Map(e.all.filter((entry) => entry.key === "internet" && entry.domain === "switch")
      .map((entry) => [entry.state.attributes.mac, entry]));
    const groups = new Map();
    const add = (key, device) => groups.set(key, [...(groups.get(key) || []), device]);
    for (const device of devices) add(device.access_point || "", device);
    const online = new Set(devices.map((device) => device.mac));
    for (const [mac, entry] of switches) if (!online.has(mac)) add(null, { mac, name: entry.state.attributes.device || mac });

    const order = [...groups.keys()].sort((a, b) => (a === null) - (b === null) || (a === "") - (b === "") || String(a).localeCompare(String(b)));
    const total = known(clients) ? clients.state.state : "–";
    const head = el("div", { class: "head" }, el("div", { class: "title grow clip" }, this._name()),
      clients && el("button", { class: "value", "data-focus": clients.id, onclick: () => this._more(clients.id) }, total));
    if (!groups.size) return [head, el("div", { class: "muted" }, t.empty)];
    return [head, ...order.map((key) => this._group(key, groups.get(key), switches, t))];
  }

  _group(key, devices, switches, t) {
    const [image, title] = key === null ? ["mdi:lan-disconnect", t.away] : key === "" ? ["mdi:ethernet", t.wired] : ["mdi:access-point", key];
    return el("section", { class: "group" },
      el("h3", {}, icon(image), el("span", { class: "grow clip" }, title), el("span", { class: "count" }, String(devices.length))),
      devices.map((device) => {
        const entry = switches.get(device.mac);
        const cut = entry?.state.state === "off";
        const ip = device.ip && device.ip !== device.name ? device.ip : null;
        return el("div", { class: `row${cut ? " cut" : ""}` },
          el("div", { class: "grow" }, el("div", { class: "name clip" }, device.name),
            (ip || cut) && el("div", { class: "muted clip" }, [ip, cut && t.cut].filter(Boolean).join(" · "))),
          device.band && el("span", { class: "badge" }, device.band),
          entry && this._toggle(entry, `${t.internet}: ${device.name}`));
      }));
  }
}

const text = words();
for (const [type, card, name, description] of [
  ["zte-mesh-router-card", ZteMeshRouterCard, text.routerCard, text.routerInfo],
  ["zte-mesh-devices-card", ZteMeshDevicesCard, text.devicesCard, text.devicesInfo],
]) {
  if (customElements.get(type)) continue;
  customElements.define(type, card);
  (window.customCards ??= []).push({ type, name, description, preview: true, documentationURL: "https://github.com/bemolxd/ha-zte-mesh" });
}
