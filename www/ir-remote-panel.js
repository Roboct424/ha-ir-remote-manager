class IrRemotePanel extends HTMLElement {
  set hass(hass) { this._hass = hass; this._init(); }
  set panel(v) {}
  set narrow(v) {}
  set route(v) {}
  connectedCallback() { if (this._hass) this._init(); }

  async _init() {
    if (this._started) return;
    this._started = true;
    this.style.display = "block";
    this.style.padding = "16px";
    this.style.maxWidth = "900px";
    this.innerHTML = '<h1 style="margin:0 0 12px;font-size:22px;">ИК-пульты</h1><div id="ir-root">Загрузка…</div>';
    await this._reload();
  }

  async _reload() {
    try {
      this._data = await this._hass.callWS({ type: "ir_remote_manager/list" });
    } catch (e) {
      document.getElementById("ir-root").textContent = "Ошибка: " + e;
      return;
    }
    this._selected = null;
    this._search = "";
    this._render();
  }

  _render() {
    const d = this._data;
    const root = document.getElementById("ir-root");
    const blasters = d.blasters || [];
    const cat = (d.catalog && d.catalog.climate) || [];
    const devices = d.devices || [];

    root.innerHTML = `
      <div style="border:1px solid var(--divider-color,#ddd);border-radius:8px;padding:12px;margin-bottom:16px;">
        <h3 style="margin:0 0 8px;">Новое устройство</h3>
        <div style="display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin-bottom:8px;">
          <label>ИК-бластер:
            <select id="ir-blaster">
              ${blasters.map(b => `<option value="${b.ieee}">${b.ieee}</option>`).join("")}
            </select>
          </label>
          <label>Тип:
            <select id="ir-type"><option value="climate">Кондиционер (термостат)</option></select>
          </label>
          <label>Поиск по каталогу:
            <input id="ir-search" placeholder="бренд / модель" style="min-width:220px;">
          </label>
        </div>
        <div id="ir-catalog" style="max-height:280px;overflow:auto;border:1px solid var(--divider-color,#ddd);border-radius:6px;padding:4px;font-size:13px;"></div>
        <div style="margin-top:8px;display:flex;gap:12px;align-items:center;">
          <label>Название: <input id="ir-name" placeholder="напр. Кондиционер гостиная" style="min-width:260px;"></label>
          <button id="ir-create">Создать</button>
        </div>
      </div>
      <div style="border:1px solid var(--divider-color,#ddd);border-radius:8px;padding:12px;">
        <h3 style="margin:0 0 8px;">Мои устройства</h3>
        <div id="ir-devices"></div>
      </div>`;

    const renderCatalog = () => {
      const q = this._search.toLowerCase();
      const list = cat.filter(c =>
        !q || (c.manufacturer + " " + (c.models || []).join(" ")).toLowerCase().includes(q));
      const shown = list.slice(0, 200);
      document.getElementById("ir-catalog").innerHTML =
        `<div style="color:#888;padding:4px;">Найдено: ${list.length} (показаны ${shown.length})</div>` +
        shown.map(c => `<div data-id="${c.id}" class="ir-cat-item" style="padding:4px 6px;cursor:pointer;${this._selected === c.id ? "background:#1565c0;color:#fff;border-radius:4px;" : ""}">${c.id} — ${c.manufacturer} — ${(c.models || []).slice(0, 2).join(", ")}</div>`).join("");
      document.querySelectorAll(".ir-cat-item").forEach(el => {
        el.addEventListener("click", () => {
          this._selected = el.getAttribute("data-id");
          const c = cat.find(x => x.id === this._selected);
          if (c) document.getElementById("ir-name").value = "Кондиционер " + c.manufacturer + " " + (c.models || [""])[0];
          renderCatalog();
        });
      });
    };

    document.getElementById("ir-search").addEventListener("input", ev => {
      this._search = ev.target.value; renderCatalog();
    });

    document.getElementById("ir-create").addEventListener("click", async () => {
      if (!this._selected) { alert("Выберите устройство из каталога"); return; }
      const blaster = document.getElementById("ir-blaster").value;
      const name = document.getElementById("ir-name").value.trim() || ("Кондиционер " + this._selected);
      try {
        await this._hass.callWS({
          type: "ir_remote_manager/create",
          blaster, code_type: "climate", code_id: this._selected, name,
        });
        await this._reload();
      } catch (e) { alert("Ошибка: " + e); }
    });

    document.getElementById("ir-devices").innerHTML = devices.length
      ? devices.map(x => `<div style="display:flex;justify-content:space-between;align-items:center;padding:4px 0;border-bottom:1px solid var(--divider-color,#eee);">
          <span><b>${x.name}</b> — ${x.type} — код ${x.code_id} — бластер ${x.blaster}</span>
          <button data-del="${x.id}">Удалить</button>
        </div>`).join("")
      : "Пока ничего не создано.";

    document.querySelectorAll("button[data-del]").forEach(b => {
      b.addEventListener("click", async () => {
        await this._hass.callWS({ type: "ir_remote_manager/delete", device_id: b.getAttribute("data-del") });
        await this._reload();
      });
    });

    renderCatalog();
  }
}
customElements.define("ir-remote-panel", IrRemotePanel);
