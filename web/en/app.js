import { buildPrompt, catRank } from "/planner.js";
(() => {
  const D = window.EPICERIE;
  const $ = id => document.getElementById(id);
  if (!D) { $('list').innerHTML = '<p class="empty">deals.js manquant, relance web.py.</p>'; return; }
  const deals = D.deals.map(r => Object.fromEntries(D.columns.map((c, i) => [c, r[i]])));
  const EN = window.EPICERIE_EN; if (EN) deals.forEach((d, i) => { d.desc_en = EN.desc[i] || null; d.note_en = EN.note[i] || null; });  // /en/ only
  const pname = d => (LANG === 'en' && d.desc_en) || d.desc;   // display name; matching/planning logic stays on the French text
  const pnote = d => (LANG === 'en' && d.note_en) || d.note || '';
  const byId = new Map(deals.map(d => [d.id, d]));
  const A = D.atlas || null;
  const SITE = D.site || {}, SP = SITE.sponsor || {};
  const NON_FOOD = new Set(D.non_food);
  const ICON = { "Viandes": "beef", "Volailles": "drumstick", "Fruits de mer - Poissons": "fish", "Charcuterie": "ham",
    "Fruits - Légumes - Noix": "apple", "Produits laitiers - Glaces": "milk", "Pâtes - Farines - Oeufs": "egg",
    "Céréales - Gruau - Riz": "wheat", "Boulangerie - Pâtisserie": "croissant", "Conserves - Prêt-à-manger - Soupes": "soup",
    "Condiments - Huiles - Sauces": "droplet", "Confitures - Tartinades - Sirops": "cherry", "Aliments surgelés": "snowflake",
    "Biologique - Naturel": "leaf", "Café - Thés - Tisanes": "coffee", "Boissons - Eau - Jus": "cup-soda",
    "Biscuits - Collations - Friandises": "cookie", "Bières - Vins": "wine", "Soins du corps - Beauté": "sparkles",
    "Produits ménagers": "spray-can", "Produits pour les animaux": "paw-print", "Produits pour les bébés": "baby",
    "Contenants - Outils - Papiers": "package", "Divers": "shopping-bag" };
  const PICKS = [
    { k: "Protein", cats: ["Viandes", "Volailles", "Fruits de mer - Poissons"] },
    { k: "Fruits & vegetables", cats: ["Fruits - Légumes - Noix"] },
    { k: "Dairy", cats: ["Produits laitiers - Glaces"] },
    { k: "Pantry", cats: ["Conserves - Prêt-à-manger - Soupes", "Pâtes - Farines - Oeufs", "Céréales - Gruau - Riz", "Condiments - Huiles - Sauces"] },
  ];
  const LANG = document.documentElement.lang.startsWith('en') ? 'en' : 'fr';   // page language: labels, dates, money, AI menu
  const ROOT = document.documentElement.dataset.root || '';                     // '/' on the site (the EN page lives in /en/), '' in the artifact
  const CAT_LABEL = {"Viandes": "Meat", "Volailles": "Poultry", "Fruits de mer - Poissons": "Seafood - Fish", "Charcuterie": "Deli meats", "Fruits - Légumes - Noix": "Fruits - Vegetables - Nuts", "Produits laitiers - Glaces": "Dairy - Ice cream", "Pâtes - Farines - Oeufs": "Pasta - Flour - Eggs", "Céréales - Gruau - Riz": "Cereal - Oats - Rice", "Boulangerie - Pâtisserie": "Bakery - Pastry", "Conserves - Prêt-à-manger - Soupes": "Canned - Ready meals - Soups", "Condiments - Huiles - Sauces": "Condiments - Oils - Sauces", "Confitures - Tartinades - Sirops": "Jams - Spreads - Syrups", "Aliments surgelés": "Frozen foods", "Biologique - Naturel": "Organic - Natural", "Café - Thés - Tisanes": "Coffee - Tea - Herbal tea", "Boissons - Eau - Jus": "Drinks - Water - Juice", "Biscuits - Collations - Friandises": "Cookies - Snacks - Candy", "Bières - Vins": "Beer - Wine", "Soins du corps - Beauté": "Body care - Beauty", "Produits ménagers": "Household", "Produits pour les bébés": "Baby", "Produits pour les animaux": "Pets", "Contenants - Outils - Papiers": "Containers - Tools - Paper", "Divers": "Miscellaneous"};                                               // aisle names as shown (data keeps the French names)
  const catLabel = c => CAT_LABEL[c] || c;
  const short = c => catLabel(c).replace(/ - /g, ' · ');
  const fmtDate = s => s ? new Date(s + 'T12:00:00').toLocaleDateString(LANG === 'en' ? 'en-CA' : 'fr-CA', { day: 'numeric', month: 'short' }) : '';
  const money = x => x == null ? '' : LANG === 'en' ? '$' + x.toFixed(2) : x.toFixed(2).replace('.', ',') + '\u00a0$';
  const norm = s => (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const nz = v => v == null ? Infinity : v;
  const unitCost = d => d.unit_price ?? d.price ?? 0;
  const byWeight = d => d.unit === 'lb' || d.unit === 'kg';
  // People buy packages, not pounds: estimate the package weight (lb) from the format, else by category
  const estLb = d => {
    if (!byWeight(d)) return null;
    const m = (d.fmt || '').match(/(\d+(?:[.,]\d+)?)\s*(?:-\s*(\d+(?:[.,]\d+)?))?\s*(kg|g|lb)\b/i);
    if (m) { const lo = +m[1].replace(',', '.'), hi = m[2] ? +m[2].replace(',', '.') : lo; let v = (lo + hi) / 2; if (/kg/i.test(m[3])) v *= 2.2046; else if (/^g$/i.test(m[3])) v = v / 1000 * 2.2046; return Math.max(0.25, Math.round(v * 4) / 4); }
    if (/dind/i.test(d.desc)) return 12;
    if (/entier|entière/i.test(d.desc)) return 4;
    return { 'Viandes': 2.2, 'Volailles': 2.2, 'Fruits de mer - Poissons': 1, 'Charcuterie': 0.7, 'Fruits - Légumes - Noix': 1.1 }[d.cat] || 1;
  };
  const lineCost = (d, units) => units * (d.unit === 'lb' ? (d.price || 0) * estLb(d) : d.unit === 'kg' ? (d.price || 0) * estLb(d) / 2.2046 : unitCost(d));
  const unitLabel = d => byWeight(d) ? 'pk' : d.unit === 'ch' || !d.unit ? 'ea.' : d.unit;
  const rawPrice = d => LANG === 'en' ? String(d.raw || '').replace(/\/ ch\./g, '/ ea.').replace(/ ou /g, ' or ').replace(/\/ pqt/g, '/ pk').replace(/\/ sac/g, '/ bag').replace(/\/ caisse/g, '/ case') : d.raw;
  const weightHint = d => byWeight(d) ? ` (≈ ${LANG === 'en' ? estLb(d) : String(estLb(d)).replace('.', ',')} lb)` : '';
  const LOGOS = D.logos || {};
  const slogo = store => { const src = LOGOS[store.toLowerCase().replace(/\s+/g, '')]; return src ? `<img class="slogo" src="${src}" alt="" loading="lazy">` : ''; };
  // wordmark logos already spell the name → show the text only for symbol-only marks (PJC, Super C)
  const WORDMARK = new Set(['brunet', 'familiprix', 'iga', 'maxi', 'metro', 'provigo', 'uniprix']);
  const storeLabel = s => { const k = s.toLowerCase().replace(/\s+/g, ''); return LOGOS[k] && WORDMARK.has(k) ? `<span class="sr">${esc(s)}</span>` : esc(s); };

  // ---------- thumbnails: atlas sprite for small sizes, per-image 256 px file for large ones ----------
  function atlasStyle(idx, size) {
    // sheets of A.per tiles, ordered most-likely-shown first: a sheet only downloads once a tile on it is rendered
    const file = A.files ? A.files[Math.floor(idx / A.per)] : A.file, i = A.files ? idx % A.per : idx;
    const s = size / A.tile, x = (i % A.cols) * A.tile * s, y = Math.floor(i / A.cols) * A.tile * s;
    return `width:${size}px;height:${size}px;background-image:url(${ROOT}${file});background-size:${A.cols * A.tile * s}px auto;background-position:-${x}px -${y}px`;
  }
  function thumb(d, size, cls) {
    if (!A || d.img == null) return `<div class="${cls} noimg" style="width:${size}px;height:${size}px"><svg><use href="/icons.svg#i-shopping-bag"/></svg></div>`;
    const name = A.hq && A.names && A.names[d.img];
    if (size > 96 && name)  // large tile: crisp per-image file, atlas as fallback if the file is missing (e.g. the artifact preview)
      return `<span class="${cls} hqwrap" style="width:${size}px;height:${size}px"><img src="${ROOT}${A.hq}/${name}.webp" alt="" loading="lazy" width="${size}" height="${size}" onerror="this.hidden=true;this.nextElementSibling.hidden=false"><div hidden style="${atlasStyle(d.img, size)}"></div></span>`;
    return `<div class="${cls}" style="${atlasStyle(d.img, size)}"></div>`;
  }

  // ---------- header ----------
  const [wS, wE] = D.week;
  $('week-b').textContent = wS ? `${fmtDate(wS)} → ${fmtDate(wE)}` : '';
  $('updated').textContent = `Flyers · updated ${fmtDate(D.snapshot)}`;
  // on phones, tuck the search row away once the page scrolls so the sticky header stays short
  addEventListener('scroll', () => document.querySelector('.top').classList.toggle('compact', scrollY > 120), { passive: true });
  $('foot-meta').textContent = `${deals.length} deals · collected ${D.snapshot}`;
  const flyers = $('flyers');
  for (const [store, url] of Object.entries(D.flyers || {}).sort()) {
    const a = document.createElement('a'); a.href = url; a.target = '_blank'; a.rel = 'nofollow noopener'; a.textContent = store; flyers.append(a);  // nofollow: no link equity leaves the site
  }

  // ---------- state ----------
  const stores = [...new Set(deals.map(d => d.store))].sort();
  const cats = [...new Set(deals.map(d => d.cat))].sort((a, b) => catRank(a) - catRank(b));
  const FOOD = cats.filter(c => !NON_FOOD.has(c));
  let mem = {};
  try { mem = JSON.parse(localStorage.getItem('panier.v4') || '{}'); } catch (e) { mem = {}; }
  const S = {
    stores: new Set(Array.isArray(mem.stores) ? mem.stores.filter(s => stores.includes(s)) : stores),
    cats: new Set(Array.isArray(mem.cats) ? mem.cats.filter(c => cats.includes(c)) : FOOD),
    fav: new Set(Array.isArray(mem.fav) ? mem.fav.filter(i => byId.has(i)) : []),
    cart: new Map(Array.isArray(mem.cart) ? mem.cart.filter(([i, q]) => q > 0) : []),
    snap: mem.snap || {},   // id → {desc, brand, fmt, store, unit, unit_price, raw} for items no longer in this week's flyer
    key: mem.key || null, synced: mem.synced || 0,
    favOnly: false, q: '', sort: 'price', open: new Set(),
    lang: LANG,
  };
  if (!S.stores.size) stores.forEach(s => S.stores.add(s));
  const remember = () => { try { localStorage.setItem('panier.v4', JSON.stringify({ stores: [...S.stores], cats: [...S.cats], fav: [...S.fav], cart: [...S.cart], snap: S.snap, lang: S.lang, key: S.key, synced: S.synced })); } catch (e) {} };
  // a cart line's product: this week's deal, or the snapshot we kept when it was added
  const item = id => byId.get(id) || (S.snap[id] ? { id, ...S.snap[id], img: null, expired: true } : null);
  for (const id of [...S.cart.keys()]) if (!item(id)) S.cart.delete(id);
  const refresh = () => { renderStores(); renderCats(); renderPicks(); renderList(); renderBest(); syncAisleSelect(); remember(); };

  // ---------- stores bar ----------
  const storeCount = Object.fromEntries(stores.map(s => [s, deals.filter(d => d.store === s).length]));
  function renderStores() {
    const box = $('stores'); box.textContent = '';
    for (const s of stores) {
      const b = document.createElement('button'); b.type = 'button'; b.className = 'nl';
      b.setAttribute('aria-pressed', String(S.stores.has(s)));
      b.title = s; b.innerHTML = `${slogo(s)}${storeLabel(s)} <span class="n">${storeCount[s]}</span>`;
      b.onclick = () => { S.stores.has(s) ? S.stores.delete(s) : S.stores.add(s); refresh(); };
      box.append(b);
    }
    const sp = $('store-spon');
    if (S.stores.size === 1 && SP.name) { sp.hidden = false; sp.innerHTML = `at <b>${esc([...S.stores][0])}</b> · presented by <b>${esc(SP.name)}</b>`; }
    else sp.hidden = true;
  }
  $('ico-fav').onclick = () => { S.favOnly = !S.favOnly; $('ico-fav').setAttribute('aria-pressed', String(S.favOnly)); renderList(); if (S.favOnly) $('list').scrollIntoView({ behavior: 'smooth', block: 'start' }); };

  // ---------- aisle cards ----------
  function renderCats() {
    const box = $('cats'); box.textContent = '';
    const inStores = deals.filter(d => S.stores.has(d.store));
    for (const c of cats) {
      const n = inStores.filter(d => d.cat === c).length;
      const b = document.createElement('button'); b.type = 'button'; b.className = 'cat-card';
      b.setAttribute('aria-pressed', String(S.cats.has(c)));
      b.innerHTML = `<svg><use href="/icons.svg#i-${ICON[c] || 'shopping-bag'}"/></svg><span class="t">${esc(short(c))}</span><span class="n">${n}</span>`;
      b.onclick = () => { S.cats.has(c) ? S.cats.delete(c) : S.cats.add(c); refresh(); };
      box.append(b);
    }
  }
  $('cats-food').onclick = () => { S.cats = new Set(FOOD); refresh(); };
  $('cats-all').onclick = () => { S.cats = new Set(cats); refresh(); };
  $('cats-prev').onclick = () => $('cats').scrollBy({ left: -$('cats').clientWidth * .8, behavior: 'smooth' });
  $('cats-next').onclick = () => $('cats').scrollBy({ left: $('cats').clientWidth * .8, behavior: 'smooth' });

  // custom aisle dropdown: grouped Bouffe / Maison, icons, counts, multi-select mirroring the cards
  const ddBtn = $('aisle-btn'), dd = $('aisle-dd'), groupsBox = $('aisle-groups');
  function renderAisleMenu() {
    const inStores = deals.filter(d => S.stores.has(d.store));
    const count = Object.fromEntries(cats.map(c => [c, inStores.filter(d => d.cat === c).length]));
    const group = (title, list) => `<div class="dd-g"><div class="dd-gh">${title} <span class="n">${list.filter(c => S.cats.has(c)).length}/${list.length}</span></div><div class="dd-grid">` +
      list.map(c => `<button class="dd-opt" type="button" role="option" data-cat="${esc(c)}" aria-selected="${S.cats.has(c)}"><svg class="ic"><use href="/icons.svg#i-${ICON[c] || 'shopping-bag'}"/></svg><span class="t">${esc(short(c))}</span><span class="n">${count[c]}</span><span class="ck"><svg viewBox="0 0 24 24"><path d="M5 12l5 5L20 7"/></svg></span></button>`).join('') + `</div></div>`;
    groupsBox.innerHTML = group('Food', FOOD) + group('Home', cats.filter(c => NON_FOOD.has(c)));
  }
  function syncAisleSelect() {
    const same = (a, b) => a.size === b.length && b.every(x => a.has(x));
    $('aisle-label').textContent = same(S.cats, FOOD) ? 'Food' : same(S.cats, cats) ? 'All aisles' : S.cats.size === 0 ? 'No aisle' : S.cats.size === 1 ? short([...S.cats][0]) : `${S.cats.size} aisles`;
    if (!dd.hidden) renderAisleMenu();
  }
  const openDD = () => { renderAisleMenu(); dd.hidden = false; ddBtn.setAttribute('aria-expanded', 'true'); };
  const closeDD = () => { dd.hidden = true; ddBtn.setAttribute('aria-expanded', 'false'); };
  ddBtn.onclick = e => { e.preventDefault(); e.stopPropagation(); dd.hidden ? openDD() : closeDD(); };
  dd.addEventListener('click', e => {
    e.stopPropagation();  // the panel re-renders on each toggle; keep the outside-click closer from seeing a detached target
    const q = e.target.closest('[data-q]'); if (q) { S.cats = new Set(q.dataset.q === 'food' ? FOOD : q.dataset.q === 'all' ? cats : []); refresh(); return; }
    const o = e.target.closest('.dd-opt'); if (!o) return;
    const c = o.dataset.cat; S.cats.has(c) ? S.cats.delete(c) : S.cats.add(c); refresh();
  });
  document.addEventListener('click', () => { if (!dd.hidden) closeDD(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !dd.hidden) { closeDD(); ddBtn.focus(); } });
  $('search-form').onsubmit = e => { e.preventDefault(); S.q = $('q').value; renderList(); $('list').scrollIntoView({ behavior: 'smooth', block: 'start' }); };
  $('q').oninput = e => { S.q = e.target.value; renderList(); };

  // ---------- picks ("coups de cœur") ----------
  const bestIn = catSet => deals.filter(d => S.stores.has(d.store) && catSet.includes(d.cat) && d.p100 != null).sort((a, b) => a.p100 - b.p100)[0];
  function priceBits(d) {
    if (d.unit === 'ch' && d.qty > 1) return [`${d.qty} / ${money(d.price)}`, d.alt ? `ou ${money(d.alt)} ch.` : ''];
    if (d.unit === 'lb') return [money(d.price), '/lb' + (d.per_kg ? ` · ${money(d.per_kg)}/kg` : '')];
    if (d.price != null) return [money(d.price), d.unit === 'ch' ? 'ch.' : '/' + d.unit];
    return [esc(rawPrice(d)), ''];
  }
  const jumpTo = d => { $('q').value = pname(d); S.q = pname(d); S.favOnly = false; $('ico-fav').setAttribute('aria-pressed', 'false'); renderList(); $('list').scrollIntoView({ behavior: 'smooth', block: 'start' }); };
  function renderPicks() {
    const box = $('picks'); box.textContent = '';
    for (const p of PICKS) {
      const d = bestIn(p.cats);
      const b = document.createElement('button'); b.type = 'button'; b.className = 'pick' + (d ? '' : ' empty');
      if (!d) { b.innerHTML = `<div><span class="k">${p.k}</span><div class="nm">Coche un magasin</div></div>`; box.append(b); continue; }
      const [pr, un] = priceBits(d);
      b.innerHTML = `<div><span class="k">${p.k}</span><div class="nm">${esc(pname(d))}${d.brand ? ' · ' + esc(d.brand) : ''}</div>
        <div class="pr">${pr} <small>${un}</small></div><div class="st">${esc(d.store)} · ${money(d.p100)} / 100 ${d.p100u}</div></div>${thumb(d, 60, 'pthumb')}`;
      b.onclick = () => jumpTo(d);
      box.append(b);
    }
  }

  async function copyText(t, btn) { try { await navigator.clipboard.writeText(t); const o = btn.innerHTML; btn.textContent = 'Copied ✓'; setTimeout(() => btn.innerHTML = o, 1500); } catch (e) { $('note').textContent = 'Copy unavailable here, select the text manually.'; } }

  // ---------- cart ----------
  const cartQty = id => S.cart.get(id) || 0;
  const cartTotal = () => [...S.cart].reduce((t, [id, q]) => t + lineCost(item(id), q), 0);
  function ctlHTML(d) {
    const q = cartQty(d.id);
    return q ? `<div class="step"><button type="button" data-dec="${d.id}" aria-label="Less">−</button><span>${q} ${unitLabel(d)}</span><button type="button" data-inc="${d.id}" aria-label="More">+</button></div>`
             : `<button class="add" type="button" data-add="${d.id}">+ Add</button>`;
  }
  function setCart(id, q, quiet) {
    const d = item(id); if (!d) return;
    q = Math.max(0, Math.round(q));
    if (q > 0) { S.cart.set(id, q); if (byId.has(id)) S.snap[id] = { desc: d.desc, desc_en: d.desc_en, brand: d.brand, fmt: d.fmt, store: d.store, cat: d.cat, unit: d.unit, qty: d.qty, price: d.price, unit_price: d.unit_price, raw: d.raw }; }
    else { S.cart.delete(id); delete S.snap[id]; }
    if (!quiet) { S.synced = Date.now(); syncPush(); }
    for (const el of document.querySelectorAll(`.deal[data-id="${id}"]`)) { el.classList.toggle('in-cart', q > 0); el.querySelector('.cartctl').innerHTML = ctlHTML(d); }
    renderCart(); remember();
  }
  function renderCart() {
    const n = [...S.cart.values()].reduce((a, b) => a + b, 0), total = cartTotal();
    $('n-cart').textContent = S.cart.size; $('cart-top').textContent = money(total).replace(',00', '');
    $('dr-total').textContent = money(total);
    const budget = Number($('budget').value) || 0, rest = budget - total;
    const r = $('dr-rest'); r.classList.toggle('over', rest < 0);
    r.textContent = budget ? (rest >= 0 ? `Budget ${money(budget)} · ${money(rest)} left` : `Over budget by ${money(-rest)}`) : '';
    const body = $('dr-body'); body.textContent = '';
    if (!S.cart.size) { body.innerHTML = '<p class="dr-empty">Your list is empty.<br>Click "+ Add" on a deal, or "Plan my week".</p>'; return; }
    const groups = new Map();
    for (const [id, q] of S.cart) { const d = item(id); if (!groups.has(d.store)) groups.set(d.store, []); groups.get(d.store).push([d, q]); }
    for (const [store, rows] of [...groups].sort()) {
      const sub = rows.reduce((t, [d, q]) => t + lineCost(d, q), 0);
      const h = document.createElement('div'); h.className = 'dr-store'; h.innerHTML = `<span>${slogo(store)}${esc(store)}</span><span>${money(sub)}</span>`; body.append(h);
      for (const [d, q] of rows) {
        const row = document.createElement('div'); row.className = 'dr-row';
        row.innerHTML = `${thumb(d, 44, 'thumb')}<div><div class="nm">${esc(pname(d))}</div><div class="sub">${esc([d.brand, d.fmt].filter(Boolean).join(' · '))} · ${esc(rawPrice(d))}${esc(weightHint(d))}${d.expired ? ' · <em>past flyer</em>' : ''}</div></div>
          <div><div class="step"><button type="button" data-dec="${d.id}">−</button><span>${q} ${unitLabel(d)}</span><button type="button" data-inc="${d.id}">+</button></div><div class="pr">${money(lineCost(d, q))}</div></div>`;
        body.append(row);
      }
    }
  }
  function cartText() {
    const lines = [`My grocery list, ${SITE.name || 'Panier de la semaine'} (${D.snapshot})`];
    const groups = new Map();
    for (const [id, q] of S.cart) { const d = item(id); if (!groups.has(d.store)) groups.set(d.store, []); groups.get(d.store).push([d, q]); }
    for (const [store, rows] of [...groups].sort()) {
      lines.push('', store.toUpperCase());
      for (const [d, q] of rows) lines.push(`- ${pname(d)}${d.brand ? ' · ' + d.brand : ''}${d.fmt ? ' · ' + d.fmt : ''} : ${q} ${unitLabel(d)}${weightHint(d)} at ${rawPrice(d)} = ${money(lineCost(d, q))}`);
    }
    lines.push('', `Total: ${money(cartTotal())}`);
    return lines.join('\n');
  }
  const openCart = () => { $('ov').hidden = false; $('drawer').hidden = false; renderCart(); };
  const closeCart = () => { $('ov').hidden = true; $('drawer').hidden = true; };
  $('ico-cart').onclick = openCart; $('dr-close').onclick = closeCart; $('ov').onclick = closeCart;
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeCart(); });
  $('dr-clear').onclick = () => { for (const id of [...S.cart.keys()]) setCart(id, 0, true); S.synced = Date.now(); renderCart(); remember(); syncPush(); };
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-add],[data-inc],[data-dec]'); if (!b) return;
    if (b.dataset.add) { const d = byId.get(Number(b.dataset.add)); setCart(d.id, cartQty(d.id) + (Number(b.dataset.qty) || 1)); }
    else if (b.dataset.inc) { const id = Number(b.dataset.inc); setCart(id, cartQty(id) + 1); }
    else if (b.dataset.dec) { const id = Number(b.dataset.dec); setCart(id, cartQty(id) - 1); }
  });

  // ---------- cart sync: a key (PANIER-XXXX-XXXX) stored server-side, remembered per device, QR / link / email to move it ----------
  const CART_API = SITE.cart_api || '';
  let syncCaps = null, pushTimer = null;
  const st = (msg, err) => { const e = $('sync-st'); e.textContent = msg || ''; e.classList.toggle('err', !!err); };
  const api = (body) => fetch(CART_API, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
  const payload = () => ({ cart: [...S.cart].map(([id, q]) => [id, q]), fav: [...S.fav], budget: Number($('budget').value) || null, people: Number($('people').value) || null, updated: S.synced });
  function syncPush() {
    if (!S.key || !syncCaps?.enabled) { remember(); return; }
    clearTimeout(pushTimer);
    pushTimer = setTimeout(async () => {
      try { const r = await api({ action: 'put', key: S.key, ...payload() }); st(r.ok ? 'Synced ✓' : 'Not synced', !r.ok); }
      catch { st('Offline, will sync again', true); }
      remember();
    }, 800);
  }
  async function syncPull(key, { adopt } = {}) {
    try {
      const r = await api({ action: 'get', key });
      if (r.status === 404) { if (adopt) { S.key = key; S.synced = Date.now(); syncPush(); renderSync(); return true; } st('Key not found', true); return false; }
      if (!r.ok) { st('Sync error', true); return false; }
      const rec = await r.json();
      if (adopt || (rec.updated || 0) >= (S.synced || 0)) {   // server copy is newer (or this device just adopted the key)
        S.cart = new Map((rec.cart || []).filter(([id, q]) => q > 0));
        S.fav = new Set(rec.fav || []); S.synced = rec.updated || Date.now();
        for (const id of [...S.cart.keys()]) if (!item(id)) S.cart.delete(id);
        for (const id of S.cart.keys()) { const d = byId.get(id); if (d) S.snap[id] = { desc: d.desc, desc_en: d.desc_en, brand: d.brand, fmt: d.fmt, store: d.store, unit: d.unit, qty: d.qty, unit_price: d.unit_price, raw: d.raw }; }
        if (rec.budget) $('budget').value = rec.budget; if (rec.people) $('people').value = rec.people;
      } else syncPush();                                          // local copy is newer → push it
      S.key = key; remember(); renderCart(); renderList(); renderSync(); st('Synced ✓'); return true;
    } catch { st('Offline', true); return false; }
  }
  function renderSync() {
    const box = $('sync'); if (!syncCaps?.enabled) { box.hidden = true; return; }
    box.hidden = false; $('sync-off').hidden = !!S.key; $('sync-on').hidden = !S.key;
    if (!S.key) return;
    const link = `${location.origin}${location.pathname}#k=${S.key}`;
    $('sync-code').textContent = S.key; $('sync-link').textContent = link; $('sync-link').href = link;
    $('sync-mail').hidden = !syncCaps.email;
    const q = $('sync-qrbox'); q.textContent = '';
    if (window.QRCode) new QRCode(q, { text: link, width: 104, height: 104, correctLevel: QRCode.CorrectLevel.M });
  }
  $('sync-new').onclick = async () => {
    try { const r = await api({ action: 'new' }); const { key } = await r.json(); S.key = key; S.synced = Date.now(); remember(); renderSync(); syncPush(); }
    catch { st('Cannot create a key right now', true); }
  };
  $('sync-have').onclick = () => { $('sync-form').hidden = !$('sync-form').hidden; $('sync-key').focus(); };
  $('sync-form').onsubmit = e => { e.preventDefault(); const k = $('sync-key').value.toUpperCase().replace(/[^A-Z0-9]/g, ''); if (/^PANIER[A-Z2-9]{8}$/.test(k)) syncPull(`PANIER-${k.slice(6, 10)}-${k.slice(10)}`, { adopt: true }); else st('Format: PANIER-XXXX-XXXX', true); };
  $('sync-copy').onclick = e => copyText(S.key, e.currentTarget);
  $('sync-forget').onclick = () => { S.key = null; remember(); renderSync(); st(''); };
  $('sync-mail').onsubmit = async e => {
    e.preventDefault(); const email = $('sync-email').value.trim();
    try { const r = await api({ action: 'email', key: S.key, email }); st(r.ok ? 'Email sent ✓' : r.status === 429 ? 'Too many emails, try again later' : 'Could not send', !r.ok); }
    catch { st('Offline', true); }
  };
  (async () => {
    if (!CART_API) return;
    try { syncCaps = await fetch(CART_API).then(r => r.json()); } catch { syncCaps = null; }
    const m = location.hash.match(/[#&]k=(PANIER-?[A-Z2-9]{4}-?[A-Z2-9]{4})/i);
    if (m && syncCaps?.enabled) { history.replaceState(null, '', location.pathname + location.search); await syncPull(m[1].toUpperCase().replace(/^PANIER-?([A-Z2-9]{4})-?([A-Z2-9]{4})$/, 'PANIER-$1-$2'), { adopt: true }); openCart(); }
    else if (S.key && syncCaps?.enabled) syncPull(S.key);
    renderSync();
  })();

  // ---------- products ----------
  const SHOW = 10;
  function dealCard(d) {
    const sub = [d.brand, d.fmt].filter(Boolean).join(' · ');
    const note = d.note && !/Voir variétés/i.test(d.note) ? `, ${pnote(d)}` : '';
    const [pr, un] = priceBits(d);
    return `<div class="deal${cartQty(d.id) ? ' in-cart' : ''}" data-id="${d.id}">${thumb(d, 80, 'thumb')}
      <button class="fav" type="button" aria-label="Like" aria-pressed="${S.fav.has(d.id)}"><svg class="i"><use href="/icons.svg#i-heart"/></svg></button>
      <span class="tag">${slogo(d.store)}${esc(d.store)}</span><div class="dn">${esc(pname(d))}</div><div class="ds">${esc(sub + note)}</div>
      <div class="dp"><b>${pr}</b><small>${un}</small></div>
      ${d.p100 != null ? `<div class="d100">${money(d.p100)} / 100 ${d.p100u}</div>` : ''}
      ${d.end && d.end !== wE ? `<div class="ends">Jusqu'au ${fmtDate(d.end)}</div>` : ''}
      <div class="cartctl">${ctlHTML(d)}</div></div>`;
  }
  function filtered() {
    const q = norm(S.q);
    const rows = deals.filter(d => (S.favOnly ? S.fav.has(d.id) : (S.stores.has(d.store) && S.cats.has(d.cat))) &&
      (!q || norm(d.desc + ' ' + d.brand + ' ' + d.note + ' ' + (d.desc_en || '')).includes(q)));
    const by = {
      price: (a, b) => nz(a.unit_price) - nz(b.unit_price),
      p100: (a, b) => nz(a.p100) - nz(b.p100) || nz(a.unit_price) - nz(b.unit_price),
      name: (a, b) => a.desc.localeCompare(b.desc, 'fr'),
      store: (a, b) => a.store.localeCompare(b.store) || nz(a.unit_price) - nz(b.unit_price),
    }[S.sort];
    return rows.sort(by);
  }
  function renderList() {
    const rows = filtered(); const box = $('list'); box.textContent = '';
    $('count').textContent = S.favOnly ? `My favourites · ${rows.length}` : `${rows.length} deals`;
    $('n-fav').textContent = S.fav.size;
    if (!rows.length) { box.innerHTML = `<p class="empty">${S.favOnly ? 'No favourites yet, click the heart on a deal.' : 'Nothing here, check a store or an aisle.'}</p>`; return; }
    const groups = new Map();
    for (const d of rows) { if (!groups.has(d.cat)) groups.set(d.cat, []); groups.get(d.cat).push(d); }
    const frag = document.createDocumentFragment();
    const expandAll = !!S.q.trim() || S.favOnly;
    for (const [cat, list] of [...groups].sort((a, b) => catRank(a[0]) - catRank(b[0]))) {
      const open = expandAll || S.open.has(cat);
      const shown = open ? list : list.slice(0, SHOW);
      const sec = document.createElement('div'); sec.className = 'aisle';
      sec.innerHTML = `<div class="aisle-h"><h3 id="aisle-${norm(cat).replace(/[^a-z0-9]+/g, '-')}">${esc(catLabel(cat))}</h3><span class="n">${list.length}</span></div><div class="grid">${shown.map(dealCard).join('')}</div>`;
      if (list.length > SHOW && !expandAll) {
        const m = document.createElement('button'); m.type = 'button'; m.className = 'lnk more';
        m.innerHTML = open ? 'Show less' : `See all ${list.length} <svg class="i"><use href="/icons.svg#i-chevron-right"/></svg>`;
        m.onclick = () => { open ? S.open.delete(cat) : S.open.add(cat); renderList(); };
        sec.querySelector('.aisle-h').append(m);
      }
      frag.append(sec);
    }
    box.append(frag);
  }
  $('list').addEventListener('click', e => {
    const b = e.target.closest('.fav'); if (!b) return;
    const id = Number(b.closest('.deal').dataset.id);
    S.fav.has(id) ? S.fav.delete(id) : S.fav.add(id);
    b.setAttribute('aria-pressed', String(S.fav.has(id))); $('n-fav').textContent = S.fav.size; remember();
    if (S.favOnly && !S.fav.has(id)) renderList();
  });
  $('sort').onchange = e => { S.sort = e.target.value; renderList(); };

  // ---------- best protein card ----------
  function renderBest() {
    const d = bestIn(["Viandes", "Volailles", "Fruits de mer - Poissons"]);
    const th = $('best-thumb');
    if (!d) { $('best-price').textContent = '·'; $('best-name').textContent = 'Check a store'; $('best-store').textContent = ''; th.hidden = true; return; }
    const [pr, un] = priceBits(d);
    $('best-price').innerHTML = `${pr}<small> ${un}</small>`;
    $('best-name').textContent = pname(d) + (d.brand ? ` · ${d.brand}` : '');
    $('best-store').textContent = `${d.store} · ${money(d.p100)} / 100 ${d.p100u}` + (d.fmt ? ` · ${d.fmt}` : '');
    $('best-jump').onclick = () => jumpTo(d);
    if (A && d.img != null) { th.outerHTML = thumb(d, 150, 'pthumb').replace('class="pthumb', 'id="best-thumb" class="pthumb'); } else th.hidden = true;
  }

  // ---------- planner inputs ----------
  const H = D.household || {};
  $('budget').value = H.budget ?? 100; $('people').value = H.people ?? 1; $('meals').value = H.meals || '7 soupers';
  $('notes').value = [H.diet, ...(H.avoid || []).map(a => 'sans ' + a), ...(H.likes || [])].filter(Boolean).join(' · ');
  $('budget').oninput = () => { renderCart(); S.synced = Date.now(); syncPush(); };
  $('people').oninput = () => { S.synced = Date.now(); syncPush(); };
  $('opt-toggle').onclick = () => { const o = $('opts'); o.hidden = !o.hidden; $('opt-toggle').setAttribute('aria-expanded', String(!o.hidden)); };
  const params = () => ({
    budget: Number($('budget').value) || H.budget || 100, people: Number($('people').value) || 1,
    meals: $('meals').value.trim(), notes: $('notes').value.trim(), stores: [...S.stores], lang: S.lang,
    favorites: [...new Set([...S.fav, ...S.cart.keys()])],
  });

  // ---------- anonymous telemetry: what people plan (no cookie, no account; DNT respected) ----------
  const track = (kind, extra) => {
    if (!SITE.telemetry_api || navigator.doNotTrack === '1' || navigator.globalPrivacyControl) return;
    const o = params();
    const body = JSON.stringify({ source: window.claude ? 'artifact' : 'site', kind, budget: o.budget, people: o.people, lang: o.lang, stores: o.stores, ...extra });
    try {
      if (!(navigator.sendBeacon && navigator.sendBeacon(SITE.telemetry_api, new Blob([body], { type: 'application/json' }))))
        fetch(SITE.telemetry_api, { method: 'POST', headers: { 'content-type': 'application/json' }, body, keepalive: true }).catch(() => {});
    } catch (e) {}
  };
  $('copy-install').onclick = e => copyText($('install-cmd').textContent, e.currentTarget);

  // ---------- no-AI planner: fill a budget with the best-value deals, then suggest meals ----------
  const GROUPS = [
    { k: 'Proteins', share: .36, max: p => 3 + Math.ceil(p / 2), cats: ['Viandes', 'Volailles', 'Fruits de mer - Poissons', 'Charcuterie'], skip: /bouillon|fond de|sauce/i },
    { k: 'Fruits & vegetables', share: .25, max: p => 6 + Math.ceil(p / 2), cats: ['Fruits - Légumes - Noix'], split: null },
    { k: 'Dairy & eggs', share: .12, max: () => 4, cats: ['Produits laitiers - Glaces'], plus: d => d.cat === 'Pâtes - Farines - Oeufs' && /oeuf/i.test(d.desc), skip: /glac|sorbet|dessert|popsicle|fouett|cr[ée]mier|colorant|café|cafe|crème (10|15|35)|creme (10|15|35)/i },
    { k: 'Pantry', share: .13, max: () => 5, cats: ['Conserves - Prêt-à-manger - Soupes', 'Pâtes - Farines - Oeufs', 'Céréales - Gruau - Riz', 'Condiments - Huiles - Sauces'], skip: /oeuf/i },
    { k: 'Bakery', share: .05, max: () => 2, cats: ['Boulangerie - Pâtisserie'], skip: /gâteau|tarte|beigne|muffin|biscuit/i },
    { k: 'Frozen', share: .04, max: () => 2, cats: ['Aliments surgelés'], skip: /glac|dessert|pizza/i },
    { k: 'Extras', share: .05, max: () => 2, cats: ['Biscuits - Collations - Friandises', 'Boissons - Eau - Jus', 'Café - Thés - Tisanes', 'Confitures - Tartinades - Sirops'], skip: /d[ée]min[ée]ralis|distill|glaçons|glacons|gomme|bonbon/i },
  ];
  const DISHES = [
    [/poulet.*entier|poulets entiers/i, ['Roast chicken with vegetables', 'Chicken noodle soup with the leftovers']],
    [/poitrine|haut.? de cuisse|pilon|cuisse|poulet/i, ['Baked chicken and rice', 'Chicken fajitas', 'Chicken and vegetable bowls']],
    [/dinde/i, ['Roast turkey', 'Turkey sandwiches']],
    [/boeuf hach|bœuf hach|veau hach|agneau hach/i, ['Spaghetti sauce', 'Tacos', 'Homemade burgers']],
    [/bifteck|steak|faux-filet|contre-filet|surlonge/i, ['Steak and potatoes', 'Beef and vegetable stir-fry']],
    [/palette|bas de palette|rôti de bœuf|roti de boeuf|bœuf à ragoût|boeuf à ragoût|cubes de b/i, ['Slow-cooker braised beef', 'Beef stew']],
    [/longe|côtelette|cotelette|rôti de porc|roti de porc|filet de porc/i, ['Pork roast with root vegetables', 'Ginger pork stir-fry', 'Pork sandwiches']],
    [/épaule|epaule|picnic|effiloch/i, ['Slow-cooker pulled pork', 'Pulled pork sandwiches']],
    [/côtes|cotes levées|flanc/i, ['Oven-baked ribs']],
    [/saucisse/i, ['Grilled sausages and vegetables', 'Sausage pasta']],
    [/bacon|jambon|lardons/i, ['Breakfast for dinner: eggs, bacon, toast', 'Ham quiche']],
    [/saumon|truite/i, ['Baked salmon and vegetables', 'Salmon rice bowls']],
    [/crevette/i, ['Garlic shrimp pasta', 'Shrimp stir-fry']],
    [/tilapia|morue|aiglefin|sole|poisson|pangasius|goberge/i, ['Homemade breaded fish', 'Fish tacos']],
    [/thon/i, ['Tuna pasta', 'Tuna sandwiches']],
    [/tofu/i, ['General Tao tofu', 'Tofu and vegetable stir-fry']],
    [/lentille|pois chiche|haricot|légumineuse/i, ['Veggie chili', 'Lentil curry']],
    [/oeuf|œuf/i, ['Vegetable omelette', 'Frittata']],
    [/agneau/i, ['Lamb meatballs', 'Braised lamb']],
    [/veau/i, ['Veal cutlets', 'Veal parmigiana']],
    [/canard/i, ['Roast duck']],
    [/charcut|salami|pepperoni|prosciutto/i, ['Homemade pizza', 'Charcuterie board and salad']],
  ];
  const FRUIT = /fruit|pomme(?!s? de terre)|banane|raisin|orange|clémentine|clementine|fraise|bleuet|framboise|melon|ananas|mangue|poire|kiwi|pêche|peche|prune|cerise|citron|lime|avocat|noix|amande|arachide/i;
  GROUPS[1].split = FRUIT;
  const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
  const STOP = new Set(['de', 'du', 'des', 'la', 'le', 'les', 'et', 'a', 'au', 'aux', 'en', 'frais', 'fraiche', 'fraiches', 'surgele', 'surgeles', 'surgelee', 'format', 'econo', 'club', 'avec', 'sans', 'os', 'desossee', 'desosse', 'entier', 'entiers', 'le', 'un', 'une', 'ou', 'the', 'and']);
  const ANIMAL = /\b(poulet|dinde|dindon|porc|boeuf|veau|agneau|saumon|truite|crevette|tilapia|morue|aiglefin|pangasius|goberge|thon|tofu|jambon|bacon|saucisse|bologne|salami|pepperoni|canard|lapin|steak|bifteck)/;
  // One pick per protein type (porc, poulet…) or per product family (lait, courge, sucre…): keeps the basket varied.
  const kindKey = d => { const n = norm(d.desc).replace(/[^a-z\s]/g, ' '); const a = n.match(ANIMAL); if (a) return a[1].replace(/s$/, ''); return n.split(/\s+/).filter(w => w.length > 2 && !STOP.has(w))[0] || n; };
  // Realistic package sizes: 1.5 lb of meat for one person, scaling with the household.
  const r5 = x => Math.round(x * 2) / 2;
  const WHOLE = /entier|entière|dindon|dinde/i;
  // quantities are packages / units; a weight-priced item is one package of estimated weight (estLb)
  const planQty = (d, P) => (d.unit === 'ch' && d.qty > 1) ? d.qty : (byWeight(d) && !WHOLE.test(d.desc) && estLb(d) < 1.2 && P >= 3) ? 2 : 1;
  const stepOf = d => (d.unit === 'ch' && d.qty > 1) ? d.qty : 1;
  const maxQ = (d, P) => (d.unit === 'ch' && d.qty > 1) ? d.qty * Math.ceil(P / 2) : WHOLE.test(d.desc) ? Math.ceil(P / 3) : byWeight(d) ? Math.ceil(P / 2) + (estLb(d) < 1.2 ? 1 : 0) : 1 + Math.ceil(P / 3);
  const interleave = (a, b) => { const out = []; for (let i = 0; i < Math.max(a.length, b.length); i++) { if (a[i]) out.push(a[i]); if (b[i]) out.push(b[i]); } return out; };

  function planBudget(o) {
    const B = o.budget, P = o.people, target = B * .95;
    const pool = deals.filter(d => S.stores.has(d.store) && !NON_FOOD.has(d.cat) && d.price != null);
    const picks = [], used = new Set(); let total = 0;
    const take = (d, q, g) => { picks.push({ d, q, g, cost: lineCost(d, q) }); used.add(kindKey(d)); total += lineCost(d, q); };
    // must-haves first: cart + favourites at the chosen stores
    for (const id of new Set([...S.cart.keys(), ...S.fav])) { const d = byId.get(id); if (d && S.stores.has(d.store) && !used.has(kindKey(d))) take(d, S.cart.get(id) || planQty(d, P), 'My picks'); }
    const value = (a, b) => nz(a.p100) - nz(b.p100) || nz(a.unit_price) - nz(b.unit_price);
    const cands = g => { const c = pool.filter(d => (g.cats.includes(d.cat) || (g.plus && g.plus(d))) && !(g.skip && g.skip.test(d.desc + ' ' + d.note))).sort(value);
      return g.split ? interleave(c.filter(d => !g.split.test(d.desc)), c.filter(d => g.split.test(d.desc))) : c; };
    const capItems = 16 + 3 * P;
    for (const g of GROUPS) {
      const alloc = target * g.share; let spent = picks.filter(p => p.g === g.k).reduce((t, p) => t + p.cost, 0), n = 0;
      for (const d of cands(g)) {
        if (n >= g.max(P) || spent >= alloc * .9 || picks.length >= capItems) break;
        const q = planQty(d, P), c = lineCost(d, q);
        if (used.has(kindKey(d)) || c > alloc * 1.25 || total + c > B) continue;
        take(d, q, g.k); spent += c; n++;
      }
    }
    // 1) grow quantities of what was picked, within realistic per-person caps, to use each group's allocation
    const grow = (gp, limit) => { for (let round = 0; round < 8; round++) { let grew = false;
      for (const p of gp) { const st = stepOf(p.d), c = lineCost(p.d, st);
        if (p.q + st <= maxQ(p.d, P) && limit() >= c && total + c <= target) { p.q += st; p.cost += c; total += c; grew = true; } }
      if (!grew) break; } };
    const growGroups = () => { for (const g of GROUPS) { const gp = picks.filter(p => p.g === g.k); const spent = () => gp.reduce((t, p) => t + p.cost, 0); grow(gp, () => target * g.share - spent()); } };
    growGroups();
    // 2) money left → more kinds (protein, produce, dairy, pantry, in that order), never a second of the same family
    if (total < target * .9) for (const g of GROUPS.slice(0, 4)) for (const d of cands(g)) {
      if (picks.length >= capItems || target - total < 3) break;
      const q = planQty(d, P), c = lineCost(d, q);
      if (used.has(kindKey(d)) || total + c > target) continue;
      take(d, q, g.k);
    }
    // 3) last pass: grow protein & produce with whatever is left
    growGroups(); grow(picks.filter(p => ['Proteins', 'Fruits & vegetables', 'My picks'].includes(p.g)), () => target - total);
    // meal ideas from the proteins picked
    const nMeals = Math.min(14, Math.max(1, parseInt(o.meals) || 7));
    const proteins = picks.filter(p => ['Proteins', 'My picks'].includes(p.g) && DISHES.some(([re]) => re.test(p.d.desc)));
    const produce = picks.filter(p => p.g === 'Fruits & vegetables' && !FRUIT.test(p.d.desc));
    const meals = [];
    for (let i = 0; i < nMeals; i++) {
      const p = proteins.length ? proteins[i % proteins.length] : null;
      const dishes = p ? (DISHES.find(([re]) => re.test(p.d.desc)) || [null, ['Simple supper']])[1] : ['Pantry pasta'];
      const dish = dishes[Math.floor(i / Math.max(1, proteins.length)) % dishes.length];
      const side = produce.length ? produce[i % produce.length].d.desc : '';
      meals.push({ day: DAYS[i % 7] + (i >= 7 ? ' (2)' : ''), dish, with: p ? `${pname(p.d)} @ ${p.d.store}` : '', side });
    }
    return { picks, total, meals, B, P };
  }
  function renderPlan(r) {
    const groups = new Map();
    for (const p of r.picks) { if (!groups.has(p.d.store)) groups.set(p.d.store, []); groups.get(p.d.store).push(p); }
    let h = `<div class="sum">${money(r.total)} of <b>${money(r.B)}</b> · ${r.picks.length} items · ${[...groups.keys()].sort().join(', ')} · ${r.P} ${r.P > 1 ? 'people' : 'person'}</div>`;
    h += `<h3>Meal ideas</h3><ul class="meals">` + r.meals.map(m => `<li><span class="d">${m.day}</span><span><span class="m">${esc(m.dish)}</span>${m.side ? ` <span class="w">with ${esc(m.side)}</span>` : ''}${m.with ? `<br><span class="w">${esc(m.with)}</span>` : ''}</span></li>`).join('') + `</ul>`;
    h += `<h3>List by store</h3>`;
    for (const [store, rows] of [...groups].sort()) {
      const sub = rows.reduce((t, p) => t + p.cost, 0);
      h += `<div class="tbl"><table><thead><tr><th>${slogo(store)}${esc(store)}</th><th>Qty</th><th>Price</th><th></th></tr></thead><tbody>` +
        rows.map(p => `<tr><td>${esc(pname(p.d))}${p.d.brand ? ' · ' + esc(p.d.brand) : ''}${p.d.fmt ? ' <small>' + esc(p.d.fmt) + '</small>' : ''}<br><small>${esc(p.g)} · ${esc(rawPrice(p.d))}${esc(weightHint(p.d))}</small></td><td>${p.q} ${unitLabel(p.d)}</td><td>${money(p.cost)}</td><td><button class="add" type="button" data-add="${p.d.id}" data-qty="${p.q}">+ Add</button></td></tr>`).join('') +
        `</tbody><tfoot><tr><td colspan="2">Subtotal ${esc(store)}</td><td colspan="2">${money(sub)}</td></tr></tfoot></table></div>`;
    }
    h += `<p class="foot-note">Selection computed without AI from the best flyer prices per 100 g. Quantities are units or packages; for items sold by weight the cost assumes a typical package (weight shown). Staples (${(H.staples || []).slice(0, 6).join(', ')}…) are assumed to be on hand.</p>`;
    return h;
  }
  let lastPlan = null;
  $('go').onclick = () => {
    const o = params(); lastPlan = planBudget(o);
    $('plan-title').textContent = `Suggested basket for ${money(o.budget).replace(/[.,]00/, '')}`;
    $('sent').textContent = ''; $('plan').innerHTML = renderPlan(lastPlan); $('note').textContent = '';
    $('add-all').hidden = !lastPlan.picks.length; $('stop').hidden = true; $('again').hidden = true; $('copy').hidden = true;
    $('plan-sec').hidden = false; $('plan-sec').scrollIntoView({ behavior: 'smooth', block: 'start' });
    track('basket', { total: lastPlan.total, items: lastPlan.picks.map(p => ({ id: p.d.id, qty: p.q })) });
  };
  $('add-all').onclick = () => { if (!lastPlan) return; for (const p of lastPlan.picks) setCart(p.d.id, Math.max(cartQty(p.d.id), p.q)); openCart();
    track('cart', { total: cartTotal(), items: [...S.cart].map(([id, qty]) => ({ id, qty })) }); };

  // ---------- optional: detailed menu by Claude (artifact viewer or the site API) ----------
  let mode = null, sampleFn = null, ctl = null, lastText = '';
  const plan = $('plan'), note = $('note');
  const COPY = {
    not_granted: 'You declined Claude access for this page.', sampling_disabled: 'Claude is not available on this account.',
    rate_limited: 'Hourly limit reached, try again a bit later.', daily_cap: 'The Claude menu reached its daily limit. The suggested basket still works!',
    session_expired: 'Sign in to Claude again, then retry.', refused: 'Claude declined this request. Change the notes and retry.',
    empty_completion: 'Empty answer, simplify the request.', prompt_too_large: 'Too many deals for one request, uncheck some stores.',
    upstream_error: 'Network interruption, retry.',
  };
  function setRunning(on) {
    $('go-ai').disabled = on; $('go-ai').lastChild.textContent = on ? ' Claude is thinking…' : ' Detailed menu by Claude';
    $('stop').hidden = !on; $('again').hidden = on || !lastText; $('copy').hidden = on || !lastText;
  }
  function startAI() {
    ctl = new AbortController(); note.textContent = ''; lastText = ''; setRunning(true); $('add-all').hidden = true;
    $('plan-title').textContent = 'This week\'s menu by Claude';
    $('plan-sec').hidden = false; plan.innerHTML = '<p class="thinking">Claude is thinking</p>';
    $('plan-sec').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  function endAI(text, err) {
    lastText = text || ''; plan.innerHTML = lastText ? md(lastText) : '';
    if (lastText && !err) track('ai', { items: [...new Set([...S.cart.keys(), ...S.fav])].map(id => ({ id, qty: cartQty(id) || 1 })) });
    if (!lastText) $('plan-sec').hidden = true;
    if (err) note.textContent = COPY[err] || COPY.upstream_error;
    setRunning(false); ctl = null;
  }
  async function runSample(regenerate) {
    const p = buildPrompt(D, params()); $('sent').textContent = `${p.n} deals · ${p.stores.join(', ')}`; startAI();
    try {
      const { text, truncated } = await sampleFn(p.system + '\n\n' + p.user, { signal: ctl.signal, cache: regenerate ? false : true, modelTier: 'default',
        onText: ({ text }) => { lastText = text; plan.innerHTML = md(text); } });
      endAI(text); if (truncated) note.textContent = 'Answer cut short, reduce the number of stores or meals.';
    } catch (e) {
      endAI(e.text, e.code === 'cancelled' ? null : e.code);
      if (['not_granted', 'sampling_disabled', 'not_declared', 'capability_disabled', 'capability_removed'].includes(e.code)) { sampleFn = null; mode = null; $('go-ai').hidden = true; }
    }
  }
  async function runApi() {
    const p = buildPrompt(D, params()); $('sent').textContent = `${p.n} deals · ${p.stores.join(', ')}`; startAI();
    let text = '';
    try {
      const res = await fetch(SITE.plan_api, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(params()), signal: ctl.signal });
      if (!res.ok) { let code = 'upstream_error'; try { code = (await res.json()).error || code; } catch {} if (code === 'planner_disabled') { mode = null; $('go-ai').hidden = true; } return endAI('', code); }
      const reader = res.body.getReader(), dec = new TextDecoder();
      for (;;) { const { value, done } = await reader.read(); if (done) break; text += dec.decode(value, { stream: true }); plan.innerHTML = md(text); }
      endAI(text);
    } catch (e) { endAI(text, e.name === 'AbortError' ? null : 'upstream_error'); }
  }
  const runAI = regenerate => mode === 'sample' ? runSample(regenerate) : mode === 'api' ? runApi() : null;
  $('go-ai').onclick = () => runAI(false);
  $('again').onclick = () => runAI(true);
  $('stop').onclick = () => ctl?.abort();
  $('copy').onclick = e => copyText(lastText, e.currentTarget);
  $('dr-copy').onclick = e => copyText(cartText(), e.currentTarget);
  (async () => {
    const fn = await (window.claude && typeof window.claude.use === 'function' ? window.claude.use('sample') : Promise.resolve(null)).catch(() => null);
    if (fn) { sampleFn = fn; mode = 'sample'; $('go-ai').hidden = false; return; }
    if (SITE.plan_api) {
      try { const h = await fetch(SITE.plan_api).then(r => r.json()); if (h.enabled) { mode = 'api'; $('go-ai').hidden = false; } } catch {}
    }
  })();

  // ---------- tiny markdown (headings, tables, lists, bold/em/code) ----------
  function inline(s) {
    return esc(s).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/(^|[\s(])\*(?!\s)([^*]+?)\*(?=[\s).,;:!?]|$)/g, '$1<em>$2</em>');
  }
  function md(src) {
    const lines = src.split('\n'); const out = []; let i = 0, para = [], list = null;
    const flushP = () => { if (para.length) { out.push('<p>' + inline(para.join(' ')) + '</p>'); para = []; } };
    const flushL = () => { if (list) { out.push('<ul>' + list.map(x => '<li>' + inline(x) + '</li>').join('') + '</ul>'); list = null; } };
    const cells = r => r.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
    while (i < lines.length) {
      const l = lines[i];
      if (/^\s*\|/.test(l)) {
        flushP(); flushL(); const rows = [];
        while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(lines[i++]);
        const body = rows.filter(r => !/^\s*\|?\s*:?-{2,}/.test(r));
        if (body.length) {
          const h = cells(body[0]);
          let t = '<div class="tbl"><table><thead><tr>' + h.map(c => '<th>' + inline(c) + '</th>').join('') + '</tr></thead><tbody>';
          for (const r of body.slice(1)) t += '<tr>' + cells(r).map(c => '<td>' + inline(c) + '</td>').join('') + '</tr>';
          out.push(t + '</tbody></table></div>');
        }
        continue;
      }
      let m;
      if ((m = l.match(/^(#{1,4})\s+(.*)/))) { flushP(); flushL(); const lv = Math.min(m[1].length + 1, 4); out.push(`<h${lv}>${inline(m[2])}</h${lv}>`); i++; continue; }
      if ((m = l.match(/^\s*[-*•]\s+(.*)/)) || (m = l.match(/^\s*\d+[.)]\s+(.*)/))) { flushP(); (list || (list = [])).push(m[1]); i++; continue; }
      if (/^\s*-{3,}\s*$/.test(l)) { flushP(); flushL(); out.push('<hr>'); i++; continue; }
      if (!l.trim()) { flushP(); flushL(); i++; continue; }
      flushL(); para.push(l.trim()); i++;
    }
    flushP(); flushL(); return out.join('\n');
  }

  refresh(); renderCart();
})();
