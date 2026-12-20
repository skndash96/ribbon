"use strict";
const $ = (selector) => document.querySelector(selector);
const params = new URLSearchParams(location.search);
const slug = params.get("slug") || "";
const preview = !slug && !location.pathname.includes("status");
const orderPage = location.pathname.includes("status");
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
    `<button data-action="lang" class="outline">${icon("globe")}${tr("हिन्दी", "English")}</button>` +
    (orderPage
      ? ""
      : `<button data-action="share" aria-label="${tr("Share shop", "शेयर करें")}" class="circle">${icon("share")}</button>
    <button data-action="bag" class="primary" aria-label="${tr("Open bag", "बैग खोलें")}">${icon("bag")}<span class="hide-mobile">${tr("Bag", "बैग")}</span><b>${totals().qty}</b></button>`);
}
function sound() {
  if (!audio) return;
  const playing = !audio.paused;
  $(".audio").classList.toggle("playing", playing);
  $(".audio").innerHTML =
    icon(playing ? "pause" : "play") +
    (playing ? tr("Pause", "रोकें") : tr("Play welcome", "स्वागत सुनें")) +
    `<span class="wave" aria-hidden="true">${[6, 14, 9, 20, 12, 17, 10, 5].map((h, i) => `<i style="--h:${h}px;--lag:${-i * 0.18}s"></i>`).join("")}</span>`;
}
function render() {
  tools();
  document.body.dataset.theme = shop.theme;
  document.title = shop.name + " · Ribbon";
  const tag = preview
    ? tr("Freshly baked, straight from my home kitchen.", "मेरी रसोई से, प्यार से बेक किया हुआ।")
    : tr("Made to order, just for you.", "आपके लिए, ऑर्डर पर बनाया गया।");
  const avatar = shop.avatar
    ? `<img alt="" src="${esc(shop.avatar)}"><span>${esc(shop.shopEmoji)}</span>`
    : esc(shop.shopEmoji);
  $("main").innerHTML =
    `<section class="hero"><div class="avatar">${avatar}</div><div class="intro"><h1>${esc(shop.name)}</h1>
    <p>${tag}</p>${audio ? '<button class="audio" data-action="audio"></button>' : ""}</div></section>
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
  return p.photo
    ? `<img alt="${esc(p.name)}" src="${esc(p.photo)}">`
    : `<div class="noimg">${esc(shop.shopEmoji)}</div>`;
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
    <button class="photo" data-action="detail" aria-label="${esc(p.name)}" data-id="${esc(p.id)}">${picture(p)}</button>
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
    `<div class="dates">${shop.dates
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
    <p>${fmt(selected.date)} · ${tr("Order total", "कुल")} ${money(total)}</p>
    <p class="muted">${preview ? tr("Preview only. Use sample details.", "केवल डेमो। नमूना जानकारी डालें।") : esc(shop.rules.deliveryArea)}</p>
    <form id="order">
    <label>${tr("Full name", "पूरा नाम")}<input name="name" autocomplete="name" required maxlength="80"></label>
    <label>${tr("Mobile number", "मोबाइल नंबर")}<input name="phone" type="tel" autocomplete="tel" placeholder="+91 9876543210" pattern="(?:\\+91 ?)?[6-9][0-9]{9}" required></label>
    <label>${tr("Delivery address & PIN code", "पता और पिन कोड")}<textarea name="address" rows="3" autocomplete="street-address" required maxlength="500"></textarea></label>
    <p role="alert" class="error"></p>
    <button class="primary wide">${preview ? tr("Preview payment", "भुगतान देखें") : tr("Place order", "ऑर्डर करें")} · ${money(advance)}</button></form>`,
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
      ? { orderId: "SAMPLE", expectedPay: advance, total }
      : await api("/orders", { ...payload, requestId });
    sessionStorage.setItem("receipt:" + slug, JSON.stringify(receipt));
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
    .querySelectorAll("button:not([data-action=lang])")
    .forEach((b) => b.remove());
  $("#dock").innerHTML = "";
  const { orderId, expectedPay, total, upiLink, upiVpa } = receipt;
  const link = String(upiLink).startsWith("upi://pay?") ? upiLink : "#";
  $("main").innerHTML = `<section class="card"><h2>${esc(shop.name)}</h2>
    <p class="muted">${tr("Order", "ऑर्डर")} #${esc(orderId.slice(-8))} · ${money(total)}</p>
    <h1>${money(expectedPay)}</h1><p>${tr("Due now", "अभी भुगतान")}</p>
    ${
      preview
        ? `<p>${tr("This is a preview. No money or details have been sent.", "यह डेमो है। पैसे या जानकारी नहीं भेजी गई।")}</p>
    <a class="pill wide" href="./">${tr("Return to shop", "वापस जाएँ")}</a>`
        : `<a class="pill wide" href="${esc(link)}">${tr("Pay with UPI", "UPI से भुगतान करें")} ↗</a>
    <div id="qr"></div><button class="outline wide" data-action="copy">${esc(upiVpa)} · ${tr("Copy", "कॉपी")}</button>
    <form id="proof"><label class="upload">${tr("Upload payment screenshot", "भुगतान का स्क्रीनशॉट भेजें")}
    <input type="file" name="file" accept="image/jpeg,image/png" required><small>PNG / JPG · 5 MB max</small></label>
    <p>${tr("Your maker will check their bank before confirming.", "दुकानदार बैंक में जाँच कर पुष्टि करेंगे।")}</p>
    <p role="alert" class="error"></p>
    <button class="primary wide">${tr("Submit screenshot", "स्क्रीनशॉट भेजें")}</button></form>
    <a class="pill wide" href="${statusUrl()}">${tr("Check status", "स्थिति देखें")}</a>`
    }</section>`;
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
    PAID: tr("Paid", "भुगतान की पुष्टि"),
    READY_FOR_PICKUP: tr("Ready for pickup", "पिकअप के लिए तैयार"),
    OUT_FOR_DELIVERY: tr("Out for delivery", "डिलीवरी के लिए निकला"),
    REJECTED: tr("Payment not received", "भुगतान नहीं मिला"),
    EXPIRED: tr("Order expired", "समय समाप्त"),
  };
  try {
    const data = await api("/orders/" + encodeURIComponent(id));
    const done = ["REJECTED", "EXPIRED"].includes(data.status);
    const steps = data.progress.map((s) => s.status);
    const next = done ? [] : ["AWAITING_MAKER", "PAID"].filter((s) => !steps.includes(s));
    const value = data.tracking?.value;
    let tracking = esc(value);
    if (data.tracking?.type === "link" && /^https:\/\/[^\s/]/i.test(value))
      tracking = `<a class="strong" href="${tracking}" target="_blank" rel="noopener noreferrer">${tr("Track delivery", "डिलीवरी देखें")} ↗</a>`;
    $("main").innerHTML =
      `<section class="card"><small>${tr("Order", "ऑर्डर")} #${esc(id.slice(-8))}</small><h1>${esc(labels[data.status])}</h1>
      <ol class="progress">${[...steps, ...next].map((s) => `<li class="${steps.includes(s) ? "done" : ""}">${esc(labels[s])}</li>`).join("")}</ol>
      ${tracking}${data.status === "AWAITING_PROOF" && receipt?.orderId === id ? `<a class="pill wide" href="store.html?slug=${encodeURIComponent(slug)}#pay">${tr("Continue payment", "भुगतान करें")}</a>` : ""}
      <a class="pill wide" href="store.html?slug=${encodeURIComponent(slug)}">${tr("Back to shop", "दुकान देखें")}</a></section>`;
  } catch (e) {
    failure(e);
  }
}
function failure(e) {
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
        `<div class="detail">${picture(p)}</div><p>${esc(p.description)}</p><small>${esc([p.unit, ...(p.sizes || [])].join(" · "))}</small><div class="row total">${price(p)}${controls(p)}</div><p role="alert" class="error"></p>`,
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
    if (orderPage) {
      tools();
      await track();
      setInterval(() => {
        if (!document.hidden) track();
      }, 5000);
      return;
    }
    shop = preview ? sample() : await api();
    selected = shop.dates.find((d) => d.remaining > 0);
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
