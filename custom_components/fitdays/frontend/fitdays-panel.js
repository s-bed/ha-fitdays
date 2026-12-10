const STATUS = {
  pending: "Ready to upload",
  ignored: "Ignored",
  uploaded: "Uploaded",
  check_garmin: "Check Garmin",
};

const METRICS = [
  ["percent_fat", "Body fat estimate", "%"],
  ["fat_mass", "Fat mass estimate", " kg"],
  ["fat_free_mass", "Fat-free mass estimate", " kg"],
  ["bmi", "BMI", ""],
  ["impedance_ohm", "Impedance", " Ω"],
];

const escape = (value) => String(value).replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[char]);

const number = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 });
const date = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

const styles = `
  :host { display: block; color: var(--primary-text-color); }
  header { position: sticky; top: 0; z-index: 1; min-height: var(--header-height, 56px);
    display: flex; align-items: center; gap: 12px; padding: 0 18px;
    background: var(--app-header-background-color, var(--card-background-color));
    color: var(--app-header-text-color, var(--primary-text-color)); }
  header span { font-size: 20px; font-weight: 500; }
  main { max-width: 840px; padding: 28px 20px 48px; margin: auto; }
  h1, h2, p { margin: 0; }
  h1 { font-size: 28px; font-weight: 600; }
  h2 { font-size: 18px; font-weight: 600; }
  p { line-height: 1.5; }
  .toolbar { display: flex; gap: 16px; justify-content: space-between; align-items: flex-end; flex-wrap: wrap; }
  .muted, dt, time { color: var(--secondary-text-color); }
  a { color: var(--primary-color); }
  .description { margin-top: 6px; }
  .account { display: grid; gap: 6px; font-weight: 500; }
  input, select, button { font: inherit; box-sizing: border-box; min-height: 42px; border: 1px solid var(--divider-color);
    border-radius: 8px; background: var(--card-background-color); color: var(--primary-text-color);
    padding: 7px 12px; }
  button { cursor: pointer; }
  button:disabled { opacity: .55; cursor: default; }
  button.primary { color: var(--text-primary-color, white); background: var(--primary-color); border-color: transparent; }
  button:focus-visible, select:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .scale { margin-top: 26px; }
  .scale > h2 { margin-bottom: 6px; }
  .captures { display: grid; gap: 10px; margin-top: 12px; }
  .capture, .empty { padding: 16px; background: var(--card-background-color);
    border: 1px solid var(--divider-color); border-radius: 12px; }
  .summary { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; }
  .weight { display: block; margin-bottom: 2px; font-size: 25px; font-weight: 600; font-variant-numeric: tabular-nums; }
  .status { padding: 5px 9px; border-radius: 8px; background: var(--secondary-background-color);
    color: var(--secondary-text-color); font-size: 13px; white-space: nowrap; }
  .uploaded { color: var(--success-color, #258252); }
  .check_garmin { color: var(--warning-color, #ac6500); }
  .error { color: var(--error-color); margin-top: 10px; }
  dl { display: flex; column-gap: 26px; row-gap: 8px; flex-wrap: wrap; margin: 14px 0 0; }
  dt { font-size: 13px; }
  dd { margin: 3px 0 0; font-variant-numeric: tabular-nums; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
  .note { line-height: 1.4; margin-top: 10px; }
  dialog { min-width: min(280px, 80vw); padding: 18px; border: 1px solid var(--divider-color);
    border-radius: 12px; color: var(--primary-text-color); background: var(--card-background-color); }
  dialog::backdrop { background: rgb(0 0 0 / .45); }
  dialog label { display: grid; gap: 6px; margin-top: 12px; }
  dialog .actions { justify-content: flex-end; }
  @media (max-width: 500px) { main { padding: 18px 12px 32px; } }
`;

class FitdaysPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `<style>${styles}</style><header><ha-menu-button></ha-menu-button>
      <span>Fitdays Scale</span></header><main></main>
      <dialog aria-labelledby="fitdays-result-title"><form>
        <h2 id="fitdays-result-title">Fitdays app result</h2>
        <p class="muted note" id="result-date"></p>
        <label>Body fat (%)<input name="percent_fat" type="number" min="1" max="70" step="any" required></label>
        <div class="actions"><button type="button" class="cancel">Cancel</button>
          <button type="submit" class="primary">Save</button></div>
      </form></dialog>`;
    this.content = this.shadowRoot.querySelector("main");
    this.menu = this.shadowRoot.querySelector("ha-menu-button");
    this.resultDialog = this.shadowRoot.querySelector("dialog");
    this.resultInput = this.resultDialog.querySelector("input");
    this.resultDialog.querySelector(".cancel").addEventListener("click", () => this.resultDialog.close());
    this.resultDialog.querySelector("form").addEventListener("submit", (event) => {
      event.preventDefault();
      const selection = this.resultDialog.dataset;
      const percentFat = this.resultInput.valueAsNumber;
      this.resultDialog.close();
      void this.review({ action: "fitdays-result", entry: selection.entry, id: selection.id, percentFat });
    });
    this.busy = new Set();
    this.account = "";
    this.content.addEventListener("change", (event) => {
      if (event.target.id === "garmin-account") {
        this.account = event.target.value;
        for (const button of this.content.querySelectorAll('button[data-action="upload"]')) {
          button.disabled = !this.account || this.busy.has(button.dataset.id);
        }
      }
    });
    this.content.addEventListener("click", (event) => {
      const button = event.target.closest("button[data-action]");
      if (!button || button.disabled) return;
      if (button.dataset.action === "fitdays-result") {
        this.editFitdaysResult(button.dataset);
      } else {
        void this.review(button.dataset);
      }
    });
    this.render();
  }

  set hass(value) {
    const first = !this._hass;
    this._hass = value;
    this.menu.hass = value;
    if (first && this.isConnected) void this.refresh();
  }

  set narrow(value) {
    this.menu.narrow = value;
  }

  connectedCallback() {
    void this.refresh();
    this.refreshTimer = setInterval(() => void this.refresh(), 5000);
  }

  disconnectedCallback() {
    clearInterval(this.refreshTimer);
  }

  async refresh() {
    if (!this._hass) return;
    const request = this.request = (this.request ?? 0) + 1;
    try {
      const state = await this._hass.callWS({ type: "fitdays/captures/list" });
      if (this.request !== request) return;
      if (this.readError || JSON.stringify(state) !== JSON.stringify(this.state)) {
        this.readError = "";
        this.state = state;
        if (!state.accounts.some((account) => account.id === this.account)) {
          this.account = state.accounts.length === 1 ? state.accounts[0].id : "";
        }
        this.render();
      }
    } catch (error) {
      if (this.request !== request) return;
      this.readError = error.message || "Could not load the captures.";
      this.render();
    }
  }

  editFitdaysResult({ entry, id }) {
    const scale = this.state.scales.find((item) => item.id === entry);
    const capture = scale?.captures.find((item) => item.id === id);
    if (!capture) return;
    this.resultDialog.dataset.entry = entry;
    this.resultDialog.dataset.id = id;
    this.resultDialog.querySelector("#result-date").textContent = date.format(new Date(capture.timestamp));
    this.resultInput.value = capture.fitdays_body_fat_source === "app" ? capture.fitdays_percent_fat : "";
    this.resultDialog.showModal();
    this.resultInput.focus();
  }

  async review({ action, entry, id, retry, percentFat }) {
    if (this.busy.has(id)) return;
    if (retry && !window.confirm("Retry only if this weigh-in is missing in Garmin Connect. Continue?")) return;
    const message = { entry_id: entry, capture_id: id };
    if (action === "upload") {
      if (!this.account) return;
      Object.assign(message, { type: "fitdays/captures/upload", account_id: this.account, retry: !!retry });
    } else if (action === "estimate") {
      message.type = "fitdays/captures/estimate";
    } else if (action === "fitdays-result") {
      Object.assign(message, { type: "fitdays/captures/fitdays_body_fat", percent_fat: percentFat });
    } else {
      Object.assign(message, { type: "fitdays/captures/review", status: action });
    }
    this.busy.add(id);
    this.actionError = "";
    this.render();
    try {
      await this._hass.callWS(message);
    } catch (error) {
      this.actionError = error.message || "Could not update this capture.";
    } finally {
      await this.refresh();
      this.busy.delete(id);
      this.render();
    }
  }

  captureMarkup(scale, capture) {
    const busy = this.busy.has(capture.id) || capture.uploading;
    const status = capture.uploading ? "Uploading…" : STATUS[capture.status];
    const source = capture.fitdays_body_fat_source;
    const fitdaysResult = capture.fitdays_percent_fat != null;
    const bodyFatLabel = {
      app: "Fitdays app body fat",
      standard: "Fitdays body fat (Standard)",
      athlete: "Fitdays body fat (Athlete)",
    }[source] ?? "Body fat estimate";
    const values = { ...capture.metrics, impedance_ohm: capture.impedance_ohm };
    const metrics = METRICS.filter(([key]) => values[key] != null).map(([key, label, unit]) => {
      const title = key === "percent_fat" ? bodyFatLabel : label;
      return `<div><dt>${title}</dt><dd>${number.format(values[key])}${unit}</dd></div>`;
    }).join("");
    const uploadLabel = fitdaysResult ? "Upload to Garmin"
      : values.bmi >= 10 && values.bmi <= 60 ? "Upload weight and BMI" : "Upload weight";
    const button = (label, action, retry = false) => `<button type="button" class="${action === "upload" ? "primary" : ""}"
      data-action="${action}" data-entry="${escape(scale.id)}" data-id="${escape(capture.id)}"
      ${retry ? 'data-retry="true"' : ""} ${busy || (action === "upload" && !this.account) ? "disabled" : ""}>${label}</button>`;
    const actions = {
      pending: () => (capture.can_estimate ? button("Calculate estimates", "estimate") : "")
        + button(source === "app" ? "Edit Fitdays app result" : "Enter Fitdays app result", "fitdays-result")
        + button(uploadLabel, "upload") + button("Ignore", "ignored"),
      ignored: () => button("Restore to review", "pending"),
      check_garmin: () => button("Retry upload", "upload", true) + button("Mark uploaded", "uploaded"),
    }[capture.status]?.();
    const destination = capture.garmin_account ? `<p class="muted note">Garmin account ${escape(capture.garmin_account)}</p>` : "";
    return `<article class="capture"><div class="summary"><div>
        <strong class="weight">${number.format(capture.weight_kg)} kg</strong>
        <time datetime="${escape(capture.timestamp)}">${date.format(new Date(capture.timestamp))}</time>
      </div><span class="status ${escape(capture.status)}">${status}</span></div>
      ${metrics ? `<dl>${metrics}</dl>` : ""}${destination}
      ${actions ? `<div class="actions">${actions}</div>` : ""}</article>`;
  }

  render() {
    const data = this.state;
    const account = data?.accounts.length ? `<label class="account" for="garmin-account">Garmin account
      <select id="garmin-account"><option value="">Choose an account</option>${data.accounts.map((entry) =>
        `<option value="${escape(entry.id)}" ${entry.id === this.account ? "selected" : ""}>${escape(entry.name)}</option>`).join("")}
      </select></label>` : "";
    const errors = [this.readError, this.actionError].filter(Boolean).map((error) =>
      `<p class="error" role="alert">${escape(error)}</p>`).join("");
    let hint = "";
    if (data?.scales.length && !data.garmin_available) {
      hint = "Install or update Garmin Connect in Home Assistant to enable body composition uploads.";
    } else if (data?.scales.length && !data.accounts.length) {
      hint = "Set up a Garmin Connect account with an enabled weight sensor to upload captures.";
    }
    const scales = data?.scales.map((scale) => `<section class="scale"><h2>${escape(scale.name)}</h2>
      ${scale.profile_configured ? "" : '<p class="muted"><a href="/config/integrations/integration/fitdays">Configure a profile</a> to estimate body fat from impedance.</p>'}
      <div class="captures">${scale.captures.length ? scale.captures.map((capture) => this.captureMarkup(scale, capture)).join("") :
        '<p class="empty">No weigh-ins yet. Step on the scale and wait for the weight to settle.</p>'}</div></section>`).join("");
    this.content.innerHTML = `<div class="toolbar"><div><h1>Recent weigh-ins</h1>
      <p class="muted description">Review the last five captures from each scale.</p></div>${account}</div>
      ${errors}${hint ? `<p class="muted note">${hint}</p>` : ""}
      ${data ? scales || '<p class="empty scale">Add a Fitdays Scale in Settings → Devices &amp; services.</p>' :
        this.readError ? "" : '<p class="empty scale">Loading captures…</p>'}`;
  }
}

if (!customElements.get("fitdays-scale-panel")) {
  customElements.define("fitdays-scale-panel", FitdaysPanel);
}
