"use strict";
const $ = (selector) => document.querySelector(selector);
const params = new URLSearchParams(location.search);
const shopRoute = location.pathname.match(/^\/s\/([a-z0-9-]{1,64})\/?$/);
const slug = shopRoute?.[1] || params.get("slug") || "";
const orderPage = /^\/status(?:\.html)?\/?$/.test(location.pathname);
const shopPath = `/s/${encodeURIComponent(slug)}`;
if (!orderPage && /^[a-z0-9-]{1,64}$/.test(slug) && (params.has("slug") || location.pathname !== shopPath)) {
  params.delete("slug");
  history.replaceState(null, "", shopPath + (params.size ? `?${params}` : "") + location.hash);
}
const preview = !slug && (!orderPage || params.get("id") === "SAMPLE");
const base = `${window.RIBBON_API}/store/${encodeURIComponent(slug)}`;
const modal = $("dialog");
const cart = new Map();
let hindi = localStorage.getItem("ribbon-language") === "hi";
let shop,
  selected,
  audio,
  timer,
  receipt,
  requestId,
  lastPayload,
  busy = false;
const tr = (en, hi) => (hindi ? hi : en);
const money = (n) => "₹" + n.toLocaleString("en-IN");
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const fmt = (iso, options = { day: "numeric", month: "short" }) =>
  new Date(iso + "T12:00:00Z").toLocaleDateString(tr("en-IN", "hi-IN"), {
    ...options,
    timeZone: "Asia/Kolkata",
  });
const paths = {
  bag: "M4 7h16l1 14H3L4 7ZM8 9V6a4 4 0 0 1 8 0v3",
  plus: "M5 12h14M12 5v14",
  close: "M6 6l12 12M6 18 18 6",
  share: "M12 15V3M7 8l5-5 5 5M5 11H3v10h18V11h-2",
  play: "M5 3l15 9-15 9Z",
  pause: "M5 4h4v16H5ZM15 4h4v16h-4Z",
  calendar: "M3 5h18v16H3ZM3 10h18M8 3v4M16 3v4M8 15h1m4 0h2",
  down: "m6 9 6 6 6-6",
  arrow: "M3 12h17m-6-6 6 6-6 6",
  globe: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM2 12h20M12 2Q3 12 12 22Q21 12 12 2",
};
const icon = (name) => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[name]}"/></svg>`;

function sample() {
  const day = new Date(Date.now() + 19800000);
  const products = [
    [
      0,
      "Chocolate Truffle Cake",
      650,
      "500 g",
      8,
      "Silky chocolate ganache, soft sponge and a crown of swirls.",
    ],
    [
      1,
      "Choco Chip Cookies",
      200,
      "Box of 6",
      12,
      "Crisp edges, a chewy middle and plenty of dark chocolate chips.",
      250,
    ],
    [
      10,
      "Strawberry Cupcakes",
      380,
      "Box of 4",
      3,
      "Vanilla sponge topped with strawberry buttercream and a white chocolate drizzle.",
    ],
    [2, "Fudge Brownies", 320, "Box of 4", 8, "Dense, dark and gooey, with a little sea salt."],
    [4, "Mocha Slice", 180, "2 slices", 5, "Soft layers of chocolate sponge and coffee cream."],
    [7, "Confetti Cupcakes", 350, "Box of 4", 9, "A little celebration in every vanilla cupcake."],
    [6, "Cookie Tin", 480, "Box of 12", 8, "An assortment of our favourite cookies for sharing.", 600],
    [11, "Double Chocolate Minis", 300, "Box of 6", 0, "Chocolate cupcakes with hand-piped swirls."],
  ].map(([i, name, price, unit, stockLeft, description, originalPrice]) => ({
    id: String(i),
    photo: `assets/ribbon${i}.webp`,
    name,
    price,
    unit,
    stockLeft,
    description,
    originalPrice,
    soldOut: !stockLeft,
  }));
  return {
    name: "Sunita’s Kitchen",
    avatar: "assets/sunita.svg",
    theme: "festive-berry",
    shopEmoji: "🍰",
    welcomeVoice: "assets/welcome.mp3",
    products,
    rules: { advancePercent: 50, leadDays: 2 },
    dates: Array.from({ length: 14 }, (_, i) => ({
      date: new Date(+day + (i + 2) * 86400000).toISOString().slice(0, 10),
      remaining: [8, 4, 0, 12, 3][i % 5],
    })),
  };
}

async function api(path = "", body) {
  const res = await fetch(
    base + path,
    body
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
      : { cache: "no-store" },
  );
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || tr("Please try again.", "फिर कोशिश करें।"));
  return data;
}
function errorMessage(e) {
  return e instanceof TypeError || e instanceof SyntaxError
    ? tr("We can’t reach the shop. Check your connection and retry.", "कनेक्शन जाँचें और फिर कोशिश करें।")
    : e.message;
}
function toast(text) {
  clearTimeout(timer);
  $("#toast").textContent = text;
  timer = setTimeout(() => ($("#toast").textContent = ""), 3200);
}
function dialog(title, html) {
  $("#panel").innerHTML = `<div class="row heading"><h2 id="modalTitle">${title}</h2>
    <button class="circle" data-action="close" aria-label="${tr("Close", "बंद करें")}">${icon("close")}</button></div>${html}`;
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
}
function totals() {
  const lines = shop.products.filter((p) => cart.has(p.id));
  const qty = lines.reduce((v, p) => v + cart.get(p.id), 0);
  const total = lines.reduce((v, p) => v + p.price * cart.get(p.id), 0);
  return { lines, qty, total, advance: Math.ceil((total * shop.rules.advancePercent) / 100) };
}
function tools() {
  document.documentElement.lang = tr("en", "hi");
  $("#tools").innerHTML =
    `<button data-action="history" class="outline history" aria-label="${tr("My orders", "मेरे ऑर्डर")}">${icon("bag")}<span>${tr("My orders", "मेरे ऑर्डर")}</span></button>` +
    `<button data-action="lang" class="outline">${icon("globe")}${tr("हिन्दी", "English")}</button>` +
    (orderPage
      ? ""
      : `<button data-action="share" aria-label="${tr("Share shop", "शेयर करें")}" class="circle">${icon("share")}</button>
    <button data-action="bag" class="primary" aria-label="${tr("Open bag", "बैग खोलें")}">${icon("bag")}<span class="hide-mobile">${tr("Bag", "बैग")}</span><b>${totals().qty}</b></button>`);
}
function sound() {
  if (!audio || !$(".audio")) return;
  const playing = !audio.paused;
  $(".audio").classList.toggle("playing", playing);
  $(".audio").innerHTML =
    icon(playing ? "pause" : "play") +
    (playing ? tr("Pause", "रोकें") : tr("Play welcome", "स्वागत सुनें")) +
    `<span class="wave" aria-hidden="true">${[6, 14, 9, 20, 12, 17, 10, 5].map((h, i) => `<i style="--h:${h}px;--lag:${-i * 0.18}s"></i>`).join("")}</span>`;
}
function portrait() {
  if (shop.avatar || shop.avatarId === "baker")
    return `<img alt="" src="${esc(shop.avatar || "assets/sunita.svg")}"><span>${esc(shop.shopEmoji)}</span>`;
  const choices = {
    chef: ["#f6c783", "#704130", "🍳", "#f7f0db"],
    gardener: ["#bce3bf", "#c67749", "🌱", "#59865c"],
    artist: ["#ffdfb1", "#ebae79", "🎨", "#c54b62"],
    knitter: ["#d8c5ff", "#b46440", "🧶", "#925fac"],
    designer: ["#f2c5cd", "#89543d", "🧵", "#288880"],
    florist: ["#f9d0cc", "#eaa574", "🌸", "#b04468"],
    maker: ["#badfef", "#bc714d", "✨", "#206587"],
  };
  const style = choices[shop.avatarId];
  if (!style) return esc(shop.shopEmoji);
  const [bg, skin, badge, shirt] = style;
  const hat =
    shop.avatarId === "chef"
      ? "M33 57Q9 25 44 24Q59 1 80 14Q110 0 114 28Q146 34 125 58Z"
      : shop.avatarId === "artist"
        ? "M32 56Q17 21 68 15Q135 18 125 55Z"
        : "M33 57Q80 9 127 57Q80 40 33 57Z";
  return `<svg aria-hidden="true" viewBox="0 0 160 160"><circle cx="80" cy="80" r="80" fill="${bg}"/>
    <g stroke="#4c2c29" stroke-width="3">
    <circle cx="80" cy="77" r="54" fill="#422526"/><path d="M20 162Q80 70 140 162" fill="${shirt}"/>
    <ellipse cx="80" cy="82" rx="43" ry="42" fill="${skin}"/>
    <path d="M37 82Q22 15 94 33Q134 34 122 77Q92 69 81 54Q68 74 37 82" fill="#392021"/>
    <path d="${hat}" fill="${shirt}"/><path d="M60 86v4m40-4v4" stroke-width="6"/>
    <path d="M69 102q11 14 22 0" fill="#fff"/>
    ${["designer", "knitter", "maker"].includes(shop.avatarId) ? '<circle cx="60" cy="87" r="14"/><circle cx="100" cy="87" r="14"/><path d="M74 87h12"/>' : ""}
    </g></svg><span>${badge}</span>`;
}
function say(text) {
  return `<div class="saying"><div class="avatar">${portrait()}</div><div class="bubble">${esc(text)}</div></div>`;
}
function contact(reference = "") {
  const message = encodeURIComponent(
    tr(
      `Hi ${shop.name}! I'm asking about ${reference || "your shop"} on Ribbon.`,
      `नमस्ते ${shop.name}! मुझे ${reference || "दुकान"} के बारे में जानना है।`,
    ),
  );
  const calls = /^91\d{10}$/.test(shop.callNumber)
    ? `<a class="outline" href="tel:+${shop.callNumber}">☎ ${tr("Call me", "कॉल करें")}</a>`
    : "";
  const chat = /^91\d{10}$/.test(shop.whatsappNumber)
    ? `<a class="outline" target="_blank" rel="noopener noreferrer" href="https://wa.me/${shop.whatsappNumber}?text=${message}">WhatsApp ↗</a>`
    : "";
  return calls + chat;
}
function saved() {
  try {
    return JSON.parse(localStorage.getItem("ribbon-orders") || "[]").filter(
      (o) => o && typeof o.id === "string",
    );
  } catch {
    return [];
  }
}
function remember(order, first) {
  const row = {
    slug,
    id: order.orderId,
    name: shop.name,
    ref: order.displayOrderId,
    day: order.deliveryDate,
    first,
  };
  try {
    localStorage.setItem(
      "ribbon-orders",
      JSON.stringify([row, ...saved().filter((o) => o.id !== row.id)].slice(0, 20)),
    );
  } catch {}
}
function greeting(id) {
  const first = saved().find((o) => o.id === id && o.slug === slug)?.first;
  return first ? `${tr("Hi", "नमस्ते")} ${first}! ` : "";
}
function historyPanel() {
  const links = saved().map(
    (o) =>
      `<a class="line row" href="status.html?slug=${encodeURIComponent(o.slug)}&id=${encodeURIComponent(o.id)}"><div><b>${esc(o.name)}</b><small>${esc(o.ref)} · ${esc(o.day)}</small></div>${icon("arrow")}</a>`,
  );
  dialog(
    tr("My orders", "मेरे ऑर्डर"),
    `<p class="muted">${tr("Saved on this browser only.", "सिर्फ इस ब्राउज़र में सेव हैं।")}</p>` +
      (links.join("") || `<p>${tr("No orders yet.", "अभी कोई ऑर्डर नहीं है।")}</p>`) +
      (links.length
        ? `<button class="wide text" data-action="forget">${tr("Clear saved links", "लिंक हटाएँ")}</button>`
        : ""),
  );
}
function render() {
  tools();
  document.body.dataset.theme = shop.theme;
  document.title = shop.name + " · Ribbon";
  const tag =
    shop.greeting ||
    (preview
      ? tr(
          "Hi, I’m Sunita! Everything here is freshly baked in my home kitchen.",
          "नमस्ते, मैं सुनीता हूँ! मेरी रसोई से, प्यार से बेक किया हुआ।",
        )
      : tr(
          "Welcome! Take a look around and pick a delivery date that works for you.",
          "स्वागत है! अपनी पसंद की चीज़ें और डिलीवरी का दिन चुनें।",
        ));
  $("main").innerHTML =
    `<section class="hero"><div class="avatar">${portrait()}</div><div class="intro"><h1>${esc(shop.name)}</h1>
    <p class="bubble">${esc(tag)}</p><div class="channels">${audio ? '<button class="audio" data-action="audio"></button>' : ""}${contact()}</div></div></section>
    <div class="row menu"><h2>${tr("Shop the collection", "उत्पाद चुनें")} <small>${shop.products.length} ${shop.products.length === 1 ? tr("item", "चीज़") : tr("items", "चीज़ें")}</small></h2>
    <button class="datebtn" data-action="dates"></button></div><section class="grid"></section>
    <p class="rules"></p>`;
  const r = shop.rules;
  $(".rules").textContent = [
    r.deliveryArea,
    r.leadDays ? tr(`${r.leadDays} days’ notice`, `${r.leadDays} दिन पहले ऑर्डर`) : "",
    tr(`${r.advancePercent}% advance`, `${r.advancePercent}% अग्रिम`),
    r.cutoffDate ? tr("Order before ", "से पहले ऑर्डर: ") + fmt(r.cutoffDate) : "",
  ]
    .filter(Boolean)
    .join(" · ");
  $("footer").innerHTML =
    `${preview ? tr("Sample shop · No real payments", "नमूना दुकान · भुगतान नहीं होगा") + " · " : ""}<a href="https://t.me/ribbon_chatbot">${tr("Start your own shop on Ribbon", "Ribbon पर अपनी दुकान खोलें")} ↗</a>`;
  sound();
  refresh();
}
function controls(p) {
  if (p.soldOut) return `<button class="add" disabled>${tr("Sold out", "खत्म")}</button>`;
  const id = esc(p.id),
    name = esc(p.name),
    qty = cart.get(p.id);
  if (!qty)
    return `<button class="add" data-action="plus" data-id="${id}" aria-label="${tr("Add", "जोड़ें")} ${name}" ${selected ? "" : "disabled"}>${tr("Add", "जोड़ें")} ${icon("plus")}</button>`;
  return `<div class="stepper"><button aria-label="${tr("Remove", "हटाएँ")} ${name}" data-action="minus" data-id="${id}">−</button><b>${qty}</b>
    <button aria-label="${tr("Add", "जोड़ें")} ${name}" data-action="plus" data-id="${id}">+</button></div>`;
}
function price(p) {
  return `<div class="price">${money(p.price)} ${p.originalPrice ? `<del>${money(p.originalPrice)}</del>` : ""}</div>`;
}
function picture(p) {
  if (p.photo) return `<img alt="${esc(p.name)}" src="${esc(p.photo)}">`;
  if (p.placeholder === "none") return `<span>${tr("View details", "विवरण देखें")} →</span>`;
  const asset = p.placeholder || "parcel.svg";
  const sample = asset.endsWith(".webp");
  return `<img alt="" src="/assets/${encodeURIComponent(asset)}">${sample ? `<small class="sample-label">${tr("Sample photo", "नमूना फोटो")}</small>` : ""}`;
}
function card(p) {
  const sale = p.originalPrice > p.price;
  const low =
    p.stockLeft <= 5 && p.stockLeft > 0 ? tr(`Only ${p.stockLeft} left`, `बस ${p.stockLeft} बाकी`) : "";
  const label = p.soldOut
    ? tr("Sold out", "खत्म")
    : sale
      ? tr(
          `${Math.round(100 - (p.price * 100) / p.originalPrice)}% off`,
          `${Math.round(100 - (p.price * 100) / p.originalPrice)}% छूट`,
        )
      : low;
  return `<article class="${p.soldOut ? "sold" : ""}">
    ${label ? `<span class="badge ${sale ? "sale" : ""}">${label}</span>` : ""}
    <button class="photo ${p.placeholder === "none" && !p.photo ? "plain" : ""}" data-action="detail" aria-label="${esc(p.name)}" data-id="${esc(p.id)}">${picture(p)}</button>
    <div class="info"><h3>${esc(p.name)}</h3><small>${esc(p.unit)} ${sale && low ? " · " + low : ""}</small>
    ${shop.products.length === 1 ? `<p class="muted">${esc(p.description)}</p>` : ""}
    <div class="row bottom">${price(p)}${controls(p)}</div></div></article>`;
}
function refresh() {
  const { qty, total } = totals();
  $("#tools b").textContent = qty;
  $(".datebtn").innerHTML =
    icon("calendar") +
    (selected
      ? `${tr("Delivery", "डिलीवरी")} · ${fmt(selected.date, { weekday: "short", day: "numeric", month: "short" })}
    <span>${selected.remaining} ${tr("left", "बाकी")}</span>`
      : tr("Orders closed", "ऑर्डर बंद हैं")) +
    icon("down");
  $(".grid").innerHTML =
    shop.products.map(card).join("") || `<p>${tr("More items coming soon.", "जल्द ही नए उत्पाद आएंगे।")}</p>`;
  $("#dock").innerHTML = qty
    ? `<button class="primary" data-action="bag"><span>${icon("bag")} ${tr("View bag", "बैग देखें")} · ${qty}</span><span>${money(total)} ${icon("arrow")}</span></button>`
    : "";
}
function dates() {
  const qty = totals().qty;
  dialog(
    tr("Pick a delivery date", "डिलीवरी की तारीख"),
    `${say(tr("When should I have your order ready?", "आपको ऑर्डर किस दिन चाहिए?"))}<div class="dates">${shop.dates
      .map(
        (d, i) => `
    <button data-action="day" data-day="${i}" aria-pressed="${selected === d}" ${d.remaining < Math.max(1, qty) ? "disabled" : ""}>
    ${fmt(d.date, { weekday: "short" })}<strong>${fmt(d.date)}</strong><small>${d.remaining ? d.remaining + tr(" left", " बाकी") : tr("Full", "बुक")}</small></button>`,
      )
      .join("")}</div>
    <p class="rules">${tr("One unit uses one slot. Choose a day with room for your whole bag.", "हर चीज़ के लिए एक जगह चाहिए। पूरे बैग के लिए उपलब्ध दिन चुनें।")}</p>`,
  );
}
function bag() {
  const { lines, qty, total, advance } = totals();
  const title = tr("Your bag", "आपका बैग");
  if (!qty)
    return dialog(
      title,
      `<p>${tr("Your bag is empty. Pick something you love.", "बैग खाली है। कुछ पसंद करें।")}</p><button class="primary wide" data-action="close">${tr("Browse shop", "दुकान देखें")}</button>`,
    );
  dialog(
    title,
    say(
      tr(
        "Lovely choices! Check your delivery date before we continue.",
        "आगे बढ़ने से पहले डिलीवरी की तारीख जाँच लें।",
      ),
    ) +
      lines
        .map(
          (p) =>
            `<div class="row line">${p.photo ? picture(p) : ""}<div><b>${esc(p.name)}</b><small>${money(p.price * cart.get(p.id))}</small></div>${controls(p)}</div>`,
        )
        .join("") +
      `<button class="datebtn wide" data-action="dates">${$(".datebtn").innerHTML}</button>
    <div class="row total">${tr("Total", "कुल")}<span>${money(total)}</span></div>
    <div class="row muted">${tr("Advance due", "अभी भुगतान")} (${shop.rules.advancePercent}%)<b>${money(advance)}</b></div>
    <button data-action="checkout" class="primary wide">${tr("Checkout", "चेकआउट")} ${icon("arrow")}</button>`,
  );
}
function checkout() {
  const { total, advance } = totals();
  dialog(
    tr("Delivery details", "डिलीवरी की जानकारी"),
    `
    ${say(tr("Who am I preparing this for? Let me know where to send it.", "ऑर्डर किसके लिए और कहाँ भेजना है?"))}
    <p>${fmt(selected.date)} · ${tr("Order total", "कुल")} ${money(total)}</p>
    <p class="muted">${preview ? tr("Preview only. Use sample details.", "केवल डेमो। नमूना जानकारी डालें।") : esc(shop.rules.deliveryArea)}</p>
    <form id="order">
    <label>${tr("Full name", "पूरा नाम")}<input name="name" autocomplete="name" required maxlength="80"></label>
    <label>${tr("Mobile number", "मोबाइल नंबर")}<input name="phone" type="tel" autocomplete="tel" placeholder="+91 9876543210" pattern="(?:\\+91 ?)?[6-9][0-9]{9}" required></label>
    <label>${tr("Delivery address & PIN code", "पता और पिन कोड")}<textarea name="address" rows="3" autocomplete="street-address" required maxlength="500"></textarea></label>
    <p role="alert" class="error"></p>
    <button class="primary wide">${preview ? tr("Preview payment", "भुगतान देखें") : tr("Place order", "ऑर्डर करें")} · ${money(advance)}</button></form><div class="channels">${contact()}</div>`,
  );
}
async function place(form) {
  if (busy) return;
  busy = true;
  const submit = form.querySelector("button");
  submit.disabled = true;
  const { total, advance } = totals();
  const payload = {
    customer: Object.fromEntries(new FormData(form)),
    deliveryDate: selected.date,
    items: [...cart].map(([id, qty]) => ({ id, qty })),
    quotedTotal: total,
    quotedPay: advance,
  };
  if (lastPayload !== JSON.stringify(payload)) {
    requestId = crypto.randomUUID().replaceAll("-", "");
    lastPayload = JSON.stringify(payload);
  }
  try {
    receipt = preview
      ? {
          orderId: "SAMPLE",
          displayOrderId: "RB-SAMPLE",
          deliveryDate: selected.date,
          expectedPay: advance,
          total,
          items: totals().lines.map((p) => ({ name: p.name, price: p.price, qty: cart.get(p.id) })),
        }
      : await api("/orders", { ...payload, requestId });
    sessionStorage.setItem("receipt:" + slug, JSON.stringify(receipt));
    remember(receipt, payload.customer.name.trim().split(/\s+/)[0]);
    modal.close();
    $("#panel").replaceChildren();
    location.hash = "pay";
    payment();
  } catch (e) {
    form.querySelector(".error").textContent = errorMessage(e);
  } finally {
    busy = false;
    submit.disabled = false;
  }
}
function payment() {
  audio?.pause();
  document.body.dataset.theme = shop.theme;
  tools();
  $("#tools")
    .querySelectorAll("button:not([data-action=lang],[data-action=history])")
    .forEach((b) => b.remove());
  $("#dock").innerHTML = "";
  const { orderId, expectedPay, total, upiLink, upiVpa } = receipt;
  const link = String(upiLink).startsWith("upi://pay?") ? upiLink : "#";
  const reference = receipt.displayOrderId || orderId.slice(0, 8);
  const note = receipt.note || `Ribbon Order ${reference}`;
  const label = tr("Pay by UPI", "UPI भुगतान");
  $("main").innerHTML = `<div class="journey">
    <div class="row"><h2>${esc(shop.name)}</h2><b class="ref">${esc(reference)}</b></div>
    ${say(
      greeting(orderId) +
        tr(
          `I've held your slot for ${fmt(receipt.deliveryDate)}. Please pay ${money(expectedPay)} to confirm it.`,
          `${fmt(receipt.deliveryDate)} की बुकिंग के लिए ${money(expectedPay)} भेजें।`,
        ),
    )}
    <section class="paybox"><div class="pay-info">
      <small>${label} · ${tr("Due now", "अभी भुगतान")}</small><h1>${money(expectedPay)}</h1>
      <div class="row">${tr("Order total", "कुल")}<b>${money(total)}</b></div>
      <div class="row">${tr("Balance after payment", "भुगतान के बाद शेष")}<b>${money(total - expectedPay)}</b></div>
      <p>${tr("Verify the recipient before paying", "भुगतान से पहले नाम जाँचें")}: <b>${esc(receipt.payeeName || shop.name)}</b></p>
      ${
        preview
          ? `<p>${tr("Preview only · No real payments", "नमूना · भुगतान नहीं होगा")}</p>`
          : `<a class="pill wide" href="${esc(link)}">${tr("Open UPI app", "UPI ऐप खोलें")} ↗</a>
       <button class="outline wide" data-action="copy">${esc(upiVpa)} · ${tr("Copy UPI ID", "कॉपी करें")}</button>`
      }
      <button class="text wide" data-action="note">${esc(note)} · ${tr("Copy note", "नोट कॉपी करें")}</button>
      ${preview ? "" : `<button class="outline wide reveal" data-action="qr">${tr("Show / hide QR code", "QR कोड देखें")}</button>`}
    </div><div class="scan ${preview ? "sample-scan" : ""}"><div id="qr">${preview ? "🎀" : ""}</div>
    <b>${preview ? tr("Sample checkout", "नमूना चेकआउट") : tr("Scan with a UPI app", "UPI ऐप से स्कैन करें")}</b>
    <p>${tr("Check the amount and recipient. Pay once, then save a screenshot showing the UPI reference.", "राशि और नाम जाँचें। एक बार भुगतान करें और UPI नंबर का स्क्रीनशॉट लें।")}</p></div></section>
    ${say(tr("Already paid? Send the screenshot here. I’ll check my bank before confirming.", "भुगतान हो गया? स्क्रीनशॉट भेजें। बैंक में जाँच के बाद पुष्टि होगी।"))}
    ${
      preview
        ? `<a class="pill wide" href="${statusUrl()}">${tr("Preview order tracking", "ऑर्डर ट्रैकिंग देखें")} →</a>`
        : `<form id="proof"><label class="upload">${tr("Upload payment screenshot", "भुगतान का स्क्रीनशॉट भेजें")}
      <input type="file" name="file" accept="image/jpeg,image/png" required><small>PNG / JPG · 5 MB max</small></label>
      <p role="alert" class="error"></p>
      <button class="primary wide">${tr("Submit screenshot", "स्क्रीनशॉट भेजें")}</button></form>
      <a class="pill wide secondary" href="${statusUrl()}">${tr("Check status", "स्थिति देखें")}</a>`
    }
    <div class="channels">${contact(reference)}</div></div>`;
  if (!preview && window.QRCode) {
    try {
      new QRCode($("#qr"), { text: upiLink, width: 192, height: 192, correctLevel: QRCode.CorrectLevel.M });
    } catch {
      $("#qr").textContent = tr("Use the UPI ID below.", "नीचे UPI ID का उपयोग करें।");
    }
  }
  window.scrollTo(0, 0);
}
function statusUrl() {
  return `status.html?slug=${encodeURIComponent(slug)}&id=${encodeURIComponent(receipt.orderId)}`;
}
async function upload(form) {
  const file = form.elements.file.files[0];
  const error = form.querySelector(".error");
  if (!["image/jpeg", "image/png"].includes(file.type) || file.size > 5242880) {
    error.textContent = tr("Choose a JPG or PNG under 5 MB.", "5 MB से छोटी JPG या PNG चुनें।");
    return;
  }
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const path = "/orders/" + receipt.orderId;
    const signed = await api(path + "/proof-url", { type: file.type });
    const data = new FormData();
    for (const [key, value] of Object.entries(signed.fields)) data.append(key, value);
    data.append("file", file);
    if (!(await fetch(signed.url, { method: "POST", body: data })).ok)
      throw new Error(tr("Upload failed. Retry.", "फिर कोशिश करें।"));
    await api(path + "/proof", { type: file.type });
    sessionStorage.removeItem("receipt:" + slug);
    location.replace(statusUrl());
  } catch (e) {
    error.textContent = errorMessage(e);
    button.disabled = false;
  }
}
async function track() {
  const id = params.get("id");
  const labels = {
    AWAITING_PROOF: tr("Awaiting screenshot", "स्क्रीनशॉट बाकी"),
    ANALYZING: tr("Checking screenshot", "जाँच जारी"),
    AWAITING_MAKER: tr("Waiting for maker confirmation", "पुष्टि बाकी"),
    PAID: tr("Payment confirmed", "भुगतान की पुष्टि"),
    PREPARING: tr("Being prepared", "तैयारी जारी है"),
    COMPLETED: tr("Completed", "पूरा हुआ"),
    READY_FOR_PICKUP: tr("Ready for pickup", "पिकअप के लिए तैयार"),
    OUT_FOR_DELIVERY: tr("Out for delivery", "डिलीवरी के लिए निकला"),
    REJECTED: tr("Payment not received", "भुगतान नहीं मिला"),
    EXPIRED: tr("Order expired", "समय समाप्त"),
  };
  try {
    const data = preview
      ? {
          ...receipt,
          status: "PREPARING",
          displayOrderId: "RB-SAMPLE",
          deliveryDate: receipt?.deliveryDate || shop.dates[0].date,
          total: receipt?.total || 650,
          amountReceived: receipt?.expectedPay || 325,
          items: receipt?.items || [{ name: "Chocolate Truffle Cake", qty: 1, price: 650 }],
          progress: ["AWAITING_PROOF", "AWAITING_MAKER", "PAID", "PREPARING"].map((status) => ({ status })),
        }
      : await api("/orders/" + encodeURIComponent(id));
    const done = ["REJECTED", "EXPIRED"].includes(data.status);
    const steps = data.progress.map((s) => s.status);
    const next =
      done || data.status === "COMPLETED"
        ? []
        : ["AWAITING_MAKER", "PAID", "COMPLETED"].filter((s) => !steps.includes(s));
    const messages = {
      AWAITING_PROOF: tr(
        "Your slot is reserved. Send me the screenshot when you’ve paid.",
        "भुगतान के बाद स्क्रीनशॉट भेजें।",
      ),
      ANALYZING: tr(
        "Your screenshot is being checked. No need to pay again.",
        "स्क्रीनशॉट की जाँच जारी है। दोबारा भुगतान न करें।",
      ),
      AWAITING_MAKER: tr(
        "Thanks for the screenshot! I’ll check my bank and confirm shortly.",
        "धन्यवाद! बैंक में देखकर जल्द पुष्टि होगी।",
      ),
      PAID: tr("Payment received. Your order is confirmed!", "भुगतान मिल गया! ऑर्डर पक्का है।"),
      PREPARING: tr(
        shop.fulfilmentType === "supplier"
          ? "Your order is being prepared for shipping."
          : shop.avatarId === "baker" || preview
            ? "I’m in the kitchen working on your order!"
            : "I’m getting your order ready!",
        "आपका ऑर्डर तैयार हो रहा है।",
      ),
      READY_FOR_PICKUP: tr(
        "It’s ready! Get in touch to arrange pickup.",
        "ऑर्डर तैयार है! लेने के लिए संपर्क करें।",
      ),
      OUT_FOR_DELIVERY: tr("Your order is on its way!", "आपका ऑर्डर रास्ते में है।"),
      COMPLETED: tr(
        "Thank you for supporting my small business. I hope you love it!",
        "मेरी दुकान से खरीदने के लिए धन्यवाद!",
      ),
      REJECTED: tr(
        "I couldn’t confirm this payment. Please contact me before paying again.",
        "भुगतान की पुष्टि नहीं हुई। फिर भुगतान से पहले संपर्क करें।",
      ),
      EXPIRED: tr(
        "Your reservation expired. If you paid, contact me before reordering.",
        "समय समाप्त। भुगतान किया है तो पहले संपर्क करें।",
      ),
    };
    const value = data.tracking?.value;
    let tracking = esc(value);
    if (data.tracking?.type === "link" && /^https:\/\/[^\s/]/i.test(value))
      tracking = `<a class="strong" href="${tracking}" target="_blank" rel="noopener noreferrer">${tr("Track delivery", "डिलीवरी देखें")} ↗</a>`;
    const ref = data.displayOrderId || id.slice(0, 8);
    const html = `<div class="journey"><div class="row"><h2>${esc(shop.name)}</h2><b class="ref">${esc(ref)}</b></div>
      ${say(greeting(id) + messages[data.status])}
      <section class="paybox tracker"><div class="pay-info"><h2>${esc(labels[data.status])}</h2>
      <small>${preview ? tr("Sample · ", "नमूना · ") : ""}${data.deliveryDate ? fmt(data.deliveryDate, { weekday: "long", month: "long", day: "numeric" }) : ""}</small>
      <ol class="progress">${[...steps, ...next]
        .map((s, i) => {
          const at = data.progress[i]?.at;
          const time = at
            ? new Date(at).toLocaleString(tr("en-IN", "hi-IN"), {
                timeZone: "Asia/Kolkata",
                day: "numeric",
                month: "short",
                hour: "numeric",
                minute: "2-digit",
              })
            : "";
          return `<li class="${steps.includes(s) ? "done" : ""}">${s === "AWAITING_PROOF" ? tr("Order placed", "ऑर्डर मिला") : esc(labels[s])}<small>${esc(time)}</small></li>`;
        })
        .join("")}</ol>
      ${tracking ? `<p class="bubble">${tracking}</p>` : ""}
      ${data.status === "AWAITING_PROOF" && data.payment ? `<a class="pill wide" href="${shopPath}?id=${encodeURIComponent(id)}#pay">${tr("Continue payment", "भुगतान करें")}</a>` : ""}</div>
      <div class="breakdown"><h3>${tr("Your order", "आपका ऑर्डर")}</h3>
      ${(data.items || []).map((item) => `<div class="line row"><span>${item.qty} × ${esc(item.name)}</span><b>${money(item.price * item.qty)}</b></div>`).join("")}
      <div class="row total">${tr("Total", "कुल")}<b>${money(data.total || 0)}</b></div>
      <div class="row">${tr("Received", "मिला")}<b>${money(data.amountReceived || 0)}</b></div>
      ${done ? "" : `<div class="row">${tr("Balance due", "शेष")}<b>${money((data.total || 0) - (data.amountReceived || 0))}</b></div>`}
      <div class="channels">${contact(ref)}</div></div></section>
      <button class="primary wide" data-action="save">${tr("Copy tracking link", "ट्रैकिंग लिंक कॉपी करें")}</button>
      <a class="pill wide secondary" href="${preview ? "./" : shopPath}">${tr("Back to shop", "दुकान देखें")}</a></div>`;
    if ($("main").dataset.render !== html) {
      $("main").innerHTML = html;
      $("main").dataset.render = html;
    }
  } catch (e) {
    failure(e);
  }
}
function failure(e) {
  delete $("main").dataset.render;
  $("main").innerHTML =
    `<section class="card"><h2>${esc(errorMessage(e))}</h2><button data-action="retry" class="primary wide">${tr("Retry", "फिर कोशिश करें")}</button></section>`;
}
document.addEventListener("submit", (e) => {
  e.preventDefault();
  if (e.target.id === "order") place(e.target);
  if (e.target.id === "proof") upload(e.target);
});
document.addEventListener("click", async (e) => {
  const button = e.target.closest("[data-action]");
  if (!button || busy) return;
  const { action, id, day } = button.dataset;
  const p = shop?.products.find((item) => item.id === id);
  const open = modal?.open;
  switch (action) {
    case "history":
      historyPanel();
      break;
    case "forget":
      localStorage.removeItem("ribbon-orders");
      modal.close();
      break;
    case "qr":
      $(".scan").classList.toggle("visible");
      break;
    case "save":
    case "note":
      try {
        await navigator.clipboard.writeText(
          action === "save" ? location.href : receipt.note || "Ribbon Order RB-SAMPLE",
        );
        toast(tr("Copied!", "कॉपी हुआ!"));
      } catch {
        toast(tr("Could not copy", "कॉपी नहीं हुआ"));
      }
      break;
    case "lang":
      hindi = !hindi;
      localStorage.setItem("ribbon-language", tr("en", "hi"));
      if (orderPage) {
        tools();
        track();
      } else if (receipt && location.hash === "#pay") payment();
      else render();
      break;
    case "retry":
      location.reload();
      break;
    case "share":
    case "copy":
      try {
        if (action === "share" && navigator.share)
          await navigator.share({ title: shop.name, url: location.href });
        else {
          await navigator.clipboard.writeText(action === "share" ? location.href : receipt.upiVpa);
          toast(tr("Copied!", "कॉपी हुआ!"));
        }
      } catch (err) {
        if (err.name !== "AbortError") toast(tr("Could not copy", "कॉपी नहीं हुआ"));
      }
      break;
    case "audio":
      if (audio.paused)
        audio.play().catch(() => toast(tr("Audio unavailable. Refresh to retry.", "ऑडियो उपलब्ध नहीं है।")));
      else audio.pause();
      break;
    case "close":
      modal.close();
      break;
    case "day":
      selected = shop.dates[day];
      modal.close();
      refresh();
      if (cart.size) bag();
      break;
    case "dates":
      dates();
      break;
    case "bag":
      bag();
      break;
    case "checkout":
      checkout();
      break;
    case "detail":
      dialog(
        esc(p.name),
        `${p.placeholder === "none" && !p.photo ? "" : `<div class="detail">${picture(p)}</div>`}<p>${esc(p.description)}</p><small>${esc([p.unit, ...(p.sizes || [])].join(" · "))}</small><div class="row total">${price(p)}${controls(p)}</div><p role="alert" class="error"></p>`,
      );
      break;
    case "plus":
    case "minus": {
      const n = (cart.get(id) || 0) + (action === "plus" ? 1 : -1);
      if (action === "plus" && (n > p.stockLeft || totals().qty >= selected.remaining)) {
        const msg =
          n > p.stockLeft
            ? tr("No more in stock.", "स्टॉक खत्म।")
            : tr("This day is full. Pick another date.", "दूसरी तारीख चुनें।");
        if (open) {
          if (!$("#panel .error"))
            $("#panel").insertAdjacentHTML("beforeend", '<p class="error" role="alert"></p>');
          $("#panel .error").textContent = msg;
        } else toast(msg);
        return;
      }
      if (n > 0) cart.set(id, n);
      else cart.delete(id);
      refresh();
      if (open) {
        if ($("#panel .detail")) modal.close();
        else bag();
      }
      break;
    }
  }
});
async function init() {
  try {
    receipt = JSON.parse(sessionStorage.getItem("receipt:" + slug));
    shop = preview ? sample() : await api();
    document.body.dataset.theme = shop.theme;
    if (shop.avatarId === "baker" && !shop.avatar) shop.avatar = "assets/sunita.svg";
    if (orderPage) {
      tools();
      await track();
      setInterval(() => {
        if (!document.hidden) track();
      }, 5000);
      return;
    }
    selected = shop.dates.find((d) => d.remaining > 0);
    if (!preview && location.hash === "#pay" && (params.get("id") || receipt)) {
      const id = params.get("id") || receipt.orderId;
      const current = await api("/orders/" + encodeURIComponent(id));
      if (!current.payment) {
        location.replace(`status.html?slug=${encodeURIComponent(slug)}&id=${encodeURIComponent(id)}`);
        return;
      }
      receipt = current.payment;
    }
    if (receipt && location.hash === "#pay") {
      payment();
      return;
    }
    if (shop.welcomeVoice) {
      audio = new Audio(shop.welcomeVoice);
      audio.preload = "none";
      audio.onplay = audio.onpause = sound;
    }
    render();
  } catch (e) {
    failure(e);
  }
}
window.addEventListener("hashchange", () => {
  if (location.hash !== "#pay") location.reload();
});
init();
