"use strict";
(() => {
  // ---------- text (Mongolian / English) ----------
  const T = {
    en: {
      title: "Ulaanbaatar route finder", subtitle: "A* search · Bayesian traffic model · OpenStreetMap",
      from: "From", to: "To", fromPh: "Place name, e.g. Sukhbaatar Square", toPh: "Place name, e.g. airport", swap: "Swap",
      depart: "Departure (Ulaanbaatar time)", now: "Now", weather: "Weather",
      w_any: "Unknown", w_clear: "Clear", w_snow: "Snow", w_rain: "Rain",
      advanced: "Override what the departure time implies", tod: "Time of day", day: "Day", school: "School", auto: "auto",
      off_peak: "off-peak", morning_peak: "morning peak", evening_peak: "evening peak",
      workday: "workday", weekend_holiday: "weekend / holiday", term: "school term", break: "school break",
      clear: "clear", snow: "snow", rain: "rain",
      go: "Find route", busy: "Computing routes…", min: "min", expected: "expected (Bayes)",
      pc: "Chance of traffic level", modes: "Routes by traffic level", drive3d: "Open the 3D drive",
      streets: "Streets on this route", low: "Low", medium: "Medium", high: "High", bayes: "Bayes (expected)",
      demand: "demand", unknownChip: "unknown",
      mix: (m, f) => `Average over the three levels: ${m} min. With no traffic at all (speed limits): ${f} min.`,
      assumed: "The traffic probabilities are assumptions (no measured trips yet). Times are model estimates, not measurements.",
      legend: "Street colour: expected congestion", free: "free", jam: "jammed",
      nothing: "No place found", far: (m) => `${m} m from the nearest road`, noRoads: "(only unnamed streets)",
      needPick: "Choose a start and an end place.", fail: "Something went wrong. Try again.",
      types: {}
    },
    mn: {
      title: "Улаанбаатарын маршрут хайгч", subtitle: "A* хайлт · Байесийн түгжрэлийн загвар · OpenStreetMap",
      from: "Хаанаас", to: "Хаашаа", fromPh: "Газрын нэр, ж: Сүхбаатарын талбай", toPh: "Газрын нэр, ж: нисэх буудал", swap: "Солих",
      depart: "Хөдлөх цаг (Улаанбаатарын цагаар)", now: "Одоо", weather: "Цаг агаар",
      w_any: "Мэдэгдэхгүй", w_clear: "Цэлмэг", w_snow: "Цас", w_rain: "Бороо",
      advanced: "Хөдлөх цагаас гаргасан утгыг өөрчлөх", tod: "Цаг", day: "Өдөр", school: "Сургууль", auto: "автомат",
      off_peak: "оргил бус", morning_peak: "өглөөний оргил", evening_peak: "оройн оргил",
      workday: "ажлын өдөр", weekend_holiday: "амралтын өдөр", term: "хичээлтэй", break: "амралттай",
      clear: "цэлмэг", snow: "цас", rain: "бороо",
      go: "Маршрут олох", busy: "Маршрут тооцоолж байна…", min: "мин", expected: "хүлээгдэж буй (Байес)",
      pc: "Түгжрэлийн түвшний магадлал", modes: "Түгжрэлийн түвшин бүрийн маршрут", drive3d: "3D жолоодлого нээх",
      streets: "Маршрутын гудамжууд", low: "Бага", medium: "Дунд", high: "Их", bayes: "Байес (дундаж)",
      demand: "эрэлт", unknownChip: "мэдэгдэхгүй",
      mix: (m, f) => `Гурван түвшний дундаж: ${m} мин. Түгжрэлгүй (хурдны хязгаараар): ${f} мин.`,
      assumed: "Түгжрэлийн магадлалууд нь таамаг утга (хэмжсэн аялал одоогоор байхгүй). Хугацаа нь загварын тооцоо, хэмжилт биш.",
      legend: "Гудамжны өнгө: хүлээгдэж буй түгжрэл", free: "чөлөөтэй", jam: "түгжрэлтэй",
      nothing: "Газар олдсонгүй", far: (m) => `хамгийн ойр замаас ${m} м`, noRoads: "(зөвхөн нэргүй гудамж)",
      needPick: "Эхлэх болон очих газраа сонгоно уу.", fail: "Алдаа гарлаа. Дахин оролдоно уу.",
      types: {}
    }
  };
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } }
  };
  let lang = store.get("lang") || ((navigator.language || "").toLowerCase().startsWith("mn") ? "mn" : "en");
  const t = (k) => T[lang][k] ?? T.en[k] ?? k;
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function applyLang() {
    document.documentElement.lang = lang;
    document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
    document.querySelectorAll("[data-i18n-ph]").forEach((el) => { el.placeholder = t(el.dataset.i18nPh); });
    document.querySelectorAll("[data-i18n-title]").forEach((el) => { el.title = t(el.dataset.i18nTitle); });
    $("lang").textContent = lang === "mn" ? "EN" : "МН";
    if (last) render(last);
  }
  $("lang").addEventListener("click", () => { lang = lang === "mn" ? "en" : "mn"; store.set("lang", lang); applyLang(); });

  // ---------- map ----------
  const dark = window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches;
  const map = L.map("map", { zoomControl: true, preferCanvas: true }).setView([47.918, 106.917], 12);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, className: "tiles-dark",
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  }).addTo(map);
  const layer = L.layerGroup().addTo(map);
  const pin = (cls) => L.divIcon({ className: "", html: `<div class="pin ${cls}"></div>`, iconSize: [18, 18], iconAnchor: [9, 9] });

  const MODE_COLOR = { bayes: "#4f46e5", low: "#22c55e", medium: "#f59e0b", high: "#ef4444" };
  const MODES = ["bayes", "low", "medium", "high"];
  function congColor(c) {  // 0 .. 0.95 -> green .. red
    const x = Math.max(0, Math.min(1, c / 0.95));
    const stops = [[0, [34, 197, 94]], [0.4, [250, 204, 21]], [0.7, [249, 115, 22]], [1, [220, 38, 38]]];
    for (let i = 1; i < stops.length; i++) {
      if (x <= stops[i][0]) {
        const [a, ca] = stops[i - 1], [b, cb] = stops[i], f = (x - a) / (b - a);
        return `rgb(${ca.map((v, j) => Math.round(v + f * (cb[j] - v))).join(",")})`;
      }
    }
    return "rgb(220,38,38)";
  }

  // ---------- place autocomplete ----------
  const chosen = { from: null, to: null };  // {id, label}
  function placeName(p) {
    const mn = p.name_mn, en = p.name_en;
    if (lang === "en") return en || mn;
    return mn || en;
  }
  function placeSub(p) {
    const other = lang === "en" ? p.name_mn : p.name_en;
    const bits = [p.type.replace(/_/g, " ")];
    if (p.area) bits.push(p.area);
    if (other && other !== placeName(p)) bits.unshift(other);
    return bits.join(" · ");
  }

  function autocomplete(key) {
    const input = $(key), list = input.parentElement.querySelector(".sugg");
    let items = [], active = -1, timer = null, seq = 0;
    const close = () => { list.innerHTML = ""; items = []; active = -1; input.setAttribute("aria-expanded", "false"); };
    const pick = (p) => {
      chosen[key] = { id: p.id, label: placeName(p) };
      input.value = placeName(p);
      close();
    };
    const draw = () => {
      list.innerHTML = items.length ? items.map((p, i) =>
        `<li role="option" data-i="${i}" class="${i === active ? "on" : ""}"><span class="n">${esc(placeName(p))}</span>` +
        `<span class="m">${esc(placeSub(p))}${p.far ? ` · <span class="warn">${esc(t("far")(p.snap_m))}</span>` : ""}</span></li>`).join("")
        : `<li class="m">${esc(t("nothing"))}</li>`;
      input.setAttribute("aria-expanded", "true");
    };
    input.addEventListener("input", () => {
      chosen[key] = null;
      clearTimeout(timer);
      const q = input.value.trim();
      if (q.length < 2) return close();
      timer = setTimeout(async () => {
        const my = ++seq;
        try {
          const r = await fetch(`/api/places?q=${encodeURIComponent(q)}&limit=10`);
          const j = await r.json();
          if (my !== seq) return;
          items = j.results || []; active = items.length ? 0 : -1; draw();
        } catch { close(); }
      }, 160);
    });
    input.addEventListener("keydown", (e) => {
      if (!items.length) return;
      if (e.key === "ArrowDown") { active = (active + 1) % items.length; draw(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { active = (active - 1 + items.length) % items.length; draw(); e.preventDefault(); }
      else if (e.key === "Enter" && active >= 0) { pick(items[active]); e.preventDefault(); }
      else if (e.key === "Escape") close();
    });
    list.addEventListener("mousedown", (e) => {
      const li = e.target.closest("li[data-i]");
      if (li) { pick(items[+li.dataset.i]); e.preventDefault(); }
    });
    input.addEventListener("blur", () => setTimeout(close, 120));
  }
  autocomplete("from");
  autocomplete("to");

  $("swap").addEventListener("click", () => {
    [chosen.from, chosen.to] = [chosen.to, chosen.from];
    [$("from").value, $("to").value] = [$("to").value, $("from").value];
  });

  // ---------- departure ----------
  function ubNow() {
    const parts = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Ulaanbaatar", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23"
    }).formatToParts(new Date()).map((p) => [p.type, p.value]));
    return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`;
  }
  $("now").addEventListener("click", () => { $("depart").value = ubNow(); });

  // ---------- query <-> URL ----------
  function params() {
    const p = new URLSearchParams();
    p.set("from", chosen.from ? chosen.from.id : $("from").value.trim());
    p.set("to", chosen.to ? chosen.to.id : $("to").value.trim());
    p.set("depart", ($("depart").value || ubNow()).replace("T", " "));
    const w = document.querySelector('input[name="weather"]:checked').value;
    if (w) p.set("weather", w);
    for (const k of ["time", "day", "school"]) if ($(k).value) p.set(k, $(k).value);
    return p;
  }

  function fromUrl() {
    const q = new URLSearchParams(location.search);
    if (q.get("depart")) $("depart").value = q.get("depart").replace(" ", "T");
    const w = q.get("weather") || "";
    const r = document.querySelector(`input[name="weather"][value="${CSS.escape(w)}"]`);
    if (r) r.checked = true;
    for (const k of ["time", "day", "school"]) if (q.get(k)) $(k).value = q.get(k);
    if (q.get("from") && q.get("to")) {
      $("from").value = q.get("from"); $("to").value = q.get("to");
      chosen.from = { id: q.get("from"), label: q.get("from") };
      chosen.to = { id: q.get("to"), label: q.get("to") };
      return true;
    }
    return false;
  }

  // ---------- search ----------
  let last = null, mode = "bayes", ctrl = null;
  function showErr(msg) { $("err").textContent = msg; $("err").hidden = !msg; }

  async function run(push = true) {
    if (!$("from").value.trim() || !$("to").value.trim()) return showErr(t("needPick"));
    showErr("");
    const p = params();
    if (ctrl) ctrl.abort();
    ctrl = new AbortController();
    $("busy").hidden = false; $("go").disabled = true;
    try {
      const r = await fetch(`/api/route?${p}`, { signal: ctrl.signal });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || t("fail"));
      last = j; last.query = p.toString(); mode = "bayes";
      // show the resolved names in the inputs
      for (const [k, end] of [["from", j.start], ["to", j.end]]) {
        if (end.place) { chosen[k] = { id: end.place.id, label: placeName(end.place) }; $(k).value = placeName(end.place); }
      }
      if (push) history.pushState(null, "", `?${p}`);
      render(j, true);
    } catch (e) {
      if (e.name !== "AbortError") showErr(e.message || t("fail"));
    } finally {
      $("busy").hidden = true; $("go").disabled = false;
    }
  }
  $("form").addEventListener("submit", (e) => { e.preventDefault(); run(); });
  window.addEventListener("popstate", () => { if (fromUrl()) run(false); });

  // ---------- results ----------
  const fmt = (x, d = 1) => Number(x).toFixed(d);
  function endLabel(end) { return end.place ? placeName(end.place) : end.label; }

  function render(j, fit = false) {
    $("result").hidden = false;
    $("r-from").textContent = endLabel(j.start);
    $("r-to").textContent = endLabel(j.end);
    const chips = [`<span class="chip k">${esc(j.departure)}</span>`];
    for (const k of ["weather", "time", "day", "school"]) {
      if (j.evidence[k]) chips.push(`<span class="chip k">${esc(t(j.evidence[k]))}</span>`);
      else chips.push(`<span class="chip u">${esc(t(k === "time" ? "tod" : k))}: ${esc(t("unknownChip"))}</span>`);
    }
    $("r-chips").innerHTML = chips.join("");

    const b = j.routes[mode];
    $("r-min").textContent = fmt(b.minutes, 0);
    $("r-km").textContent = fmt(b.km);
    $("r-kmh").textContent = fmt(b.avg_kmh, 0);
    document.querySelector(".headline .muted span:last-child").textContent = mode === "bayes" ? t("expected") : t(mode);

    $("r-p").innerHTML = ["low", "medium", "high"].map((l) =>
      `<div class="bar"><span>${esc(t(l))}</span><span class="t"><span class="f" style="width:${(100 * j.p[l]).toFixed(1)}%;background:${MODE_COLOR[l]}"></span></span>` +
      `<span class="v">${Math.round(100 * j.p[l])}%</span></div>`).join("");

    $("r-modes").innerHTML = MODES.map((m) => {
      const r = j.routes[m];
      return `<tr class="m ${m === mode ? "on" : ""}" data-m="${m}"><td><span class="sw" style="background:${MODE_COLOR[m]}"></span>${esc(t(m))}` +
        `${m !== "bayes" ? ` <span class="muted small">${Math.round(100 * j.p[m])}%</span>` : ""}</td>` +
        `<td>${fmt(r.minutes)}</td><td>${fmt(r.km)}</td><td>${fmt(r.avg_kmh, 0)}</td></tr>`;
    }).join("");
    $("r-mix").textContent = t("mix")(fmt(j.mix_minutes), fmt(j.routes.bayes.free_minutes));

    const roads = b.roads.length ? b.roads : [t("noRoads")];
    $("r-roads").innerHTML = roads.map((r) => `<li>${esc(r)}</li>`).join("");

    const q = new URLSearchParams(j.query);
    q.set("mode", mode); q.set("cam", "follow"); q.set("play", "1");
    $("r-3d").href = `/drive?${q}`;

    drawMap(j, fit);
  }

  $("r-modes").addEventListener("click", (e) => {
    const tr = e.target.closest("tr[data-m]");
    if (!tr || !last) return;
    mode = tr.dataset.m;
    render(last);
  });

  function drawMap(j, fit) {
    layer.clearLayers();
    // the other modes, faint, underneath
    for (const m of MODES) {
      if (m === mode) continue;
      const lines = j.routes[m].segs.map((s) => s.line);
      L.polyline(lines, { color: MODE_COLOR[m], weight: 4, opacity: 0.28, interactive: false }).addTo(layer);
    }
    // the chosen mode: outline + each street coloured by its congestion
    const r = j.routes[mode];
    L.polyline(r.segs.map((s) => s.line), { color: dark ? "#0b0f19" : "#1f2937", weight: 9, opacity: 0.55, interactive: false }).addTo(layer);
    for (const s of r.segs) {
      L.polyline(s.line, { color: congColor(s.c), weight: 6, opacity: 1 })
        .bindTooltip(`${esc(s.road)} · ${fmt(s.kmh, 0)} km/h`, { sticky: true })
        .addTo(layer);
    }
    L.marker([j.start.lat, j.start.lon], { icon: pin("a"), title: endLabel(j.start) }).addTo(layer);
    L.marker([j.end.lat, j.end.lon], { icon: pin("b"), title: endLabel(j.end) }).addTo(layer);
    if (fit) {
      const all = MODES.flatMap((m) => j.routes[m].segs.flatMap((s) => s.line));
      map.fitBounds(L.latLngBounds(all), { padding: [40, 40] });
    }
  }

  // ---------- start ----------
  applyLang();
  if (fromUrl()) run(false);
  else $("depart").value = ubNow();
})();
