"use strict";
/* Кухня — веб-приложение. Ванильный JS, без сборки. Данные — /api (FastAPI). */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
const MONTHS_NOM = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"];
const WD = ["вс", "пн", "вт", "ср", "чт", "пт", "сб"];
const MEAL_ORDER = ["Завтрак", "", "Днём", "Обед", "Перекус", "Ужин", "Десерт"];
const MEALS = ["", "Завтрак", "Обед", "Днём", "Перекус", "Ужин", "Десерт"];
const DEFROST = { fridge: "накануне в холодильник", room: "за 1–2 ч при комнатной", none: "сразу из морозилки" };
const NUTR = [["kcal", "Калории", "ккал"], ["p", "Белки", "г"], ["f", "Жиры", "г"], ["c", "Углеводы", "г"], ["fiber", "Клетчатка", "г"]];

const pd = s => new Date(s + "T00:00:00");
const iso = dt => dt.getFullYear() + "-" + String(dt.getMonth() + 1).padStart(2, "0") + "-" + String(dt.getDate()).padStart(2, "0");
const addDays = (s, n) => { const x = pd(s); x.setDate(x.getDate() + n); return iso(x); };
const today = () => iso(new Date());
const fmt = s => { const x = pd(s); return x.getDate() + " " + MONTHS[x.getMonth()]; };
const fmtDay = s => WD[pd(s).getDay()] + ", " + fmt(s);
// «25 г», «1.5 порц.», «2 бокала»
const eatenQty = (q, u) => `${q} ${u === "порц" ? "порц." : u === "бокал" ? (+q === 1 ? "бокал" : +q >= 5 ? "бокалов" : "бокала") : u}`;
const num = v => v == null || v === "" ? "" : isNaN(+v) ? String(v) : (Number.isInteger(+v) ? String(+v) : String(Math.round(+v * 10) / 10));

const S = { cats: [], icons: {}, stock: [], plan: [], recipes: [], shop: null, people: [], person: null,
  nutrDate: today(), homeCat: "Все", homeQ: "", bookQ: "", shopDays: 7 };

/* ---------------- сеть, тосты, диалоги ---------------- */
const seen = {};       // путь → последний ответ, который показан на экране
const ready = new Map(); // путь → ответ, уже полученный автообновлением
let writes = 0;        // счётчик изменений: ответ, запрошенный до изменения, показывать нельзя
async function api(method, path, body) {
  if (method === "GET" && ready.has(path)) {
    seen[path] = ready.get(path);
    return JSON.parse(seen[path]);
  }
  if (method !== "GET") writes++;
  let r;
  try {
    r = await fetch("/api" + path, {
      method, credentials: "same-origin", cache: "no-store",
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
  } finally { if (method !== "GET") writes++; }
  let data = null;
  try {
    const text = await r.text();
    data = JSON.parse(text);
    if (method === "GET" && r.ok) seen[path] = text;
  } catch (e) { /* пусто */ }
  if (!r.ok) {
    const msg = (data && (data.detail?.[0]?.msg || data.detail)) || ("Ошибка " + r.status);
    toast(typeof msg === "string" ? msg : "Ошибка запроса");
    throw new Error(msg);
  }
  return data;
}

let toastTimer;
function toast(msg, undo) {
  const t = $("#toast");
  t.innerHTML = `<span>${esc(msg)}</span>` + (undo ? `<button type="button">Отменить</button>` : "");
  if (undo) $("button", t).onclick = async () => { t.classList.remove("on"); await undo(); };
  t.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("on"), undo ? 7000 : 3500);
}

/** Диалог-форма. html — содержимое; resolve(FormData | null). */
function dialog(html, { ok = "Сохранить", extra = "", cancel = true } = {}) {
  const dlg = $("#dlg"), form = $("#dlg-form");
  // шапка и кнопки всегда видны, прокручивается только середина
  const m = html.match(/^\s*(<h3[\s\S]*?<\/h3>)/);
  form.innerHTML = `<div class="dlg-head">${m ? m[1] : ""}</div><div class="dlg-body">${m ? html.slice(m[0].length) : html}</div>
    <div class="acts">${extra}${cancel ? `<button class="btn" value="cancel" formnovalidate>Отмена</button>` : ""}
    <button class="btn pri" value="ok">${esc(ok)}</button></div>`;
  return new Promise(res => {
    dlg.onclose = () => res(dlg.returnValue === "ok" ? new FormData(form) : (dlg.returnValue || null));
    dlg.returnValue = "";
    dlg.showModal();
    const first = $("input:not([type=hidden]),select", form);
    if (first && matchMedia("(hover:hover)").matches) first.focus();
  });
}

async function undoEvent(id, after) {
  await api("POST", `/events/${id}/undo`);
  toast("Отменено");
  await after();
}

/* ---------------- вкладки ---------------- */
const LOADERS = { home: loadHome, plan: loadPlan, book: loadBook, shop: loadShop, bar: loadBar, fest: loadFest, nutr: loadNutr, dogs: loadDogs };
function openTab(name) {
  if (!LOADERS[name]) name = "home";
  $$("nav button").forEach(b => b.classList.toggle("on", b.dataset.tab === name));
  $$("main section").forEach(s => s.classList.toggle("on", s.id === name));
  if (location.hash.slice(1) !== name) history.replaceState(null, "", "#" + name);
  LOADERS[name]();
}
$$("nav button").forEach(b => b.onclick = () => openTab(b.dataset.tab));
window.addEventListener("hashchange", () => openTab(location.hash.slice(1)));

/* ================= ДОМА ================= */
async function loadHome() {
  const [cats, stock] = await Promise.all([api("GET", "/categories"), api("GET", "/stock")]);
  S.cats = cats; S.icons = Object.fromEntries(cats); S.stock = (stock.items ?? stock).filter(i => !i.dog_food);   // корм собак — на своей вкладке
  renderHome();
}

function stepFor(i) {
  if (i.unit === "г" || i.unit === "мл") return (+i.qty >= 200 ? 50 : 10);
  return 1;
}

function renderHome() {
  const el = $("#home");
  const catOf = i => S.icons[i.cat] ? i.cat : "Прочее";
  const used = new Set(S.stock.map(catOf));
  const chips = ["Все", ...S.cats.map(c => c[0]).filter(c => used.has(c))];
  const q = S.homeQ.trim().toLowerCase();
  const items = S.stock.filter(i => (S.homeCat === "Все" || catOf(i) === S.homeCat) && (!q || i.name.toLowerCase().includes(q)));
  const groups = {};
  items.forEach(i => (groups[catOf(i)] ||= []).push(i));
  const checkN = S.stock.filter(i => i.conf === "check").length;
  const soonN = S.stock.filter(i => i.spoils_soon).length;
  const missN = S.stock.filter(i => i.missing).length;
  $("#c-home").textContent = S.stock.filter(i => !i.missing).length || "";
  el.innerHTML = `
    <div class="toolbar">
      <input type="search" id="hq" placeholder="Найти продукт…" value="${esc(S.homeQ)}" aria-label="Поиск продукта">
      <button class="btn pri" id="add-prod">＋ Продукт</button>
      <div class="chips">${chips.map(c => `<button class="chip ${c === S.homeCat ? "on" : ""}" data-c="${esc(c)}">${S.icons[c] || ""} ${esc(c)}</button>`).join("")}</div>
    </div>
    ${checkN || soonN || missN ? `<p class="note" style="margin:0 0 10px">${soonN ? `⏳ Скоро испортится: ${soonN}. ` : ""}${missN ? `🛒 Нет дома, но нужно для плана: ${missN}. ` : ""}${checkN ? `🔎 Проверить: ${checkN} — количество может быть неточным.` : ""}</p>` : ""}
    ${items.length ? `<div class="grid">${S.cats.map(c => c[0]).filter(c => groups[c]).map(c => {
      const all = groups[c].sort((a, b) => a.name.localeCompare(b.name, "ru"));
      // второстепенные — под «Ещё N»; при поиске, «нет дома» и «скоро испортится» — всегда на виду
      const minor = !q ? all.filter(i => i.minor && !i.missing && !i.spoils_soon) : [];
      const main = all.filter(i => !minor.includes(i)), open = minorOpen().has(c);
      return `<div class="card"><h3>${S.icons[c] || "📦"} ${esc(c)} <small>${all.length}</small></h3>
      ${main.map(rowHtml).join("")}
      ${minor.length ? `<button class="minor-tg" data-mc="${esc(c)}" aria-expanded="${open}">${open ? "▾ Свернуть" : "▸ Ещё " + minor.length}</button>
        ${open ? `<div class="minor-rows">${minor.map(rowHtml).join("")}</div>` : ""}` : ""}</div>`;
    }).join("")}</div>`
      : `<div class="empty">${S.stock.length ? "Ничего не нашлось" : "Запасов пока нет. Добавь продукт или запиши покупку."}</div>`}`;
  const hq = $("#hq", el);
  hq.oninput = () => { S.homeQ = hq.value; renderHome(); const n = $("#hq"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
  $$(".chip", el).forEach(b => b.onclick = () => { S.homeCat = b.dataset.c; renderHome(); });
  $("#add-prod", el).onclick = addProduct;
  $$("[data-mc]", el).forEach(b => b.onclick = () => {
    const s = minorOpen(); s.has(b.dataset.mc) ? s.delete(b.dataset.mc) : s.add(b.dataset.mc);
    localStorage.setItem("minorOpen", JSON.stringify([...s])); renderHome();
  });
  $$("[data-act]", el).forEach(b => b.onclick = () => stockAction(b.dataset.act, b.dataset.n));
}

// какие категории с раскрытым «Ещё N» — запоминается на этом устройстве
function minorOpen() { try { return new Set(JSON.parse(localStorage.getItem("minorOpen") || "[]")); } catch { return new Set(); } }

function rowHtml(i) {
  let tags = "";
  if (i.spoils_soon) tags += `<span class="tag soon">${i.spoils_on ? "до " + esc(fmt(i.spoils_on)) : "скоро испортится"}</span>`;
  else if (i.spoils_on) tags += `<span class="tag">годен до ${esc(fmt(i.spoils_on))}</span>`;
  if (i.missing) tags += `<span class="tag out">нет дома · нужно для плана: ${esc(i.needed_for[0].dish)}, ${esc(fmt(i.needed_for[0].date))}${i.needed_for.length > 1 ? ` и ещё ${i.needed_for.length - 1}` : ""}</span>`;
  if (i.conf === "check") tags += `<span class="tag check">проверить</span>`;
  if (i.low) tags += `<span class="tag soon">заканчивается</span>`;
  if (i.frozen) tags += `<span class="tag frz" title="В морозилке">❄️${i.frozen === "part" ? " " + esc(num(i.frozen_qty)) + " " + esc(i.unit) : ""}</span>`;
  const n = esc(i.name);
  const ctl = i.presence
    ? `<span class="q">${+i.qty > 0 ? "есть" : "нет"}</span>`
    : `<button class="btn icon sm" data-act="minus" data-n="${n}" aria-label="Меньше">−</button>
       <span class="q">${esc(num(i.qty))} ${esc(i.unit)}</span>
       <button class="btn icon sm" data-act="plus" data-n="${n}" aria-label="Больше">＋</button>`;
  const fz = i.frozen === "all";
  const frzBtn = i.missing || i.non_food ? "" : `<button class="btn icon sm ghost frz-btn ${fz ? "on" : ""}" data-act="${fz ? "defrost" : "freeze"}" data-n="${n}"
      aria-label="${fz ? "Разморозить" : "Заморозить"}" title="${fz ? "Разморозить" : "Заморозить"}">❄️</button>`;
  return `<div class="row ${i.missing ? "gone" : ""}"><div class="nm">${n}${tags}</div>
    <div class="qty-ctl">${ctl}${frzBtn}<button class="btn icon sm ghost" data-act="more" data-n="${n}" aria-label="Действия">⋯</button></div></div>`;
}

async function stockAction(act, name) {
  const i = S.stock.find(x => x.name === name);
  if (!i) return;
  if (act === "freeze" || act === "defrost") {
    const r = await api("POST", "/stock/freeze", { product: name, frozen: act === "freeze" });
    await loadHome();
    toast(act === "freeze" ? `❄️ ${name}: в морозилке` : `${name}: разморожено`, () => undoEvent(r.event_id, loadHome));
    return;
  }
  if (act === "plus" || act === "minus") {
    const delta = (act === "plus" ? 1 : -1) * stepFor(i);
    const r = await api("POST", "/stock/adjust", { product: name, delta: Math.max(delta, -(+i.qty)) });
    i.qty = r.qty; renderHome();
    toast(`${name}: ${num(r.qty)} ${r.unit}`, () => undoEvent(r.event_id, loadHome));
    return;
  }
  const res = await dialog(`<h3>${esc(name)}</h3>
    <p class="note">Сейчас: ${i.presence ? (+i.qty > 0 ? "есть" : "нет") : esc(num(i.qty) + " " + i.unit)}${i.conf === "check" ? " · надо проверить" : ""}</p>
    <div class="form">
      <label class="full">Сколько есть на самом деле (${esc(i.unit)})<input name="qty" type="number" step="any" min="0" inputmode="decimal" value="${esc(num(i.qty))}"></label>
      <label class="full" style="flex-direction:row;align-items:center;gap:10px;color:var(--ink)"><input type="checkbox" name="soon" ${i.spoils_soon ? "checked" : ""}> Скоро испортится</label>
      <label class="full" style="flex-direction:row;align-items:center;gap:10px;color:var(--ink)"><input type="checkbox" name="minor" ${i.minor ? "checked" : ""}> Второстепенный — прятать под «Ещё» в категории</label>
      <label class="full" style="flex-direction:row;align-items:center;gap:10px;color:var(--ink)"><input type="checkbox" name="staple" ${i.staple ? "checked" : ""}> 🔁 Базовый — расходуем без рецептов (закончился → в «Покупки»)</label>
      ${i.staple ? `<label class="full">Хватает примерно на, дней (потом спросим «Ещё есть?»)<input name="lasts" type="number" min="1" max="365" inputmode="numeric" value="${esc(i.lasts_days || "")}" placeholder="по умолчанию"></label>` : ""}
      ${i.presence ? "" : `<label>❄️ Из них в морозилке (${esc(i.unit)})<input name="frozen" type="number" step="any" min="0" inputmode="decimal" value="${esc(num(i.frozen_qty || 0))}"></label>`}
      ${i.cat === "Хлеб" ? `<label class="full">Сколько дней хранится после покупки<input name="shelf" type="number" min="1" max="60" inputmode="numeric" value="${esc(i.shelf_days || "")}"></label>` : ""}
      <label class="full">Категория<select name="category">${S.cats.map(c => `<option ${c[0] === i.cat ? "selected" : ""}>${esc(c[0])}</option>`).join("")}</select></label>
      <label${i.presence ? ` class="full"` : ""}>Как размораживать<select name="defrost">
        <option value="">по умолчанию${i.defrost ? " (" + esc(i.defrost_days ? `в холодильник за ${i.defrost_days} дня` : DEFROST[i.defrost]) + ")" : ""}</option>
        ${Object.entries(DEFROST).map(([k, t]) => `<option value="${k}">${esc(t)}</option>`).join("")}</select></label>
      ${i.presence ? `<label class="full" style="flex-direction:row;align-items:center;gap:10px;color:var(--ink)"><input type="checkbox" name="frozenall" ${i.frozen ? "checked" : ""}> ❄️ В морозилке</label>` : ""}
      <p class="note full">${i.staple ? "🔁 Базовый: «Закончилось» / «Заканчивается» сами ставят его в «Покупки»." : "«Закончилось» / «Заканчивается» только меняют остаток — в «Покупки» не добавляют. Нужно купить — «＋ В покупки»."}</p>
    </div>`, {
    extra: `<button class="btn" value="out">Закончилось</button>${i.low ? "" : `<button class="btn" value="low">Заканчивается</button>`}<button class="btn" value="shop">＋ В покупки</button><button class="btn" value="waste">Выбросили</button>`,
  });
  if (!res || res === "cancel") return;
  let r;
  if (res === "out") r = await api("POST", "/products/out", { product: name });
  else if (res === "shop") { await api("POST", "/shopping/extra", { name }); toast(`${name}: добавлено в «Покупки»`); counters().catch(() => {}); }
  else if (res === "low") { await api("POST", "/products/low", { product: name, value: true });
    toast(i.staple ? `${name}: заканчивается — добавлено в «Покупки»` : `${name}: отмечено «заканчивается». Купить — «＋ В покупки»`); }
  else if (res === "waste") r = await api("POST", "/stock/adjust", { product: name, delta: -(+i.qty), kind: "waste", reason: "выбросили" });
  else {
    const soon = res.get("soon") === "on";
    if (soon !== !!i.spoils_soon) await api("POST", "/stock/spoils", { product: name, value: soon });
    const staple = res.get("staple") === "on", lasts = res.get("lasts");
    if (staple !== !!i.staple || (staple && lasts && +lasts !== +i.lasts_days))
      await api("POST", "/products/staple", { product: name, staple, lasts_days: lasts ? +lasts : null });
    const minor = res.get("minor") === "on";
    if (minor !== !!i.minor) await api("POST", "/products/minor", { product: name, minor });
    const q = res.get("qty");
    if (q !== "" && (+q !== +i.qty || i.conf === "check")) r = await api("POST", "/stock/adjust", { product: name, qty: +q, reason: "поправлено вручную" });
    if (res.get("shelf") && +res.get("shelf") !== +i.shelf_days) await api("POST", "/products/shelf", { product: name, days: +res.get("shelf") });
    if (res.get("defrost")) await api("POST", "/products/defrost", { product: name, mode: res.get("defrost"), days: 1 });
    if (res.get("category") && res.get("category") !== i.cat) await api("POST", "/products/category", { product: name, category: res.get("category") });
    const total = q !== "" ? +q : +i.qty;
    let want = i.presence ? (res.get("frozenall") === "on" ? total : 0) : Math.min(+(res.get("frozen") || 0), total);
    const have = Math.min(+(i.frozen_qty || 0), total);
    if (Math.abs(want - have) > 1e-9) {
      r = await api("POST", "/stock/freeze", { product: name, qty: Math.abs(want - have), frozen: want > have });
      r.qty = r.qty;
    }
  }
  await loadHome();
  if (r) toast(`${name}: ${num(r.qty)} ${r.unit}`, () => undoEvent(r.event_id, loadHome));
}

async function addProduct() {
  if (!S.cats.length) S.cats = await api("GET", "/categories");
  const res = await dialog(`<h3>Новый продукт</h3><div class="form">
    <label class="full">Название<input name="name" required autocomplete="off"></label>
    <label class="full">Категория<select name="category">${S.cats.map(c => `<option ${c[0] === "Прочее" ? "selected" : ""}>${esc(c[0])}</option>`).join("")}</select></label>
    <label>Количество<input name="qty" type="number" step="any" min="0" inputmode="decimal"></label>
    <label>Единица<select name="unit"><option>г</option><option>мл</option><option selected>шт</option><option>пачка</option><option>банка</option></select></label>
    <label class="full">Годен до (если важно)<input name="expires" type="date"></label></div>`, { ok: "Добавить" });
  if (!res || typeof res === "string") return;
  await api("POST", "/products", { name: res.get("name"), category: res.get("category"),
    qty: res.get("qty") === "" ? null : +res.get("qty"), unit: res.get("unit"), expires: res.get("expires") || null });
  toast("Добавлено");
  loadHome();
}

/* ================= ПЛАН ================= */
async function loadPlan() {
  const [plan, recipes] = await Promise.all([api("GET", "/plan?days_back=7&days_ahead=60"), api("GET", "/recipes")]);
  S.plan = plan; S.recipes = recipes;
  renderPlan();
}

function renderPlan() {
  const t = today();
  const el = $("#plan");
  // день, когда достать из морозилки; если он уже прошёл, а блюдо впереди — напоминаем сегодня
  const reminders = S.plan.filter(p => p.status === "planned" && p.date > t).flatMap(p => (p.defrost || [])
    .filter(x => x.mode === "fridge").map(x => ({ ...x, dish: p.recipe, date: p.date, day: x.take_out < t ? t : x.take_out })));
  const reminderDays = reminders.map(x => x.day);
  const days = [...new Set([...S.plan.map(p => p.date), t, ...reminderDays])].sort()
    .filter(d => d >= t || S.plan.some(p => p.date === d));
  const upcoming = S.plan.filter(p => p.status === "planned" && p.date >= t).length;
  $("#c-plan").textContent = upcoming || "";
  const dates = S.plan.map(p => p.date).sort();
  $("#sub").textContent = dates.length ? `План на ${fmt(dates[0])} – ${fmt(dates[dates.length - 1])}` : "Запасы, план, покупки и питание";
  el.innerHTML = `<div class="toolbar"><button class="btn pri" id="plan-add">＋ Блюдо в план</button>
      <span class="note">Зелёным — есть дома, оранжевым — купить.</span></div>
    <div class="days">${days.map(day => {
      const meals = S.plan.filter(p => p.date === day).sort((a, b) => MEAL_ORDER.indexOf(a.meal || "") - MEAL_ORDER.indexOf(b.meal || ""));
      const due = reminders.filter(x => x.day === day);
      const remind = [...new Set(due.map(x => x.date))].sort().map(date => `<div class="defrost">❄️ <b>${date === addDays(day, 1) ? "На завтра" : date === addDays(day, 2) ? "На послезавтра" : "На " + esc(fmt(date))}: достать из морозилки</b> и переложить в холодильник —
        ${due.filter(x => x.date === date).map(x => esc(x.name) + (x.qty ? " " + esc(num(x.qty)) + " " + esc(x.unit) : "") + ` <span class="note">(к «${esc(x.dish)}»)</span>`).join(", ")}</div>`).join("");
      return `<div class="card day ${day === t ? "today" : ""}"><div><span class="date">${esc(fmtDay(day))}</span><span class="wd">${day === t ? "сегодня" : ""}</span></div>
        ${remind}
        ${meals.length ? meals.map(m => mealHtml(m, t)).join("") : `<div class="note" style="margin-top:8px">Пока ничего не запланировано</div>`}</div>`;
    }).join("")}</div>`;
  $("#plan-add", el).onclick = () => addToPlan();
  $$("[data-pa]", el).forEach(b => b.onclick = () => planAction(b.dataset.pa, +b.dataset.id));
}

function mealHtml(m, t) {
  const missed = m.status === "planned" && m.date < t;
  const cls = m.status === "cooked" ? "cooked" : m.status === "skipped" ? "skipped" : missed ? "missed" : "";
  const status = m.status === "cooked" ? "✓ Приготовили" : m.status === "skipped" ? "Пропустили" : missed ? "Пропустили? Перенесём на другой день" : "";
  const ings = m.ingredients || [];
  const acts = m.status === "cooked"
    ? (m.event_id ? `<button class="btn sm" data-pa="uncook" data-id="${m.plan_id}">Отменить готовку</button>` : "")
    : m.status === "skipped"
      ? `<button class="btn sm" data-pa="unskip" data-id="${m.plan_id}">Вернуть</button><button class="btn sm" data-pa="move" data-id="${m.plan_id}">Перенести</button>`
      : `<button class="btn sm ok" data-pa="cook" data-id="${m.plan_id}">Приготовили</button>
         ${missed ? `<button class="btn sm" data-pa="skip" data-id="${m.plan_id}">Пропустили</button>` : ""}
         <button class="btn sm" data-pa="move" data-id="${m.plan_id}">Перенести</button>
         <button class="btn sm ghost" data-pa="del" data-id="${m.plan_id}" aria-label="Убрать из плана">Убрать</button>`;
  return `<div class="meal ${cls}">
    ${status ? `<div class="status">${status}</div>` : ""}
    ${m.meal ? `<div class="mt">${esc(m.meal)}</div>` : ""}
    <div class="dn">${esc(m.recipe)} <span class="note">· ${esc(num(m.servings))} порц.</span></div>
    ${ings.length ? `<details><summary class="note">Ингредиенты (${ings.length})</summary><ul>${ings.map(i =>
      `<li class="${i.buy ? "buy" : i.have ? "have" : ""}">${esc(i.name)}${i.qty ? " — " + esc(i.qty) + " " + esc(i.unit || "") : ""}${i.buy ? " 🛒" : ""}</li>`).join("")}</ul></details>` : ""}
    ${m.note ? `<div class="note">${esc(m.note)}</div>` : ""}
    ${defrostHtml(m)}
    ${m.steps?.length ? `<details><summary class="note">Как готовить</summary><ol class="steps">${m.defrost?.length ? `<li class="defrost-step"><b>Разморозка.</b> ${defrostText(m.defrost)}</li>` : ""}${m.steps.map(x => `<li>${esc(x)}</li>`).join("")}</ol></details>` : ""}
    <div class="acts" style="margin-top:8px">${acts}</div></div>`;
}

const defrostText = list => list.map(x => `${esc(x.name)}${x.qty ? " " + esc(num(x.qty)) + " " + esc(x.unit) : ""} — ${esc(x.how)}`).join("; ");
const defrostHtml = m => m.defrost?.length ? `<div class="defrost">❄️ <b>Разморозить:</b> ${defrostText(m.defrost)}</div>` : "";

async function planAction(act, id) {
  const m = S.plan.find(p => p.plan_id === id);
  if (act === "cook") return cookDialog(m);
  if (act === "uncook") { await undoEvent(m.event_id, loadPlan); return; }
  if (act === "skip" || act === "unskip") {
    await api("POST", `/plan/${id}/skip`, { skipped: act === "skip" });
    await loadPlan();
    if (act === "skip") toast("Отмечено как пропущенное", async () => { await api("POST", `/plan/${id}/skip`, { skipped: false }); loadPlan(); });
    return;
  }
  if (act === "move") {
    const res = await dialog(`<h3>Перенести «${esc(m.recipe)}»</h3><div class="form">
      <label class="full">На дату<input type="date" name="date" required value="${esc(m.date < today() ? today() : addDays(m.date, 1))}"></label></div>`, { ok: "Перенести" });
    if (!res || typeof res === "string") return;
    const old = m.date;
    await api("POST", `/plan/${id}/move`, { date: res.get("date") });
    await loadPlan();
    toast(`Перенесено на ${fmtDay(res.get("date"))}`, async () => { await api("POST", `/plan/${id}/move`, { date: old }); loadPlan(); });
    return;
  }
  if (act === "del") {
    await api("DELETE", `/plan/${id}`);
    await loadPlan();
    toast("Убрано из плана", async () => { await api("POST", "/plan", { date: m.date, recipe: m.recipe, servings: m.servings, meal: m.meal || null }); loadPlan(); });
  }
}

async function cookDialog(m) {
  if (!S.people.length) S.people = await api("GET", "/people");
  const deduct = (await api("GET", "/settings")).stock_deduction !== false;
  const per = S.people.length ? Math.round(m.servings / S.people.length * 10) / 10 : 0;
  const res = await dialog(`<h3>Приготовили «${esc(m.recipe)}»</h3>
    <p class="note">${deduct ? "Продукты спишутся из запасов, а КБЖУ запишется в питание." : "КБЖУ запишется в питание. Списание продуктов сейчас выключено, запасы не изменятся."} Всё можно отменить.</p>
    <div class="form">${S.people.map(p => `<label>${esc(p.name)} съел(а), порций<input type="number" name="p${p.id}" step="0.5" min="0" inputmode="decimal" value="${per}"></label>`).join("")}
    <label class="full">Всего приготовили порций<input type="number" name="servings" step="0.5" min="0.5" inputmode="decimal" value="${esc(num(m.servings))}"></label></div>`, { ok: "Приготовили" });
  if (!res || typeof res === "string") return;
  const split = {};
  S.people.forEach(p => { split[p.id] = +(res.get("p" + p.id) || 0); });
  const r = await api("POST", `/plan/${m.plan_id}/cook`, { split, servings: +res.get("servings") || null });
  await loadPlan();
  const nd = r.not_deducted?.length ? ` · не списано: ${r.not_deducted.length}` : "";
  toast(r.stock_deduction ? `Приготовлено. Списано: ${r.deducted.length}${nd}` : "Приготовлено. Запасы не менялись", () => undoEvent(r.event_id, loadPlan));
}

async function addToPlan(recipe) {
  if (!S.recipes.length) S.recipes = await api("GET", "/recipes");
  const res = await dialog(`<h3>Блюдо в план</h3><div class="form">
    <label class="full">Блюдо<select name="recipe" required>${S.recipes.map(r => `<option ${r.name === recipe ? "selected" : ""}>${esc(r.name)}</option>`).join("")}</select></label>
    <label>Дата<input type="date" name="date" required value="${today()}"></label>
    <label>Приём пищи<select name="meal">${MEALS.map(x => `<option value="${esc(x)}">${esc(x || "—")}</option>`).join("")}</select></label>
    <label class="full">Порций (пусто — как в рецепте)<input type="number" name="servings" step="0.5" min="0.5" inputmode="decimal"></label></div>`, { ok: "Добавить" });
  if (!res || typeof res === "string") return;
  await api("POST", "/plan", { date: res.get("date"), recipe: res.get("recipe"), meal: res.get("meal") || null,
    servings: res.get("servings") ? +res.get("servings") : null });
  toast("Добавлено в план на " + fmtDay(res.get("date")));
  openTab("plan");
}

/* ================= МЕНЮ ================= */
async function loadBook() {
  [S.recipes, S.queue] = await Promise.all([api("GET", "/recipes"), api("GET", "/queue")]);
  renderBook();
}

function queueHtml() {
  const q = S.queue;
  return `<div class="card queue"><h3>🗒 Очередь <small>${q.length || ""}</small></h3>
    ${q.length ? `<ol>${q.map((x, n) => `<li><div class="nm">${n + 1}. ${esc(x.recipe)}</div><div class="acts">
        <button class="btn icon sm" data-q="up" data-id="${x.item_id}" ${n ? "" : "disabled"} aria-label="Выше: ${esc(x.recipe)}">↑</button>
        <button class="btn icon sm" data-q="down" data-id="${x.item_id}" ${n < q.length - 1 ? "" : "disabled"} aria-label="Ниже: ${esc(x.recipe)}">↓</button>
        <button class="btn sm" data-q="plan" data-id="${x.item_id}">📅 В план</button>
        <button class="btn icon sm ghost" data-q="del" data-id="${x.item_id}" aria-label="Убрать из очереди: ${esc(x.recipe)}">✕</button></div></li>`).join("")}</ol>
      <button class="btn sm ghost" data-q="clear">Очистить всё</button>`
    : `<div class="note">Блюда по порядку, без дат. Добавь кнопкой «＋ В очередь» у рецепта.</div>`}</div>`;
}

async function queueAction(act, id) {
  const n = S.queue.findIndex(x => x.item_id === id), x = S.queue[n];
  if (act === "clear") {
    const res = await dialog(`<h3>Очистить очередь?</h3><p class="note">Из очереди уйдут все блюда: ${S.queue.length}. Рецепты и план останутся.</p>`, { ok: "Очистить" });
    if (!(res instanceof FormData)) return;
    await api("DELETE", "/queue");
    toast("Очередь очищена");
  } else if (act === "up" || act === "down") {
    await api("POST", `/queue/${id}/move`, { position: n + 1 + (act === "up" ? -1 : 1) });
  } else if (act === "del") {
    await api("DELETE", `/queue/${id}`);
    toast(`Убрано из очереди: ${x.recipe}`, async () => {
      await api("POST", "/queue", { recipe_id: x.recipe_id, position: n + 1 }); await loadBook(); });
  } else if (act === "plan") {
    const res = await dialog(`<h3>${esc(x.recipe)}</h3><div class="form">
      <label class="full">На какую дату<input type="date" name="date" required value="${today()}"></label></div>`, { ok: "В план" });
    if (!(res instanceof FormData)) return;
    await api("POST", `/queue/${id}/plan`, { date: res.get("date") });
    toast("Добавлено в план на " + fmtDay(res.get("date")));
  }
  await loadBook();
}

async function addToQueue(id) {
  const r = S.recipes.find(x => x.id === id);
  await api("POST", "/queue", { recipe_id: id });
  await loadBook();
  toast(`В очереди: ${r.name}`);
}

const timesWord = n => n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14) ? "раза" : "раз";

function renderBook() {
  const el = $("#book");
  const q = S.bookQ.trim().toLowerCase();
  $("#c-book").textContent = S.recipes.length || "";
  const list = S.recipes.filter(r => !q || r.name.toLowerCase().includes(q) || r.ingredients.some(i => i.name.toLowerCase().includes(q)));
  const ing = arr => `<ul>${arr.map(i => `<li>${esc(i.name)}${i.qty ? " — " + esc(i.qty) + " " + esc(i.unit || "") : ""}</li>`).join("")}</ul>`;
  const SECT = { sauce: "Соус и маринад", side: "К подаче" };
  el.innerHTML = `<div class="toolbar"><input type="search" id="bq" placeholder="Найти блюдо или ингредиент…" value="${esc(S.bookQ)}" aria-label="Поиск блюда"></div>
    ${queueHtml()}
    ${list.length ? `<div class="grid">${list.map(r => {
      const main = r.ingredients.filter(i => i.section === "main"), n = r.per_portion || {};
      const meta = [r.type, r.time && "⏱ " + r.time, r.portions && "🍽 " + r.portions + " порц."].filter(Boolean);
      const cooked = r.times_cooked
        ? `<span class="tag ok" style="margin-left:0">✓ Приготовлено: ${r.times_cooked} ${timesWord(r.times_cooked)}</span> последний раз ${esc(fmt(r.last_cooked))}`
        : "Ещё не готовили";
      return `<div class="card recipe"><h3>${esc(r.name)}</h3>
        <div class="note">${meta.map(esc).join(" · ")}</div>
        <div class="note" style="margin-top:4px">${cooked}</div>
        ${n.kcal != null ? `<div class="note" style="margin-top:4px">На порцию: ${num(n.kcal)} ккал · Б ${num(n.p)} · Ж ${num(n.f)} · У ${num(n.c)}${n.fiber != null ? " · клетчатка " + num(n.fiber) + " г" : ""}</div>` : ""}
        <details><summary>Ингредиенты</summary>${ing(main)}${Object.entries(SECT).map(([k, t]) => {
          const a = r.ingredients.filter(i => i.section === k); return a.length ? `<div class="mt">${t}</div>${ing(a)}` : ""; }).join("")}</details>
        ${r.steps?.length ? `<details><summary>Как готовить</summary><ol>${r.steps.map(s => `<li>${esc(s)}</li>`).join("")}</ol></details>` : ""}
        <div class="acts" style="margin-top:10px"><button class="btn sm" data-plan="${esc(r.name)}">📅 В план</button>
          ${S.queue.some(x => x.recipe_id === r.id) ? `<button class="btn sm" disabled>✓ В очереди</button>` : `<button class="btn sm" data-enq="${r.id}">＋ В очередь</button>`}</div></div>`;
    }).join("")}</div>` : `<div class="empty">Ничего не нашлось</div>`}`;
  const bq = $("#bq", el);
  bq.oninput = () => { S.bookQ = bq.value; renderBook(); const n = $("#bq"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
  $$("[data-plan]", el).forEach(b => b.onclick = () => addToPlan(b.dataset.plan));
  $$("[data-enq]", el).forEach(b => b.onclick = () => addToQueue(+b.dataset.enq));
  $$("[data-q]", el).forEach(b => b.onclick = () => queueAction(b.dataset.q, +b.dataset.id));
}

/* ================= ПОКУПКИ ================= */
async function loadShop() {
  S.shop = await api("GET", `/shopping?days=${S.shopDays}`);
  renderShop();
}

function renderShop() {
  const el = $("#shop"), sh = S.shop;
  const items = sh.items.map(i => ({ ...i, key: "i:" + i.name })).concat(sh.extra.map(x => ({ ...x, key: "x:" + x.id, extra: true })));
  const todo = items;
  $("#c-shop").textContent = todo.length || "";
  const amount = i => i.qty != null && i.qty !== "" ? `${esc(num(i.qty))} ${esc(i.unit || "")}` : (i.need ? esc(i.need) : "");
  const isStaple = i => !i.extra && !i.for?.length && i.note;
  const groups = [["🔁 Закончилось / заканчивается", todo.filter(isStaple)],
    ["🍳 Для блюд из плана", todo.filter(i => !i.extra && !isStaple(i))], ["✍️ Добавлено вручную", todo.filter(i => i.extra)]]
    .filter(([, arr]) => arr.length);
  const li = i => `<li><label><input type="checkbox" data-k="${esc(i.key)}" data-n="${esc(i.name)}" aria-label="Куплено: ${esc(i.name)}">
      <div style="flex:1;min-width:0"><div class="nm"><b>${esc(i.name)}</b>${amount(i) ? ` <span class="q">— ${amount(i)}</span>` : ""}${i.note ? ` <span class="tag out">${esc(i.note)}</span>` : ""}</div>
      ${i.for?.length ? `<div class="for">${i.for.map(f => esc(fmt(f.slice(0, 10)) + " · " + f.slice(11))).join("; ")}</div>` : i.extra ? `<div class="for">добавлено вручную</div>` : ""}</div></label>
      ${i.extra ? `<button class="btn icon sm ghost" data-del="${i.id}" aria-label="Удалить">✕</button>` : ""}</li>`;
  el.innerHTML = `<div class="toolbar"><div class="chips" style="width:auto">${[3, 7, 14].map(d => `<button class="chip ${d === S.shopDays ? "on" : ""}" data-d="${d}">на ${d} дн.</button>`).join("")}</div>
      <span class="note">${esc(fmt(sh.from))} – ${esc(fmt(sh.to))}</span></div>
    <form id="extra-form" class="toolbar" autocomplete="off"><input name="name" placeholder="＋ В покупки: что купить…" required style="flex:1;min-width:160px" aria-label="Что купить">
      <input name="qty" placeholder="сколько" style="width:110px" aria-label="Сколько"><button class="btn pri" aria-label="Добавить в покупки">＋</button></form>
    ${todo.length ? groups.map(([t, arr]) => `<h2>${t} <span class="note">${arr.length}</span></h2><div class="card shop"><ul>${arr.map(li).join("")}</ul></div>`).join("") : `<div class="empty">Всё куплено 🎉</div>`}
    <p class="note">Список = закончившиеся базовые продукты + ингредиенты плана на выбранные дни минус то, что есть дома + добавленное вручную. Отметил галочкой — пункт уходит из списка (несколько секунд можно «Отменить»). Если продукт снова закончится или понадобится после того, как внесён чек, он появится заново.</p>`;
  $$("[data-d]", el).forEach(b => b.onclick = () => { S.shopDays = +b.dataset.d; loadShop(); });
  $$("input[data-k]", el).forEach(c => c.onchange = async () => {
    if (!c.checked) return;
    c.closest("li").style.opacity = ".4";
    const name = c.dataset.n, r = await api("POST", "/shopping/bought", { name });
    await loadShop();
    toast(`Куплено: ${name}`, async () => { await api("POST", "/shopping/undo", r.undo); loadShop(); });
  });
  $$("[data-del]", el).forEach(b => b.onclick = async () => { await api("DELETE", `/shopping/extra/${b.dataset.del}`); loadShop(); });
  $("#extra-form", el).onsubmit = async e => {
    e.preventDefault();
    const f = new FormData(e.target);
    await api("POST", "/shopping/extra", { name: f.get("name"), qty: f.get("qty") || null });
    loadShop();
  };
}

/* ================= КОКТЕЙЛИ ================= */
// Из напитков в запасах. В «Покупки», «План» и списание не идут.
const BAR_GROUPS = [["Лёгкие со льдом", "🥂"], ["Покрепче со льдом", "🥃"], ["Горячие", "☕"], ["Без алкоголя", "🍹"]];

async function loadBar() {
  const r = await api("GET", "/cocktails");
  S.bar = r.items; S.barSum = r.summary;
  renderBar();
}

function renderBar() {
  const el = $("#bar"), sum = S.barSum;
  const short = b => `<li><b>${esc(b.product)}</b> <span class="note">— ${+b.have > 0 ? "осталось ≈" + esc(num(b.have)) + " " + esc(b.unit) : "нет"} · нужен в: ${b.cocktails.map(esc).join(", ")}</span></li>`;
  const card = c => `<div class="card cocktail ${c.status}"><h3>${esc(c.name)}</h3>
      <div class="cs ${c.status}">${esc(c.status_text)}${c.approx && c.status !== "missing" ? ` <span class="note" title="Остатки внесены по фото — проверь глазами">· остатки примерные</span>` : ""}</div>
      <div class="note">${c.ingredients.filter(i => !i.optional).map(i => esc(i.name) + (i.qty ? " " + esc(i.qty) + " " + esc(i.unit || "") : "")).join(" + ")}${c.ice ? " · 🧊 со льдом" : ""}</div>
      <details><summary class="note">Рецепт</summary><ul>${c.ingredients.map(i => `<li class="${i.state === "missing" ? "buy" : i.state === "low" ? "low" : ""}">${esc(i.name)}${i.qty ? " — " + esc(i.qty) + " " + esc(i.unit || "") : ""}${i.optional ? ' <span class="note">(по желанию)</span>' : ""}
          <span class="note">· ${i.state === "missing" ? "нет" : "есть " + (i.conf === "check" || i.confidence === "check" || i.confidence === "approx" ? "≈" : "") + esc(num(i.have)) + " " + esc(i.have_unit) + (i.portions != null ? `, хватит на ${i.portions}` : "")}</span></li>`).join("")}</ul>
        ${c.steps.length ? `<ol class="steps">${c.steps.map(s => `<li>${esc(s)}</li>`).join("")}</ol>` : ""}
        ${c.garnish ? `<div class="note">Украшение: ${esc(c.garnish)}</div>` : ""}
        ${c.note ? `<div class="fest-note">${esc(c.note)}</div>` : ""}</details>
      <div class="acts" style="margin-top:8px"><button class="btn sm pri" data-cd="${c.id}">🥂 Выпили</button><button class="btn sm" data-ce="${c.id}">Изменить</button>
        <button class="btn icon sm ghost" data-cx="${c.id}" aria-label="Удалить коктейль ${esc(c.name)}">✕</button></div></div>`;
  const F = barF(), bases = [...new Set(S.bar.flatMap(c => c.bases || []))];
  const baseOrder = b => S.bar.filter(c => (c.bases || []).includes(b)).length;
  bases.sort((a, b) => baseOrder(b) - baseOrder(a) || a.localeCompare(b, "ru"));
  F.bases = F.bases.filter(b => bases.includes(b));
  el.innerHTML = `<div class="toolbar"><button class="btn pri" id="bar-add">＋ Коктейль</button>
      <span class="note">Можно сделать: ${sum.can_make.length} из ${sum.total}</span></div>
    ${sum.running_low.length || sum.out.length ? `<div class="card bar-low"><h3>🔔 Заканчивается</h3><ul>${sum.running_low.map(short).join("")}${sum.out.map(short).join("")}</ul></div>` : ""}
    ${S.bar.length ? `<div class="bar-filter">
      <input type="search" id="bar-q" placeholder="🔍 Поиск: текила, lillet, малин…" value="${esc(F.q)}" autocomplete="off" aria-label="Поиск коктейлей">
      <div class="chips wrap" id="bar-bases" aria-label="С чем">${bases.map(b => `<button type="button" class="chip ${F.bases.includes(b) ? "on" : ""}" data-fb="${esc(b)}">${esc(b)}</button>`).join("")}</div>
      <div class="chips wrap" id="bar-groups"><button type="button" class="chip ${F.now ? "on" : ""}" id="bar-now">✅ Можно сделать сейчас</button>${BAR_GROUPS.filter(([g]) => S.bar.some(c => c.group === g)).map(([g, ic]) => `<button type="button" class="chip ${F.group === g ? "on" : ""}" data-fg="${esc(g)}">${ic} ${esc(g)}</button>`).join("")}</div>
      <div class="bar-count"><span id="bar-n" class="note"></span><button type="button" class="btn sm ghost" id="bar-reset">Сбросить</button></div></div>
      <div id="bar-list"></div>` : `<div class="empty">Коктейлей пока нет.</div>`}
    <p class="note">Коктейли не попадают в «Покупки». «🥂 Выпили» списывает напитки (если списание включено) и пишет в «Питание». «Заканчивается» — остатка меньше чем на 2 порции.</p>`;
  $("#bar-add", el).onclick = () => barEdit();
  if (!S.bar.length) return;
  const list = $("#bar-list", el);
  const draw = () => {
    const f = barF(), terms = normQ(f.q).split(" ").filter(Boolean);
    const shown = S.bar.filter(c => terms.every(t => (c.search || normQ(c.name)).includes(t))
      && f.bases.every(b => (c.bases || []).includes(b)) && (!f.now || c.status === "ok") && (!f.group || c.group === f.group));
    const active = f.q || f.bases.length || f.now || f.group;
    $("#bar-n", el).textContent = active ? `Найдено: ${shown.length} из ${S.bar.length}` : `Всего: ${S.bar.length}`;
    $("#bar-reset", el).hidden = !active;
    list.innerHTML = shown.length ? BAR_GROUPS.filter(([g]) => shown.some(c => c.group === g)).map(([g, ic]) => `<h2>${ic} ${esc(g)} <span class="note">${shown.filter(c => c.group === g).length}</span></h2>
      <div class="grid">${shown.filter(c => c.group === g).map(card).join("")}</div>`).join("")
      : `<div class="empty">Ничего не нашлось — попробуй убрать часть фильтров.</div>`;
    $$("[data-ce]", list).forEach(b => b.onclick = () => barEdit(S.bar.find(c => c.id === +b.dataset.ce)));
    $$("[data-cd]", list).forEach(b => b.onclick = () => eatDialog("cocktail:" + b.dataset.cd));
    $$("[data-cx]", list).forEach(b => b.onclick = async () => {
      const r = await api("DELETE", `/cocktails/${b.dataset.cx}`);
      await loadBar();
      toast(`Удалён коктейль: ${r.removed}`, async () => { await api("POST", "/cocktails", r.cocktail); loadBar(); });
    });
  };
  const set = (patch, chips) => { saveBarF({ ...barF(), ...patch }); if (chips) renderBar(); else draw(); };
  $("#bar-q", el).oninput = e => set({ q: e.target.value });
  $$("[data-fb]", el).forEach(b => b.onclick = () => { const f = barF(), x = b.dataset.fb;
    set({ bases: f.bases.includes(x) ? f.bases.filter(y => y !== x) : [...f.bases, x] }, true); });
  $$("[data-fg]", el).forEach(b => b.onclick = () => set({ group: barF().group === b.dataset.fg ? "" : b.dataset.fg }, true));
  $("#bar-now", el).onclick = () => set({ now: !barF().now }, true);
  $("#bar-reset", el).onclick = () => set({ q: "", bases: [], now: false, group: "" }, true);
  draw();
}

const normQ = s => String(s || "").toLowerCase().replace(/ё/g, "е").replace(/[«»"'“”„()\[\],.:;!?]/g, " ").replace(/\s+/g, " ").trim();
function barF() {
  try { const f = JSON.parse(localStorage.getItem("barF") || "{}");
    return { q: f.q || "", bases: Array.isArray(f.bases) ? f.bases : [], now: !!f.now, group: f.group || "" }; }
  catch { return { q: "", bases: [], now: false, group: "" }; }
}
const saveBarF = f => { try { localStorage.setItem("barF", JSON.stringify(f)); } catch {} };

const ingLine = i => `${i.name}${i.qty ? " — " + i.qty + (i.unit ? " " + i.unit : "") : ""}${i.optional ? " (по желанию)" : ""}`;
function parseIngLine(s) {
  const optional = /\(по желанию\)/i.test(s);
  s = s.replace(/\(по желанию\)/i, "").trim();
  const m = s.match(/^(.+?)\s+[—–-]\s+(\S+)\s*(.*)$/);
  return m ? { name: m[1].trim(), qty: m[2], unit: m[3].trim() || null, optional } : { name: s, qty: null, unit: null, optional };
}

async function barEdit(c) {
  const res = await dialog(`<h3>${c ? esc(c.name) : "Новый коктейль"}</h3><div class="form">
    <label class="full">Название<input name="name" required value="${esc(c?.name || "")}"></label>
    <label>Группа<select name="group">${BAR_GROUPS.map(([g]) => `<option ${g === c?.group ? "selected" : ""}>${g}</option>`).join("")}</select></label>
    <label style="flex-direction:row;align-items:center;gap:8px;color:var(--ink)"><input type="checkbox" name="ice" ${c?.ice ?? true ? "checked" : ""}> 🧊 Со льдом</label>
    <label class="full">Ингредиенты — каждая строка: продукт — количество единица
      <textarea name="ing" rows="4" required placeholder="Вермут Martini Bianco — 50 мл&#10;Schweppes White Peach — 120 мл">${esc((c?.ingredients || []).map(ingLine).join("\n"))}</textarea></label>
    <label class="full">Как готовить — по шагу в строке<textarea name="steps" rows="3">${esc((c?.steps || []).join("\n"))}</textarea></label>
    <label class="full">Украшение<input name="garnish" value="${esc(c?.garnish || "")}"></label>
    <label class="full">Заметка<input name="note" value="${esc(c?.note || "")}"></label></div>`);
  if (!(res instanceof FormData)) return;
  const lines = s => s.split("\n").map(x => x.trim()).filter(Boolean);
  const r = await api("POST", "/cocktails", { id: c?.id ?? null, name: res.get("name"), group: res.get("group"), ice: res.get("ice") === "on",
    ingredients: lines(res.get("ing")).map(parseIngLine), steps: lines(res.get("steps")), garnish: res.get("garnish"), note: res.get("note") });
  toast(r.new_products ? `Сохранено. Новые продукты (без остатка): ${r.new_products.join(", ")}` : "Сохранено");
  loadBar();
}

/* ================= ПРАЗДНИК ================= */
// Отдельное меню на праздник. В «Покупки», «Дома» и списание не попадает.
const SECTIONS = ["Закуски", "Горячее", "Салаты", "Гарниры", "Десерты", "Напитки"];
const SECTION_IC = { "Закуски": "🥖", "Горячее": "🍗", "Салаты": "🥗", "Гарниры": "🥔", "Десерты": "🍰", "Напитки": "🥂" };

async function loadFest() {
  S.fests = await api("GET", "/holidays");
  if (!S.fests.some(e => e.id === S.festId)) {
    const t = today();
    S.festId = (S.fests.find(e => e.date >= t) || S.fests[S.fests.length - 1])?.id || null;
  }
  S.fest = S.festId ? await api("GET", `/holidays/${S.festId}`) : null;
  renderFest();
}

const ddmm = s => { const x = pd(s); return String(x.getDate()).padStart(2, "0") + "." + String(x.getMonth() + 1).padStart(2, "0"); };

function renderFest() {
  const el = $("#fest"), ev = S.fest, t = today();
  const chips = S.fests.length > 1 ? `<div class="chips">${S.fests.map(e => `<button class="chip ${e.id === S.festId ? "on" : ""}" data-fe="${e.id}">${esc(e.name)}</button>`).join("")}</div>` : "";
  if (!ev) {
    el.innerHTML = `<div class="toolbar">${chips}<button class="btn pri" id="fest-new">＋ Праздник</button></div>
      <div class="empty">Праздников пока нет. Создай, например, «Новый год».</div>`;
    $("#fest-new", el).onclick = () => festEdit();
    return;
  }
  const n = ev.per_person, guests = +ev.guests;
  const days = [...new Set(ev.prep.map(p => p.day))];
  const ing = arr => `<ul>${arr.map(i => `<li>${esc(i.name)}${i.qty ? " — " + esc(i.qty) + " " + esc(i.unit || "") : ""}${i.optional ? " <span class=\"note\">(по желанию)</span>" : ""}</li>`).join("")}</ul>`;
  const dish = (x, i, all) => `<div class="meal fest-dish ${x.status}">
      <div class="dn">${esc(x.recipe)} <button class="tag ${x.status === "approved" ? "ok" : "check"} st-btn" data-fs="${x.dish_id}" title="Переключить статус">${x.status === "approved" ? "✓ утверждено" : "💬 обсуждаем"}</button></div>
      <div class="note">${[x.time && "⏱ " + x.time, x.portions && `рецепт на ${x.portions} порц.` + (+x.portions !== guests ? ` (гостей ${num(guests)})` : ""),
        x.per_portion?.kcal != null && `${num(x.per_portion.kcal)} ккал на порцию`].filter(Boolean).map(esc).join(" · ")}</div>
      ${x.note ? `<div class="fest-note">${esc(x.note)}</div>` : ""}
      ${x.prep.length ? `<ul class="prep">${x.prep.map(p => `<li><b>${esc(ddmm(p.day))}</b> ${esc(p.text)}</li>`).join("")}</ul>` : ""}
      ${x.ingredients.length ? `<details><summary class="note">Ингредиенты (${x.ingredients.length})</summary>${ing(x.ingredients)}</details>` : ""}
      ${x.steps.length ? `<details><summary class="note">Как готовить</summary><ol class="steps">${x.steps.map(s => `<li>${esc(s)}</li>`).join("")}</ol></details>` : ""}
      <div class="acts" style="margin-top:8px">
        <button class="btn icon sm" data-fm="-1" data-id="${x.dish_id}" ${i ? "" : "disabled"} aria-label="Выше: ${esc(x.recipe)}">↑</button>
        <button class="btn icon sm" data-fm="1" data-id="${x.dish_id}" ${i < all.length - 1 ? "" : "disabled"} aria-label="Ниже: ${esc(x.recipe)}">↓</button>
        <button class="btn sm" data-fd="${x.dish_id}">Изменить</button>
        <button class="btn icon sm ghost" data-fx="${x.dish_id}" aria-label="Убрать из праздника: ${esc(x.recipe)}">✕</button></div></div>`;
  el.innerHTML = `<div class="toolbar">${chips}<button class="btn pri" id="fest-add">＋ Блюдо</button>
      <button class="btn" id="fest-new">＋ Праздник</button></div>
    <div class="card fest-head"><h3>🎄 ${esc(ev.name)} <button class="btn sm ghost" id="fest-edit">Изменить</button></h3>
      <div class="note">${esc(fmtDay(ev.date))} · гостей: ${esc(num(guests))} · блюд: ${ev.dish_count}</div>
      ${ev.note ? `<div class="fest-note">${esc(ev.note)}</div>` : ""}
      ${ev.dish_count ? `<div class="note" style="margin-top:6px">На человека за столом (по порции каждого блюда): <b>${num(n.kcal)} ккал</b> · Б ${num(n.p)} · Ж ${num(n.f)} · У ${num(n.c)} · клетчатка ${num(n.fiber)} г</div>` : ""}
      ${ev.no_nutrition ? `<div class="note">Без КБЖУ: ${ev.no_nutrition.map(esc).join(", ")}</div>` : ""}
      <p class="note" style="margin:6px 0 0">Это меню не попадает в «Покупки» и «Дома».</p></div>
    ${days.length ? `<div class="card prep-plan"><h3>🗓 Подготовка</h3>${days.map(d => `<div class="prep-day ${d < t ? "past" : d === t ? "today" : ""}">
        <b>${esc(fmtDay(d))}${d === t ? " — сегодня" : ""}</b><ul>${ev.prep.filter(p => p.day === d).map(p => `<li>${esc(p.text)} <span class="note">· ${esc(p.dish)}</span></li>`).join("")}</ul></div>`).join("")}</div>` : ""}
    ${ev.dish_count ? ev.sections.filter(s => s.dishes.length).map(s => `<h2>${SECTION_IC[s.section]} ${esc(s.section)} <span class="note">${s.dishes.length}</span></h2>
      <div class="grid">${s.dishes.map((x, i, all) => `<div class="card">${dish(x, i, all)}</div>`).join("")}</div>`).join("")
      : `<div class="empty">В меню пока ничего нет. Добавь блюдо из рецептов кнопкой «＋ Блюдо».</div>`}`;
  $$("[data-fe]", el).forEach(b => b.onclick = () => { S.festId = +b.dataset.fe; loadFest(); });
  $("#fest-add", el).onclick = () => festDish();
  $("#fest-new", el).onclick = () => festEdit();
  $("#fest-edit", el).onclick = () => festEdit(ev);
  const find = id => ev.sections.flatMap(s => s.dishes).find(x => x.dish_id === id);
  $$("[data-fs]", el).forEach(b => b.onclick = async () => {
    const x = find(+b.dataset.fs);
    await api("PUT", `/holidays/dishes/${x.dish_id}`, { status: x.status === "approved" ? "discuss" : "approved" });
    loadFest();
  });
  $$("[data-fm]", el).forEach(b => b.onclick = async () => { await api("POST", `/holidays/dishes/${b.dataset.id}/move`, { delta: +b.dataset.fm }); loadFest(); });
  $$("[data-fd]", el).forEach(b => b.onclick = () => festDish(find(+b.dataset.fd)));
  $$("[data-fx]", el).forEach(b => b.onclick = async () => {
    const r = await api("DELETE", `/holidays/dishes/${b.dataset.fx}`);
    await loadFest();
    toast(`Убрано из праздника: ${r.recipe}`, async () => {
      await api("POST", `/holidays/${ev.id}/dishes`, { recipe_id: r.recipe_id, section: r.section, note: r.note, status: r.status,
        prep: r.prep, position: r.position });
      loadFest();
    });
  });
}

async function festEdit(ev) {
  const res = await dialog(`<h3>${ev ? "Праздник" : "Новый праздник"}</h3><div class="form">
    <label class="full">Название<input name="name" required value="${esc(ev?.name || "")}" placeholder="Например: Новый год"></label>
    <label>Дата<input type="date" name="date" required value="${esc(ev?.date || today())}"></label>
    <label>Гостей<input type="number" name="guests" min="1" step="1" inputmode="numeric" required value="${esc(num(ev?.guests || 2))}"></label>
    <label class="full">Заметка<input name="note" value="${esc(ev?.note || "")}"></label></div>`);
  if (!(res instanceof FormData)) return;
  const body = { name: res.get("name"), date: res.get("date"), guests: +res.get("guests"), note: res.get("note") };
  const r = ev ? await api("PUT", `/holidays/${ev.id}`, body) : await api("POST", "/holidays", body);
  S.festId = r.id;
  toast("Сохранено");
  loadFest();
}

/** Добавить блюдо (x не задан) или изменить блюдо праздника x. */
async function festDish(x) {
  const ev = S.fest;
  const recipes = x ? [] : await api("GET", "/recipes");
  const used = new Set(ev.sections.flatMap(s => s.dishes.map(d => d.recipe_id)));
  const free = recipes.filter(r => !used.has(r.id)).sort((a, b) => a.name.localeCompare(b.name, "ru"));
  if (!x && !free.length) { toast("Все рецепты уже в меню праздника"); return; }
  const guess = r => /закуск/i.test(r?.type || "") ? "Закуски" : /салат/i.test(r?.name || "") ? "Салаты" : /десерт/i.test(r?.type || "") ? "Десерты" : "Горячее";
  const prepText = (x?.prep || []).map(p => ddmm(p.day) + " " + p.text).join("\n");
  const res = await dialog(`<h3>${x ? esc(x.recipe) : "Блюдо в праздник"}</h3><div class="form">
    ${x ? "" : `<label class="full">Рецепт<select name="recipe" required>${free.map(r => `<option value="${r.id}">${esc(r.name)}</option>`).join("")}</select></label>`}
    <label>Раздел<select name="section">${SECTIONS.map(s => `<option ${s === (x?.section || guess(free[0])) ? "selected" : ""}>${s}</option>`).join("")}</select></label>
    <label>Статус<select name="status"><option value="discuss" ${x?.status !== "approved" ? "selected" : ""}>обсуждаем</option>
      <option value="approved" ${x?.status === "approved" ? "selected" : ""}>утверждено</option></select></label>
    <label class="full">Заметка<input name="note" value="${esc(x?.note || "")}"></label>
    <label class="full">Подготовка по дням — каждая строка: дата и что сделать
      <textarea name="prep" rows="3" placeholder="29.12 утром — курицу в холодильник&#10;30.12 вечером — замариновать">${esc(prepText)}</textarea></label></div>`,
    { ok: x ? "Сохранить" : "Добавить" });
  if (!(res instanceof FormData)) return;
  const prep = res.get("prep").split("\n").map(s => s.trim()).filter(Boolean);
  const body = { section: res.get("section"), status: res.get("status"), note: res.get("note"), prep };
  if (x) await api("PUT", `/holidays/dishes/${x.dish_id}`, body);
  else await api("POST", `/holidays/${ev.id}/dishes`, { ...body, recipe_id: +res.get("recipe") });
  toast(x ? "Сохранено" : "Добавлено в праздник");
  loadFest();
}

/* ================= ПИТАНИЕ ================= */
function nutrPath(person, d) {
  const mStart = d.slice(0, 8) + "01";
  const mEnd = iso(new Date(pd(mStart).getFullYear(), pd(mStart).getMonth() + 1, 0));
  return `/nutrition/${person}?from=${mStart}&to=${mEnd}`;
}

async function loadNutr() {
  await whoami;
  S.people = await api("GET", "/people");
  if (!S.people.length) { $("#nutr").innerHTML = `<div class="empty">Нет людей</div>`; return; }
  if (!S.person || !S.people.some(p => p.id === S.person)) S.person = S.people[0].id;
  const p = S.people.find(x => x.id === S.person);
  const rows = await api("GET", nutrPath(p.id, S.nutrDate));
  renderNutr(p, rows);
}

function bar(v, target, unit) {
  if (!target) return `<div class="note">${num(v)} ${unit}</div>`;
  const pct = Math.round(v / target * 100);
  const col = pct >= 90 && pct <= 115 ? "var(--ok)" : (pct > 115 ? "var(--accent)" : "var(--warn)");
  return `<div class="nb" role="img" aria-label="${pct}%"><div style="width:${Math.min(pct, 100)}%;background:${col}"></div></div>
    <div class="note">${num(v)} / ${num(target)} ${unit} · ${pct}%</div>`;
}

function renderNutr(p, rows) {
  const el = $("#nutr"), d = S.nutrDate;
  const sum = list => { const t = { kcal: 0, p: 0, f: 0, c: 0, fiber: 0 }; list.forEach(r => NUTR.forEach(([k]) => t[k] += +r[k] || 0)); return t; };
  const dayRows = rows.filter(r => r.date === d), day = sum(dayRows);
  const byDay = {}; rows.forEach(r => (byDay[r.date] ||= []).push(r));
  const nDays = Object.keys(byDay).length;
  const avg = sum(rows); NUTR.forEach(([k]) => avg[k] = nDays ? avg[k] / nDays : 0);
  const pdm = pd(d);
  el.innerHTML = `
    <div class="toolbar"><div class="chips" style="width:auto">${S.people.map(x => `<button class="chip ${x.id === p.id ? "on" : ""}" data-pp="${x.id}">${esc(x.name)}</button>`).join("")}</div>
      <button class="btn sm" id="edit-person">✏️ Имя и цели</button></div>
    <div class="card">
      <h3><button class="btn icon sm ghost" id="d-prev" aria-label="Предыдущий день">‹</button>
        <span>${esc(fmtDay(d))}${d === today() ? " · сегодня" : ""}</span>
        <button class="btn icon sm ghost" id="d-next" aria-label="Следующий день">›</button></h3>
      <div class="ngrid">${NUTR.map(([k, l, u]) => `<div><b>${l}</b>${bar(day[k], p[k], u)}</div>`).join("")}</div>
      <div style="margin-top:10px">${dayRows.length ? dayRows.map(r => `<div class="intake"><div class="nm">${esc(r.what)}${r.servings && r.unit ? ` <span class="note">· ${esc(eatenQty(r.servings, r.unit))}</span>` : ""}${r.from_plan ? ` <span class="tag ok">из плана</span>` : ""}
          <div class="note">${r.kcal != null ? num(r.kcal) + " ккал · Б " + num(r.p) + " · Ж " + num(r.f) + " · У " + num(r.c) : "без КБЖУ"}</div></div>
          <button class="btn icon sm ghost" data-di="${r.id}" aria-label="Удалить">✕</button></div>`).join("") : `<div class="note">За этот день ничего не записано. Блюда из плана добавляются сами, когда нажимаешь «Приготовили».</div>`}</div>
      <div class="acts" style="margin-top:10px"><button class="btn sm pri" id="eat">🍽 Съели / выпили</button>
        <button class="btn sm" id="add-intake">＋ Своё КБЖУ</button></div>
    </div>
    <h2>${MONTHS_NOM[pdm.getMonth()]} ${pdm.getFullYear()} <span class="note">· в среднем за день, ${nDays} дн. с записями</span></h2>
    ${nDays ? `<div class="card"><div class="ngrid">${NUTR.map(([k, l, u]) => `<div><b>${l}</b>${bar(avg[k], p[k], u)}</div>`).join("")}</div></div>
      <div class="grid" style="margin-top:12px">${Object.keys(byDay).sort().reverse().map(x => { const t = sum(byDay[x]);
        return `<button class="card" data-day="${x}" style="text-align:left;font:inherit;color:inherit;cursor:pointer"><b>${esc(fmtDay(x))}</b>
          <div class="note">${num(t.kcal)} ккал · Б ${num(t.p)} · Ж ${num(t.f)} · У ${num(t.c)} · клетч. ${num(t.fiber)}</div></button>`; }).join("")}</div>`
      : `<div class="empty">В этом месяце записей пока нет</div>`}`;
  $$("[data-pp]", el).forEach(b => b.onclick = () => { S.person = +b.dataset.pp; loadNutr(); });
  $("#d-prev", el).onclick = () => { S.nutrDate = addDays(d, -1); loadNutr(); };
  $("#d-next", el).onclick = () => { S.nutrDate = addDays(d, 1); loadNutr(); };
  $$("[data-day]", el).forEach(b => b.onclick = () => { S.nutrDate = b.dataset.day; loadNutr(); });
  $$("[data-di]", el).forEach(b => b.onclick = async () => { await api("DELETE", `/intake/${b.dataset.di}`); toast("Удалено"); loadNutr(); });
  $("#edit-person", el).onclick = () => editPerson(p);
  $("#add-intake", el).onclick = () => addIntake(p);
  $("#eat", el).onclick = () => eatDialog();
}

async function editPerson(p) {
  const res = await dialog(`<h3>Имя и цели на день</h3><div class="form">
    <label class="full">Имя<input name="name" required value="${esc(p.name)}"></label>
    ${NUTR.map(([k, l, u]) => `<label>${l}, ${u}<input name="${k}" type="number" step="any" min="0" inputmode="decimal" value="${esc(num(p[k]))}"></label>`).join("")}</div>`);
  if (!res || typeof res === "string") return;
  const body = { name: res.get("name") };
  NUTR.forEach(([k]) => body[k] = res.get(k) === "" ? null : +res.get(k));
  await api("PUT", `/people/${p.id}`, body);
  toast("Сохранено");
  loadNutr();
}

/* «Съели / выпили»: рецепт, коктейль, блюдо праздника, продукт или своя еда.
   Списывает из запасов (если списание включено) и пишет КБЖУ; «Отменить» возвращает обе части. */
async function eatDialog(preset) {
  const o = await api("GET", "/consume/options");
  if (!S.people.length) S.people = await api("GET", "/people");
  const me = S.people.find(x => x.id === S.person) || S.people[0];
  const opt = (v, t) => `<option value="${esc(v)}" ${v === preset ? "selected" : ""}>${esc(t)}</option>`;
  const grp = (l, items) => items.length ? `<optgroup label="${l}">${items.join("")}</optgroup>` : "";
  const res = dialog(`<h3>🍽 Съели / выпили</h3><div class="form">
    <label class="full">Что<select name="item" required><option value="">— выбери —</option>
      ${grp("Рецепты", o.recipes.map(r => opt("recipe:" + r.id, r.name)))}
      ${grp("Коктейли", o.cocktails.map(c => opt("cocktail:" + c.id, "🍸 " + c.name)))}
      ${grp("Праздник", o.holiday.map(h => opt("holiday_dish:" + h.id, "🎄 " + h.name)))}
      ${grp("Продукты из запасов", o.products.map(p => opt("product:" + p.name, p.name)))}
      <optgroup label="Другое">${opt("food:", "Другая еда — ввести КБЖУ")}</optgroup></select></label>
    <label class="full eat-food" hidden>Название<input name="what" placeholder="Например: шаурма в кафе"></label>
    <label>Сколько<span class="eat-amt"><input name="amount" type="number" step="any" min="0" inputmode="decimal" value="1"><span class="note eat-unit">порц.</span></span></label>
    <label>Кто<select name="who">${S.people.map(x => `<option value="${esc(x.name)}" ${x.id === me?.id ? "selected" : ""}>${esc(x.name)}</option>`).join("")}
      <option value="оба">Оба поровну</option><option value="split">Оба — своё деление</option></select></label>
    <div class="full eat-split" hidden><span class="note">Доли (например 2 и 1 — две трети и треть):</span>
      <div class="form">${S.people.map(x => `<label>${esc(x.name)}<input name="share:${esc(x.name)}" type="number" step="any" min="0" inputmode="decimal" value="1"></label>`).join("")}</div></div>
    <div class="full eat-extras" hidden></div>
    <label class="full">Дата<input name="date" type="date" required value="${esc(S.nutrDate || today())}"></label>
    <details class="full eat-kbju"><summary class="note">КБЖУ вручную (на всё количество)</summary><div class="form" style="margin-top:6px">
      ${NUTR.map(([k, l, u]) => `<label>${l}, ${u}<input name="n:${k}" type="number" step="any" min="0" inputmode="decimal"></label>`).join("")}</div></details>
    <p class="note full">Продукты спишутся из запасов, если списание включено. Отменить можно сразу или крестиком в «Питании».</p></div>`,
    { ok: "Записать" });
  // форма уже в DOM — подстраиваем поля под выбранное
  const f = $("#dlg-form"), fi = f.elements.namedItem("item"), who = f.elements.namedItem("who");
  const sync = () => {
    const [t, id] = (fi.value || ":").split(/:(.*)/s);
    const unit = { recipe: "порц.", holiday_dish: "порц.", cocktail: "бокал", food: "порц." }[t] || (o.products.find(p => p.name === id)?.unit || "");
    $(".eat-unit", f).textContent = unit;
    $(".eat-food", f).hidden = t !== "food";
    $(".eat-split", f).hidden = who.value !== "split";
    $(".eat-kbju", f).open = t === "food";
    const c = t === "cocktail" && o.cocktails.find(x => x.id === +id);
    const ex = $(".eat-extras", f);
    ex.hidden = !(c && c.extras.length);
    ex.innerHTML = c && c.extras.length ? `<span class="note">Добавки, которые использовали (спишутся только они):</span>
      ${c.extras.map(e => `<label style="flex-direction:row;align-items:center;gap:8px;color:var(--ink)"><input type="checkbox" name="extra" value="${esc(e)}"> ${esc(e)}</label>`).join("")}` : "";
  };
  fi.onchange = sync; who.onchange = () => { $(".eat-split", f).hidden = who.value !== "split"; }; sync();
  const r = await res;
  if (!(r instanceof FormData)) return;
  const [t, id] = r.get("item").split(/:(.*)/s);
  const nutrition = {};
  NUTR.forEach(([k]) => { const v = r.get("n:" + k); if (v !== "" && v != null) nutrition[k] = +v; });
  let persons = r.get("who");
  if (persons === "split") { persons = {}; S.people.forEach(x => persons[x.name] = +(r.get("share:" + x.name) || 0)); }
  const out = await api("POST", "/consume", { item_type: t, item: t === "food" ? (r.get("what") || "Еда") : id, persons,
    amount: +r.get("amount") || 1, unit: t === "product" ? (o.products.find(p => p.name === id)?.unit || null) : null,
    date: r.get("date"), nutrition: Object.keys(nutrition).length ? nutrition : null, extras: r.getAll("extra") });
  const miss = out.not_deducted.length ? ` · не хватило: ${out.not_deducted.map(x => x.name).join(", ")}` : "";
  toast(`Записано: ${out.what}${out.stock_deduction && out.deducted.length ? " · списано " + out.deducted.length : ""}${miss}`,
    () => undoEvent(out.event_id, () => LOADERS[currentTab()]()));
  LOADERS[currentTab()]();
}

async function addIntake(p) {
  const res = await dialog(`<h3>${esc(p.name)}: что съел(а)</h3><div class="form">
    <label class="full">Что<input name="what" required autocomplete="off" placeholder="Например: яблоко, вареники"></label>
    <label class="full">Дата<input name="date" type="date" required value="${esc(S.nutrDate)}"></label>
    ${NUTR.map(([k, l, u]) => `<label>${l}, ${u}<input name="${k}" type="number" step="any" min="0" inputmode="decimal"></label>`).join("")}</div>`, { ok: "Записать" });
  if (!res || typeof res === "string") return;
  const body = { person_id: p.id, date: res.get("date"), what: res.get("what") };
  NUTR.forEach(([k]) => body[k] = res.get(k) === "" ? null : +res.get(k));
  await api("POST", "/intake", body);
  S.nutrDate = body.date;
  toast("Записано");
  loadNutr();
}

/* ---------------- старт ---------------- */
// «Питание» по умолчанию показывает того, кто вошёл (denis → Денис, lana → Лана)
const whoami = api("GET", "/whoami").then(w => { if (w.person_id && !S.person) S.person = w.person_id; }).catch(() => {});
openTab(location.hash.slice(1) || "home");

/* ================= СОБАКИ =================
   Расход списывает сервер (app/dogs.py) по норме. Остаток и нормы правят здесь или через Claude. */
async function loadDogs() {
  const d = await api("GET", "/dogs");
  const qty = (kind, v) => kind === "dry" ? `${String(Math.round(v / 10) / 100).replace(".", ",")} кг` : `${num(v)} шт`;
  $("#dogs").innerHTML = `<div class="grid">
    <div class="card"><h3>🐶 Осталось корма</h3>
      ${d.foods.map(f => `<div class="row"><div class="nm">${esc(f.label)}${f.low ? `<span class="tag soon">${+f.qty > 0 ? "заканчивается" : "закончился"}</span>` : ""}
        <div class="note">${f.known ? `${f.days_left < 1 ? (+f.qty > 0 ? "меньше чем на день" : "нет") : `≈ на ${f.days_left} дн.`}${f.days_min != null && f.days_min !== f.days_max ? ` (${f.days_min}–${f.days_max})` : ""} · ` : ""}в день ${qty(f.kind, f.per_day)}</div></div>
        <div class="qty-ctl"><span class="q">${f.known ? qty(f.kind, f.qty) : "не внесено"}</span><button class="btn sm" data-dog="${f.kind}">${f.known ? "Сверить" : "Внести"}</button></div></div>`).join("")}</div>
    <div class="card"><h3>Норма за кормление <small>×${d.meals_per_day} в день</small></h3>
      ${d.dogs.map(x => `<div class="row"><div class="nm">${esc(x.name)}</div><span class="q">${num(x.dry_g)} г${d.spread_g ? ` ± ${num(d.spread_g)}` : ""}</span></div>`).join("")}
      <div class="row"><div class="nm">Паштет на всех</div><span class="q">${num(d.wet_per_meal)} шт</span></div>
      <button class="btn sm" id="dog-norm" style="margin-top:8px">Изменить норму</button></div>
    <div class="card"><h3>Последние списания</h3>
      ${d.log.map(x => `<div class="row"><div class="nm">${esc(fmtDay(x.date))}</div><span class="q">${["dry", "wet"].filter(k => x[k]).map(k => qty(k, x[k])).join(" · ")}</span></div>`).join("")
        || `<p class="note">Пока пусто. Списания начнутся, когда будет внесён остаток.</p>`}</div>
  </div><p class="note">Корм списывается сам каждый вечер. Остаток и норму можно поправить здесь или через Claude.</p>`;
  $("#dog-norm").onclick = () => dogNorm(d);
  $$("#dogs [data-dog]").forEach(b => b.onclick = () => dogStock(d.foods.find(f => f.kind === b.dataset.dog)));
}

async function dogNorm(d) {
  const inp = (label, name, v, attrs) => `<label>${label}<input name="${name}" type="number" min="0" required value="${esc(num(v))}" ${attrs}></label>`;
  const res = await dialog(`<h3>Норма за кормление</h3><div class="form">
    ${d.dogs.map((x, n) => inp(`${esc(x.name)}, сухой (г)`, "g" + n, x.dry_g, `step="any" max="2000" inputmode="decimal"`)).join("")}
    ${inp("Разброс на собаку ± (г)", "spread", d.spread_g, `step="any" max="500" inputmode="decimal"`)}
    ${inp("Паштет на всех (шт)", "wet", d.wet_per_meal, `step="any" max="20" inputmode="decimal"`)}
    ${inp("Кормлений в день", "meals", d.meals_per_day, `step="1" min="1" max="6" inputmode="numeric"`).replace(`min="0" `, "")}</div>
    <p class="note">Новая норма действует со следующего вечернего списания, прошлые дни не меняются.</p>`);
  if (!res || typeof res === "string") return;
  await api("POST", "/dogs/norm", { dry_g: Object.fromEntries(d.dogs.map((x, n) => [x.name, +res.get("g" + n)])),
    spread_g: +res.get("spread"), wet_per_meal: +res.get("wet"), meals_per_day: +res.get("meals") });
  await loadDogs();
  toast("Норма сохранена");
}

async function dogStock(f) {
  const dry = f.kind === "dry", k = dry ? 1000 : 1;
  const res = await dialog(`<h3>${esc(f.label)}: сколько осталось</h3><div class="form">
    ${f.products.map((p, n) => `<label class="full">${esc(p.name)} (${dry ? "кг" : "шт"})<input name="q${n}" type="number" step="any" min="0" inputmode="decimal" value="${f.known ? esc(+p.qty / k) : ""}"></label>`).join("")}</div>
    <p class="note">Сегодня норма уже не спишется: введи, сколько есть сейчас.</p>`);
  if (!res || typeof res === "string") return;
  const undo = [];
  for (const [n, p] of f.products.entries()) {
    const v = res.get("q" + n);
    if (v !== "") undo.push((await api("POST", "/stock/adjust", { product: p.name, qty: +v * k, reason: "сверка корма" })).event_id);
  }
  await loadDogs();
  if (undo.length) toast(`${f.label}: остаток записан`, undo.length === 1 ? () => undoEvent(undo[0], loadDogs) : undefined);
}

/* ---------------- автообновление ----------------
   Данные меняет и Claude (через MCP), и второй телефон: перечитываем открытую вкладку при возврате в приложение
   и раз в 30 с, пока она видна. Перерисовываем, только если что-то изменилось и человек ничего не вводит. */
const PATHS = {
  home: () => ["/categories", "/stock"],
  plan: () => ["/plan?days_back=7&days_ahead=60", "/recipes"],
  book: () => ["/recipes", "/queue"],
  shop: () => [`/shopping?days=${S.shopDays}`],
  bar: () => ["/cocktails"],
  fest: () => ["/holidays", ...(S.festId ? [`/holidays/${S.festId}`] : [])],
  nutr: () => ["/people", ...(S.person ? [nutrPath(S.person, S.nutrDate)] : [])],
  dogs: () => ["/dogs"],
};
const getText = path => fetch("/api" + path, { credentials: "same-origin", cache: "no-store" })
  .then(r => r.ok ? r.text() : Promise.reject(new Error(r.status)));
const currentTab = () => $("main section.on")?.id;

let lastInput = 0;
document.addEventListener("input", () => { lastInput = Date.now(); }, true);
function isBusy() {
  if ($("#dlg").open) return true;
  if ($$("#extra-form input").some(x => x.value)) return true;
  const a = document.activeElement;
  if (!a?.matches("main input:not([type=checkbox]), main select, main textarea")) return false;
  // на телефоне перерисовка закрыла бы клавиатуру; на компьютере фокус в поиске возвращаем
  return a.type !== "search" || !matchMedia("(hover:hover)").matches || Date.now() - lastInput < 5000;
}

/** Перерисовать вкладку, сохранив раскрытые списки, место прокрутки и фокус в поиске. */
async function keepView(tab, render) {
  const el = $("#" + tab);
  const keyed = (sel, name) => {
    const n = {};
    return $$(sel, el).map(x => { const k = name(x); n[k] = (n[k] || 0) + 1; return [k + "#" + n[k], x]; });
  };
  const details = () => keyed("details", x => {
    const box = x.closest(".meal, .card");
    return [x.closest(".day")?.querySelector(".date")?.textContent, box?.querySelector(".dn, h3")?.textContent,
      x.querySelector("summary").textContent.replace(/[\d()]/g, "").slice(0, 20)].join("|");
  });
  const marks = () => keyed("h3, .date, .dn, .nm", x => (x.firstChild?.textContent ?? "").replace(/^\d+\. /, ""));
  const open = new Set(details().filter(([, x]) => x.open).map(([k]) => k));
  const y = window.scrollY, chips = $(".chips", el)?.scrollLeft;
  const anchor = y > 0 ? marks().map(([k, x]) => [k, x.getBoundingClientRect()]).find(([, r]) => r.height && r.top >= 60) : null;
  const a = document.activeElement, focus = a && el.contains(a) && a.id ? [a.id, a.selectionStart, a.selectionEnd] : null;
  await render();
  details().forEach(([k, x]) => { if (open.has(k)) x.open = true; });
  if (chips) $(".chips", el).scrollLeft = chips;
  const f = focus && $("#" + focus[0]);
  if (f) {
    f.focus({ preventScroll: true });
    if (focus[1] != null) f.setSelectionRange(focus[1], focus[2]);
  }
  window.scrollTo(0, y);
  const same = anchor && marks().find(([k]) => k === anchor[0]);
  if (same) window.scrollBy(0, same[1].getBoundingClientRect().top - anchor[1].top);
}

let refreshing = false, shownDay = today();
async function refresh() {
  if (refreshing || document.hidden || isBusy()) return;
  refreshing = true;
  const tab = currentTab(), paths = PATHS[tab](), w = writes;
  try {
    const fresh = await Promise.all(paths.map(getText));
    if (w !== writes || tab !== currentTab() || isBusy() || paths.join() !== PATHS[tab]().join()) return;
    if (shownDay === today() && paths.every((p, i) => seen[p] === fresh[i])) return;
    shownDay = today();
    paths.forEach((p, i) => ready.set(p, fresh[i]));
    await keepView(tab, LOADERS[tab]);
  } catch (e) { /* нет связи — попробуем в следующий раз */
  } finally {
    ready.clear();
    refreshing = false;
  }
}

/* ---------------- уведомления (🔔) — «прочитано» у каждого логина своё ---------------- */
const BELL_TAB = { home: "Дома", plan: "План", book: "Меню", shop: "Покупки", bar: "Коктейли", fest: "Праздник", nutr: "Питание", dogs: "Собаки" };
async function bellCount() {
  const r = JSON.parse(await getText("/notifications?unread_only=true"));
  $("#c-bell").textContent = r.unread || "";
  $("#bell").setAttribute("aria-label", r.unread ? `Уведомления: ${r.unread} новых` : "Уведомления");
}
async function openBell() {
  const r = await api("GET", "/notifications");
  const when = s => { const d = new Date(s.replace(" ", "T") + "Z"); return d.toLocaleString("ru", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }); };
  const dlgDone = dialog(`<h3>🔔 Уведомления</h3>${r.items.length ? `<ul class="notes">${r.items.map(n => `<li class="${n.read ? "" : "new"}">
      <button type="button" class="nt" data-nid="${n.id}" data-link="${esc(n.link || "")}">
        <b>${esc(n.title)}</b>${n.text ? `<span class="note">${esc(n.text)}</span>` : ""}
        <span class="note">${esc(when(n.created_at))}${n.link ? " · → " + esc(BELL_TAB[n.link] || n.link) : ""}</span></button></li>`).join("")}</ul>`
    : `<p class="note">Уведомлений пока нет.</p>`}
    <div class="tg-row" id="tg-row"><span class="note">Telegram…</span></div>`, { ok: "Закрыть", cancel: false, extra: r.unread ? `<button class="btn" value="readall">Прочитать всё</button>` : "" });
  tgRow();                      // окно уже открыто — подгружаем строку Telegram
  const res = await dlgDone;
  if (res === "readall") await api("POST", "/notifications/read", {});
  bellCount();
}
$("#bell").onclick = openBell;
// Telegram: привязка по одноразовой ссылке (10 минут), отключение
async function tgRow() {
  const el = $("#tg-row");
  if (!el) return;
  let s;
  try { s = await api("GET", "/telegram"); }
  catch (e) { el.innerHTML = `<span class="note">Не удалось узнать статус Telegram.</span><button type="button" class="btn sm" id="tg-retry">Повторить</button>`;
    $("#tg-retry", el).onclick = tgRow; return; }
  if (!s.bot) { el.innerHTML = `<span class="note">Telegram-бот ещё не настроен.</span>`; return; }
  el.innerHTML = s.me.linked
    ? `<span class="note">✈️ Уведомления приходят в Telegram (@${esc(s.bot)})</span><button type="button" class="btn sm" id="tg-off">Отключить Telegram</button>`
    : `<button type="button" class="btn sm" id="tg-on">✈️ Подключить Telegram</button>`;
  const on = $("#tg-on", el), off = $("#tg-off", el);
  if (off) off.onclick = async () => { await api("DELETE", "/telegram/link"); toast("Telegram отключён"); tgRow(); };
  if (on) on.onclick = async () => {
    const l = await api("POST", "/telegram/link");
    el.innerHTML = `<a class="btn sm pri" href="${esc(l.url)}" target="_blank" rel="noopener">Открыть @${esc(l.bot)} и нажать «Start»</a>
      <span class="note">Ссылка одноразовая и действует ${l.expires_min} минут. Потом открой 🔔 снова — здесь будет «подключено».</span>`;
  };
}
document.addEventListener("click", async e => {
  const b = e.target.closest("#dlg .nt");
  if (!b) return;
  await api("POST", "/notifications/read", { ids: [+b.dataset.nid] });
  $("#dlg").close("cancel");
  if (b.dataset.link) openTab(b.dataset.link);
  bellCount();
});

/** Счётчики на остальных вкладках. */
async function counters() {
  bellCount().catch(() => {});
  const [shop, plan] = (await Promise.all([`/shopping?days=${S.shopDays}`, "/plan?days_back=0&days_ahead=60"].map(getText))).map(x => JSON.parse(x));
  if (currentTab() !== "shop") $("#c-shop").textContent = shop.todo || "";
  if (currentTab() !== "plan") $("#c-plan").textContent = plan.filter(x => x.status === "planned").length || "";
}
counters().catch(() => {});

/* новая версия приложения: service worker обновился → перезагружаемся, когда человек ничего не вводит */
let swReg = null, swChecked = Date.now(), outdated = false;
const reloadIfOutdated = () => { if (outdated && !isBusy()) location.reload(); };
async function checkVersion() {
  const html = await fetch("/", { credentials: "same-origin", cache: "no-store" }).then(r => r.ok ? r.text() : "");
  outdated = html.includes("/static/app.js") && !html.includes($("script[src*='app.js']").getAttribute("src"));
  reloadIfOutdated();
}
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").then(r => { swReg = r; }).catch(() => {});
  navigator.serviceWorker.addEventListener("controllerchange", () => checkVersion().catch(() => {}));
}
function wake() {
  if (document.hidden) return;
  reloadIfOutdated();
  refresh();
  if (Date.now() - swChecked > 60000) {
    swChecked = Date.now();
    swReg?.update().catch(() => {});
    counters().catch(() => {});
  }
}
document.addEventListener("visibilitychange", wake);
["focus", "pageshow", "online"].forEach(e => window.addEventListener(e, wake));
setInterval(wake, 30000);
