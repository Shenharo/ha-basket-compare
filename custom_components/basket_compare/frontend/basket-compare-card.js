/**
 * Basket Compare card: Hatzi Hinam ↔ Yochananof.
 *
 * Draws the latest Hatzi Hinam order line by line next to Yochananof's price for the same
 * product, marks Yochananof's deals, says whether splitting the basket is worth it, and
 * can send the cheaper lines to the Yochananof smart-cart list.
 *
 * Everything comes from the comparison sensor's attributes. The sensor is found by its
 * `basket_compare` attribute, so the card works without an entity configured.
 */

const CARD_TAG = "basket-compare-card";

const FILTERS = [
  { key: "all", label: "הכול" },
  { key: "cheaper", label: "זול ביוחננוף" },
  { key: "deals", label: "מבצעים ביוחננוף" },
  { key: "unsure", label: "לבדיקה" },
];

const REASONS = {
  not_found: "לא נמצא ביוחננוף",
  different_units: "ביוחננוף נמכר לפי משקל",
  no_price: "אין מחיר ביוחננוף",
  ignored: "הוצא מההשוואה",
  lookup_failed: "יוחננוף לא ענה",
};

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function money(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  // Isolated LTR: inside the RTL card the bidi algorithm would otherwise move the sign
  // and the shekel sign to the wrong side, and turn "19:00–21:00" into "21:00–19:00".
  return `<bdi dir="ltr">₪${Number(value).toFixed(2)}</bdi>`;
}

function ltr(text) {
  return `<bdi dir="ltr">${esc(text)}</bdi>`;
}

function qty(row) {
  const n = Number(row.quantity);
  return `${Number.isInteger(n) ? n : n.toFixed(2).replace(/0+$/, "")} ${row.unit || ""}`.trim();
}

// Hatzi Hinam's order email names each product but links none. Its search takes the words
// in the path and, given a barcode, answers with that one product; a product page itself
// needs the shop's internal item id, which it only gives a signed-in session. A card option, so the
// address can follow the shop without a release.
const HAZI_HINAM_SEARCH = "https://shop.hazi-hinam.co.il/searchResults/{query}";

// Yochananof opens a product only as a popup over a list that contains it. Its category page
// takes the search in the address and reopens the popup from it on a fresh load; ":r0:" is
// the React id of the first card in that list, which a barcode search makes the product.
// Should that stop opening the popup, the link still lands on a list with the product.
function yochananofUrl(sku) {
  const code = encodeURIComponent(sku);
  return `https://yochananof.co.il/category?search=${code}&openPopups=product-${code}%3B%3Ar0%3A`;
}

function safeUrl(url) {
  return typeof url === "string" && /^https?:\/\//i.test(url) ? url : null;
}

function storeLink(label, url) {
  const href = safeUrl(url);
  if (!href) return `<span class="store">${label}</span>`;
  return `<a class="store link" href="${esc(href)}" target="_blank" rel="noopener noreferrer"
    title="פתיחה באתר ${label}">${label} ↗</a>`;
}

// The line's own barcode, from Hatzi Hinam's price file; failing that, the matched one, a
// shop's barcode rather than its short code for produce, and only for a match we trust:
// an uncertain one is likely another pack, and its barcode would open the wrong product.
function barcode(r) {
  if (r.barcode) return r.barcode;
  const sku = r.yochananof?.sku;
  return sku && /^\d{8,}$/.test(sku) && (r.match === "matched" || r.match === "manual") ? sku : null;
}

function shortDate(iso) {
  if (!iso) return "";
  const [y, m, d] = iso.split("-");
  return `${d}/${m}/${y}`;
}

class BasketCompareCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._filter = "all";
    this._busy = null;
    this._message = null;
    this._lastState = null;
  }

  setConfig(config) {
    this._config = {
      entity: config?.entity || null,
      title: config?.title ?? "חצי חינם מול יוחננוף",
      show_unmatched: config?.show_unmatched ?? true,
      hazi_hinam_search_url: config?.hazi_hinam_search_url || HAZI_HINAM_SEARCH,
    };
    this._lastState = null;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    const state = this._stateObj();
    // hass is set on every state change in the house; draw only when ours changed.
    if (state !== this._lastState) {
      this._lastState = state;
      this._render();
    }
  }

  static getStubConfig() {
    return { title: "חצי חינם מול יוחננוף" };
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "entity", selector: { entity: { domain: "sensor", integration: "basket_compare" } } },
        { name: "title", selector: { text: {} } },
        { name: "show_unmatched", selector: { boolean: {} } },
        { name: "hazi_hinam_search_url", selector: { text: { type: "url" } } },
      ],
    };
  }

  getCardSize() {
    const items = this._stateObj()?.attributes?.items || [];
    return Math.max(4, 3 + Math.ceil(items.length * 0.7));
  }

  _stateObj() {
    if (!this._hass) return null;
    if (this._config.entity) return this._hass.states[this._config.entity] || null;
    return (
      Object.values(this._hass.states).find(
        (s) => s.entity_id.startsWith("sensor.") && s.attributes?.basket_compare
      ) || null
    );
  }

  _canSend() {
    return Boolean(this._hass?.services?.yochananof?.add_item);
  }

  _rows(attrs) {
    let rows = attrs.items || [];
    if (!this._config.show_unmatched) rows = rows.filter((r) => r.yochananof);
    switch (this._filter) {
      case "cheaper":
        return rows.filter((r) => r.counted && r.cheaper === "yochananof");
      case "deals":
        return rows.filter((r) => r.yochananof?.on_sale && r.match !== "ignored");
      case "unsure":
        return rows.filter((r) => ["uncertain", "none", "error"].includes(r.match));
      default:
        return rows;
    }
  }

  _count(attrs, key) {
    const saved = this._filter;
    this._filter = key;
    const n = this._rows(attrs).length;
    this._filter = saved;
    return n;
  }

  async _call(service, data, busyLabel, done) {
    this._busy = busyLabel;
    this._message = null;
    this._render();
    try {
      const result = await this._hass.callService("basket_compare", service, data, undefined, true, service === "send_to_yochananof");
      this._message = done(result?.response);
    } catch (err) {
      this._message = `שגיאה: ${err?.message || err}`;
    }
    this._busy = null;
    this._render();
  }

  _send() {
    const attrs = this._stateObj()?.attributes || {};
    const n = attrs.cheaper_at_yochananof_count || 0;
    // The Yochananof list adds to an existing line's quantity, so sending twice doubles it.
    if (!window.confirm(`להוסיף ${n} מוצרים לרשימה ביוחננוף? שליחה חוזרת תכפיל את הכמויות.`)) return;
    this._call(
      "send_to_yochananof",
      { which: "cheaper", entry_id: attrs.basket_compare_entry_id },
      "שולח…",
      (resp) => `נשלחו ${resp?.sent ?? n} מוצרים לרשימה ביוחננוף`
    );
  }

  _refresh() {
    const attrs = this._stateObj()?.attributes || {};
    this._call("refresh", { entry_id: attrs.basket_compare_entry_id }, "מרענן…", () => "המחירים עודכנו");
  }

  _render() {
    const root = this.shadowRoot;
    if (!root) return;
    const state = this._stateObj();
    const attrs = state?.attributes || {};
    let body;

    if (!this._hass) {
      body = "";
    } else if (!state) {
      body = `<div class="empty">לא נמצא חיישן השוואה של חצי חינם. האם האינטגרציה מוגדרת?</div>`;
    } else if (!attrs.items) {
      body = `<div class="empty">עדיין אין הזמנה. ברגע שיגיע מייל אישור מחצי חינם היא תופיע כאן.</div>`;
    } else {
      body = this._summary(attrs) + this._filters(attrs) + this._table(attrs) + this._footer(attrs);
    }

    root.innerHTML = `
      <style>${STYLE}</style>
      <ha-card>
        <div class="wrap" dir="rtl">
          <div class="head">
            <div class="title">${esc(this._config.title)}</div>
            ${this._subtitle(attrs)}
          </div>
          ${body}
        </div>
      </ha-card>`;

    root.querySelectorAll("[data-filter]").forEach((el) =>
      el.addEventListener("click", () => {
        this._filter = el.dataset.filter;
        this._render();
      })
    );
    root.querySelector("#send")?.addEventListener("click", () => this._send());
    root.querySelector("#refresh")?.addEventListener("click", () => this._refresh());
  }

  _subtitle(attrs) {
    if (!attrs.items) return "";
    const parts = [];
    if (attrs.order_number) parts.push(`הזמנה ${esc(attrs.order_number)}`);
    if (attrs.delivery_date) {
      const when = `${ltr(shortDate(attrs.delivery_date))} ${ltr(attrs.delivery_window || "")}`;
      parts.push(attrs.upcoming ? `אספקה ${when}` : `סופקה ${when}`);
    }
    return `<div class="sub">${parts.join(" · ")}</div>`;
  }

  _summary(attrs) {
    const saving = Number(attrs.split_saving || 0);
    const recommended = attrs.split_recommended;
    let banner;
    if (attrs.yochananof_error) {
      banner = `<div class="banner warn">לא הצלחנו לבדוק מחירים ביוחננוף: ${esc(attrs.yochananof_error)}</div>`;
    } else if (recommended) {
      banner = `<div class="banner good">כדאי לפצל: ${attrs.cheaper_at_yochananof_count} מוצרים זולים יותר ביוחננוף, חיסכון של ${money(saving)}</div>`;
    } else if (saving > 0) {
      banner = `<div class="banner">לא כדאי לפצל: החיסכון (${money(saving)}) נמוך מהסף של ${money(attrs.split_threshold)}</div>`;
    } else {
      banner = `<div class="banner">חצי חינם זולה יותר או שווה בכל מה שאפשר להשוות</div>`;
    }
    return `
      <div class="tiles">
        <div class="tile"><div class="label">חצי חינם</div><div class="value">${money(attrs.hazi_hinam_compared_total)}</div></div>
        <div class="tile"><div class="label">אותו סל ביוחננוף</div><div class="value">${money(attrs.yochananof_compared_total)}</div></div>
        <div class="tile"><div class="label">חיסכון בפיצול</div><div class="value ${saving > 0 ? "pos" : ""}">${money(saving)}</div></div>
      </div>
      <div class="note">הושוו ${attrs.compared_count} מתוך ${attrs.items_count} מוצרים${
        attrs.uncertain_count ? ` · ${attrs.uncertain_count} התאמות לבדיקה, לא נכללות בסיכום` : ""
      }. מחיר יוחננוף הוא מחיר ליחידה ואינו כולל מבצעי כמות.</div>
      ${banner}`;
  }

  _filters(attrs) {
    return `<div class="filters">${FILTERS.map(
      (f) =>
        `<button class="chip ${this._filter === f.key ? "on" : ""}" data-filter="${f.key}">${f.label} <span>${this._count(attrs, f.key)}</span></button>`
    ).join("")}</div>`;
  }

  _table(attrs) {
    const rows = this._rows(attrs);
    if (!rows.length) return `<div class="empty small">אין מוצרים בתצוגה הזו</div>`;
    return `<div class="rows">${rows.map((r) => this._row(r)).join("")}</div>`;
  }

  _row(r) {
    const p = r.yochananof;
    const img = p?.image_url
      ? `<img src="${esc(p.image_url)}" alt="" loading="lazy" referrerpolicy="no-referrer">`
      : `<div class="noimg"></div>`;
    const hhDeal = r.deal?.description
      ? ` <span class="badge">${esc(r.deal.description)}${r.deal.club_only ? " למועדון" : ""}</span>`
      : "";
    const hh = `${r.regular_price ? `<s>${money(r.regular_price)}</s> ` : ""}${money(r.price)}${hhDeal}`;

    let yo;
    if (r.comparable) {
      // Struck through only when this line actually costs less than the regular price: a
      // "2 for" deal on a line of one is a label, not a saving.
      const full = p.regular_price ? p.regular_price * r.quantity : null;
      const regular = full && full - r.yochananof_price > 0.005 ? `<s>${money(full)}</s> ` : "";
      const club = p.deal_loyalty_only ? " למועדון" : "";
      const badge = p.deal ? `${esc(p.deal)}${club}` : "מבצע";
      yo = `${regular}${money(r.yochananof_price)}${p.on_sale ? ` <span class="badge">${badge}</span>` : ""}${
        p.in_stock === false ? ` <span class="muted">(אזל)</span>` : ""
      }`;
    } else {
      yo = `<span class="muted">${esc(REASONS[r.reason] || "")}</span>`;
    }

    let diff = "";
    if (r.comparable && !r.counted) diff = `<div class="diff muted">?</div>`;
    else if (r.cheaper === "yochananof") diff = `<div class="diff pos">${ltr(`−₪${(-r.difference).toFixed(2)}`)}</div>`;
    else if (r.cheaper === "hazi_hinam") diff = `<div class="diff neg">${ltr(`+₪${r.difference.toFixed(2)}`)}</div>`;
    else if (r.cheaper === "same") diff = `<div class="diff">=</div>`;

    const label =
      r.reason === "price_gap" ? "כנראה גודל אריזה אחר: " : r.match === "uncertain" ? "התאמה לא ודאית: " : "הותאם ידנית: ";
    const matchNote =
      p && (r.match === "uncertain" || r.match === "manual")
        ? `<div class="match ${r.match}">${label}${esc(p.name)} · ${esc(p.sku)}</div>`
        : "";

    return `
      <div class="row ${r.counted && r.cheaper === "yochananof" ? "cheaper" : ""}">
        ${img}
        <div class="info">
          <div class="name">${esc(r.name)}</div>
          <div class="meta">${esc(r.manufacturer || "")}${r.manufacturer ? " · " : ""}${esc(qty(r))}</div>
          ${matchNote}
        </div>
        <div class="prices">
          ${storeLink("חצי חינם", this._haziHinamUrl(r))}<span class="val">${hh}</span>
          ${storeLink("יוחננוף", p?.sku ? yochananofUrl(p.sku) : null)}<span class="val">${yo}</span>
        </div>
        ${diff}
      </div>`;
  }

  _haziHinamUrl(r) {
    // כשל"פ and the like are on Hatzi Hinam's labels but make its own search miss.
    const query = barcode(r) || String(r.name || "").replace(/כשל"?פ/g, "").trim();
    return query ? this._config.hazi_hinam_search_url.replace("{query}", encodeURIComponent(query)) : null;
  }

  _footer(attrs) {
    const n = attrs.cheaper_at_yochananof_count || 0;
    const canSend = this._canSend();
    const sendTitle = canSend ? "" : "דורש את אינטגרציית יוחננוף";
    return `
      <div class="footer">
        <span class="msg">${esc(this._busy || this._message || "")}</span>
        <button id="refresh" class="btn" ${this._busy ? "disabled" : ""}>רענון</button>
        <button id="send" class="btn primary" title="${sendTitle}" ${!canSend || !n || this._busy ? "disabled" : ""}>
          שליחה ליוחננוף (${n})
        </button>
      </div>`;
  }
}

const STYLE = `
  .wrap { padding: 16px; }
  .head { margin-bottom: 12px; }
  .title { font-size: 1.25em; font-weight: 600; }
  .sub, .note, .meta, .muted, .store { color: var(--secondary-text-color); font-size: .85em; }
  .note { margin: 6px 0; }
  .tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
  .tile { background: var(--secondary-background-color); border-radius: 10px; padding: 8px 10px; }
  .tile .label { font-size: .8em; color: var(--secondary-text-color); }
  .tile .value { font-size: 1.2em; font-weight: 600; }
  .pos { color: var(--success-color, #2e7d32); }
  .neg { color: var(--error-color, #c62828); }
  .banner { border-radius: 10px; padding: 8px 10px; margin: 8px 0; background: var(--secondary-background-color); }
  .banner.good { background: rgba(46,125,50,.12); color: var(--success-color, #2e7d32); font-weight: 600; }
  .banner.warn { background: rgba(237,108,2,.12); color: var(--warning-color, #ed6c02); }
  .filters { display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0; }
  .chip { border: 1px solid var(--divider-color); background: none; color: var(--primary-text-color);
          border-radius: 16px; padding: 4px 10px; cursor: pointer; font: inherit; font-size: .85em; }
  .chip.on { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  .chip span { opacity: .7; }
  .rows { display: flex; flex-direction: column; }
  .row { display: grid; grid-template-columns: 40px 1fr minmax(200px, auto) 76px; gap: 10px; align-items: center;
         padding: 8px 4px; border-bottom: 1px solid var(--divider-color); }
  .row.cheaper { background: rgba(46,125,50,.06); }
  .row img, .noimg { width: 40px; height: 40px; object-fit: contain; border-radius: 6px; background: #fff; }
  .noimg { background: var(--secondary-background-color); }
  .name { font-weight: 500; }
  .match { font-size: .75em; margin-top: 2px; }
  .match.uncertain { color: var(--warning-color, #ed6c02); }
  .match.manual { color: var(--secondary-text-color); }
  .prices { display: grid; grid-template-columns: auto 1fr; gap: 0 8px; align-items: baseline; font-size: .9em; }
  .prices .store { white-space: nowrap; }
  a.store.link { color: var(--primary-color); text-decoration: none; }
  a.store.link:hover { text-decoration: underline; }
  .prices .val { text-align: left; white-space: nowrap; }
  s { color: var(--secondary-text-color); font-size: .85em; }
  .badge { background: var(--error-color, #c62828); color: #fff; border-radius: 6px; padding: 0 5px; font-size: .75em;
           display: inline-block; white-space: nowrap; }
  .diff { text-align: left; font-weight: 600; white-space: nowrap; }
  .footer { display: flex; gap: 8px; align-items: center; margin-top: 12px; }
  .msg { flex: 1; color: var(--secondary-text-color); font-size: .85em; }
  .btn { border: 1px solid var(--primary-color); color: var(--primary-color); background: none;
         border-radius: 8px; padding: 6px 12px; cursor: pointer; font: inherit; }
  .btn.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .btn:disabled { opacity: .45; cursor: default; }
  .empty { padding: 16px 0; color: var(--secondary-text-color); }
  .empty.small { padding: 8px 0; }
  @media (max-width: 560px) {
    .tiles { grid-template-columns: 1fr 1fr; }
    .tiles .tile:last-child { grid-column: span 2; }
    .row { grid-template-columns: 36px 1fr 68px; }
    .row .prices { grid-column: 2; grid-row: 2; min-width: 0; }
    .prices .val { white-space: normal; }
    .row .diff { grid-column: 3; grid-row: 1 / span 2; }
  }
`;

if (!customElements.get(CARD_TAG)) {
  customElements.define(CARD_TAG, BasketCompareCard);
}
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === CARD_TAG)) {
  window.customCards.push({
    type: CARD_TAG,
    name: "Basket Compare",
    description: "Your Hatzi Hinam order next to Yochananof's prices and deals.",
    preview: false,
  });
}
