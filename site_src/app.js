/* Headwind page: renders data/snapshot.json. All text from data goes through esc(). */
(function () {
  "use strict";

  function esc(v) {
    return String(v === null || v === undefined ? "" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  // An address taken from a source's own data (a feed, a court's page, a register) becomes a link only when it is
  // http or https. esc() makes it safe inside the attribute, not as an address: "javascript:..." has no character
  // esc() changes.
  function href(u) {
    u = String(u === null || u === undefined ? "" : u).trim();
    return /^https?:\/\//i.test(u) ? esc(u) : "#";
  }
  function pct(v) { return (v > 0 ? "+" : "") + Number(v).toFixed(1) + "%"; }
  function zText(v) { return v === null || v === undefined ? "no baseline" : (v > 0 ? "+" : "") + Number(v).toFixed(2); }
  // A local-food reading is flagged by z, or by the food lane's own rank rule (above the 95th percentile of its past
  // 3-month changes) or run rule (six or more monthly rises in a row). Say which fired, so z below 3.5 is not a puzzle.
  function foodRules(w) {
    var r = w.rules || [], b = [];
    if (r.indexOf("z") >= 0) { b.push("z of 3.5 or more"); }
    if (r.indexOf("rank") >= 0) { b.push("above the 95th percentile of its past changes"); }
    if (r.indexOf("run") >= 0) { b.push(w.rise_run + " monthly rises in a row"); }
    return b.length ? " (flagged by: " + b.join("; ") + ")" : "";
  }
  // FAO's price-anomaly indicator on a country's series (fao_ifpa): shares in FAO's two high classes, then the median.
  function ifpaText(w) {
    var f = w.fao_ifpa;
    if (!f) { return "too few series with five years of prices"; }
    return Math.round(f.share_high * 100) + "% abnormally high, " + Math.round(f.share_moderate * 100) +
      "% moderately high (median " + (f.median > 0 ? "+" : "") + Number(f.median).toFixed(2) + ", " + f.series + " series)";
  }
  // What stopped a reading, in plain words: a source's error is recorded as Python states it ("<urlopen error [Errno
  // 110] Connection timed out>"), and the data files keep it that way. Text before and after the error stays.
  var ERROR_TEXT = /(?:\b\w*(?:Error|Exception|Timeout|Refused|Aborted|Reset|Disconnected|BadZipFile|IncompleteRead|BadStatusLine)\b: ?|<urlopen error|\[Errno|HTTP Error \d)[\s\S]*?(?=\); |$)/;
  var ERROR_WORDS = [
    [/certificate|\bSSL/i, "the site's security certificate could not be checked"],
    [/Errno 11001|Errno -[235]\b|getaddrinfo|name resolution|name or service/i, "the site's address could not be found"],
    [/Errno 111\b|refused/i, "the site refused the connection"],
    [/Errno 110\b|timed? ?out|past its time limit/i, "the site did not answer in time"],
    [/Errno 10[1-4]\b|unreachable|reset by peer|aborted|closed connection|Disconnected|IncompleteRead|EOF occurred/i, "the connection was lost"]
  ];
  // Python's own messages, which can arrive without the name of their error.
  var CODE_WORDS = /has no attribute|not subscriptable|not iterable|index out of range|invalid literal|unpack|codec can't|Expecting value|not well-formed|mismatched tag|no element found|not a zip file|^['"][^'"]*['"]$/;
  function plainError(text) {
    text = String(text === null || text === undefined ? "" : text).trim();
    function words(found) {
      var http = /HTTP Error (\d{3})/.exec(found);
      if (http) { return "the site answered with error " + http[1]; }
      for (var i = 0; i < ERROR_WORDS.length; i++) { if (ERROR_WORDS[i][0].test(found)) { return ERROR_WORDS[i][1]; } }
      var own = /^(?:ValueError|RuntimeError): ?([\s\S]+)$/.exec(found);     // Headwind's own sentence
      return own && !CODE_WORDS.test(own[1]) && !ERROR_TEXT.test(own[1]) ? own[1] : "the reply was not in the form Headwind expects";
    }
    if (ERROR_TEXT.test(text)) { return text.replace(ERROR_TEXT, words); }
    return CODE_WORDS.test(text) ? "the reply was not in the form Headwind expects" : text;
  }
  function plainErrors(list) { return list.map(plainError).join("; "); }
  function rate(v) { return v === null || v === undefined ? "" : Math.round(v * 100) + "%"; }
  // Where an item comes from, in plain words: a series Headwind measures against its own past, a government's or a
  // court's own publication, a filing not yet published, or a publisher's calendar.
  var SOURCE_KIND = {
    measured: ["Measured", "Headwind's reading of a published price or rate against its own past changes"],
    list: ["Official list", "The change between two of Headwind's readings of the publisher's own list"],
    record: ["Official record", "The publisher's own document, as titled"],
    court: ["Official record", "The court's own decision, as the court lists it; not summarized here"],
    filed: ["Filed, not yet published", "On public inspection at the Office of the Federal Register before publication"],
    signed: ["Signed, not yet published", "On the White House's site, not yet in the Federal Register"],
    scheduled: ["Scheduled", "The publisher's own calendar; dates can move"]
  };
  function kindBadge(k) { var s = SOURCE_KIND[k]; return s ? '<span class="badge" title="' + esc(s[1]) + '">' + esc(s[0]) + "</span> " : ""; }
  // Readings whose change is a new unit or currency in the source's file, not a move (headwind/stats.py UNIT_JUMP).
  function heldNote(s, food, names) {
    var bits = [];
    function add(rows, what, before) {
      rows.forEach(function (r) {
        if (!r.held || r.stale) { return; }
        var q = r.held.ratio;
        bits.push((names[r.country] || r.country) + ", " + what + " for " + r.period + " (" +
          (q >= 1 ? Math.round(q).toLocaleString() + " times" : "about 1/" + Math.round(1 / q).toLocaleString() + " of") + " " + before + ")");
      });
    }
    add(food, "local food prices", "the level three months before");
    add(s.fx_official || [], "official rate", "the month before");
    add(s.market_fx || [], "market rate", "the month before");
    var el = document.getElementById("held-note");
    el.hidden = !bits.length;
    el.textContent = bits.length ? "Change held back, because a move this large is more likely a new unit or currency in the source's file: " + bits.join("; ") + "." : "";
  }
  function flag(a) { return a ? ' <span class="badge badge-warn">unusual</span>' : ""; }
  var T = window.TicTime;
  function when(iso) {
    // House rule: the viewer's own zone by default, the zone always named, changed from the Time menu.
    if (T && iso) { try { return T.format(iso, { year: true }); } catch (e) { /* fall through */ } }
    try {
      return new Date(iso).toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" });
    } catch (e) { return iso; }
  }
  // Each cell carries its column's name, which the widest tables show beside the value on a phone (style.css). A cell
  // of more than 14 characters may wrap, and on a phone so may a shorter one with a space in it. A number or a date
  // stays on one line.
  function wraps(c) {
    var text = String(c).replace(/<[^>]*>/g, "").trim();
    return text.length > 14 ? ' class="wraps"' : text.indexOf(" ") >= 0 ? ' class="wraps-narrow"' : "";
  }
  function table(id, head, rows) {
    var el = document.getElementById(id);
    if (!el) { return; }
    if (!rows.length) { el.outerHTML = '<p class="small muted">No data.</p>'; return; }
    el.innerHTML = "<thead><tr>" + head.map(function (h) { return "<th scope=\"col\">" + esc(h) + "</th>"; }).join("") +
      "</tr></thead><tbody>" + rows.map(function (r) { return "<tr>" + r.map(function (c, i) {
        return "<td" + wraps(c) + ' data-label="' + esc(head[i]) + '">' + c + "</td>";
      }).join("") + "</tr>"; }).join("") + "</tbody>";
  }

  // Elsewhere today: the watched countries, strongest first (readings outside the normal range and HW-WP-2
  // indicators first, then the largest |z| of a current reading).
  function relatedCountries(view, names) {
    var box = document.getElementById("tic-related");
    if (!box || !window.TicRelated || !view.length) { return; }
    function strength(r) {
      var flags = (r.indicators_present || []).length, z = 0;
      [r.daily, r.official, r.market, r.local_food].forEach(function (x) {
        if (!x || x.stale) { return; }
        if (x.anomaly) { flags += 1; }
        if (typeof x.z === "number") { z = Math.max(z, Math.abs(x.z)); }
      });
      return [flags, z];
    }
    var ranked = view.map(function (r, i) { return { cc: r.country, s: strength(r), i: i }; }).filter(function (r) { return r.cc; });
    ranked.sort(function (a, b) { return (b.s[0] - a.s[0]) || (b.s[1] - a.s[1]) || (a.i - b.i); });
    TicRelated.render(box, { countries: ranked.map(function (r) { return r.cc; }), here: "headwind", names: names, level: 2 });
  }

  // A table that scrolls sideways must be reachable by keyboard (WCAG 2.1.1): each .scroll box is a focusable region
  // named by its card's heading.
  function regions() {
    document.querySelectorAll("main .scroll").forEach(function (b) {
      if (b.hasAttribute("tabindex")) { return; }
      var card = b.closest(".card"), h = card && card.querySelector("h2[id]");
      b.tabIndex = 0;
      b.setAttribute("role", "region");
      if (h) { b.setAttribute("aria-labelledby", h.id); } else { b.setAttribute("aria-label", "Table"); }
    });
  }

  // An empty list or a zero says whether its sources were read, in the kit's words (docs/empty-results.md). `kit` is
  // the kit's module; without it nothing is claimed to have been read.
  var kit = null;
  var SOURCE = {
    "ecb-eurofxref": "the European Central Bank", "eia-spot": "the US Energy Information Administration",
    "fao-ffpi": "the FAO Food Price Index", "worldbank-pinksheet": "the World Bank Pink Sheet",
    "wfp-food-prices-hdx": "the World Food Programme", "worldbank-gem": "the World Bank Global Economic Monitor",
    "ofac-sdn": "OFAC", "un-sc-consolidated": "the UN Security Council", "eu-fsf": "the EU", "uk-sanctions-list": "the UK",
    "dgtresor-gels": "France", "gac-sema": "Canada", "dfat-consolidated": "Australia", "mof-jp-sanctions": "Japan",
    "trade-gov-csl": "the US Consolidated Screening List", "un-press": "the UN's press feed"
  };
  var LISTS = ["ofac-sdn", "un-sc-consolidated", "eu-fsf", "uk-sanctions-list", "dgtresor-gels", "gac-sema",
    "dfat-consolidated", "mof-jp-sanctions", "trade-gov-csl"];
  var PRICES = ["eia-spot", "fao-ffpi", "worldbank-pinksheet"];
  var UNUSUAL = ["ecb-eurofxref"].concat(PRICES, ["wfp-food-prices-hdx", "worldbank-gem"], LISTS);
  function emptyState(s, lanes, what) {
    if (!kit) { return null; }
    var named = {};
    lanes.forEach(function (l) { named[l] = SOURCE[l] || l; });
    return kit.emptyResult(s.health, named, what);
  }
  function emptyText(r) {  // the kit's sentence, already escaped; tic-time.js then shows its times in the reader's zone
    return r ? r.html.replace('class="empty"', 'class="small muted"')
      : '<p class="small muted">Could not check whether the sources were read.</p>';
  }
  function unreadZero(n, r) { return n === 0 && !(r && r.state === "nothing_found"); }

  function render(s) {
    var names = s.country_names || {};
    var fx = (s.fx || []).slice().sort(function (a, b) { return Math.abs(b.z || 0) - Math.abs(a.z || 0); });
    var en = s.energy || [], fao = s.fao || [], ps = s.pinksheet || [], lf = s.local_food || [];
    var fresh = lf.filter(function (w) { return !w.stale; });

    document.getElementById("asof").textContent = "Collected " + when(s.generated_at) + ". Method " + (s.method_version || "") + ".";

    var an = [], far = null;
    // Each unusual reading, and the one furthest from its own normal (largest |z|) for today's reading.
    function add(text, z, kind) { an.push({ text: text, kind: kind || "measured" }); if (typeof z === "number" && (!far || Math.abs(z) > Math.abs(far.z))) { far = { text: text, z: z }; } }
    // One common move against the dollar (10 or more currencies unusual the same way) is one line, not one per currency.
    var common = fx.filter(function (f) { return f.common_move; });
    if (common.length) {
      add("US dollar: " + (common[0].direction === "weaker" ? "stronger" : "weaker") + " against " + common.length + " of " + fx.length +
        " currencies at once in 5 business days (" + common.map(function (f) { return f.currency; }).sort().join(", ") + ")", null);
    }
    fx.forEach(function (f) { if (f.anomaly && !f.common_move) { add((names[f.country] || f.currency) + " (" + f.currency + "): " + Math.abs(f.change_pct).toFixed(1) + "% " + f.direction + " against the US dollar in 5 business days, z " + zText(f.z), f.z); } });
    en.forEach(function (e) { if (e.anomaly) { add(e.name + ": " + pct(e.change_pct) + " in 5 trading days, z " + zText(e.z), e.z); } });
    fao.forEach(function (c) { if (c.anomaly) { add(c.name + " (" + c.period + "): " + pct(c.change_pct) + " on the month, z " + zText(c.z) + foodRules(c), c.z); } });
    ps.forEach(function (c) { if (c.anomaly) { add(c.name + " (" + c.period + "): " + pct(c.change_pct) + " on the month, z " + zText(c.z), c.z); } });
    (s.sanctions || []).concat(s.screening || []).forEach(function (d) { if (d.anomaly) { add(d.list_name + ": a batch of new listings larger than the list's usual (" + (d.national ? d.national.added + " national" : d.added) + " added, seen " + String(d.detected_at).slice(0, 10) + ")", null, "list"); } });
    fresh.forEach(function (w) { if (w.anomaly) { add((names[w.country] || w.country) + ": local food prices " + pct(w.median_change_pct) + " in 3 months, z " + zText(w.z) + foodRules(w), w.z); } });
    (s.fx_official || []).forEach(function (o) { if (o.anomaly) { add((names[o.country] || o.country) + ": official exchange rate " + Math.abs(o.change_pct).toFixed(1) + "% " + o.direction + " against the US dollar in " + o.period + ", z " + zText(o.z), o.z); } });
    (s.market_fx || []).forEach(function (w) { if (w.anomaly) { add((names[w.country] || w.country) + ": " + (w.unofficial ? "unofficial " : "") + "market exchange rate " + Math.abs(w.median_change_pct).toFixed(1) + "% " + w.direction + " against the US dollar in " + w.period + ", z " + zText(w.z), w.z); } });
    document.getElementById("anomalies").innerHTML = an.length
      ? an.map(function (t) { return '<div class="row">' + kindBadge(t.kind) + esc(t.text) + "</div>"; }).join("")
      : emptyText(emptyState(s, UNUSUAL, "readings outside their normal range"));

    // Today's reading (tic-shell): from this collection, no fixed counts; "unusual" is against each series' own past.
    var rd = document.getElementById("reading");
    rd.innerHTML = '<span class="tic-reading-k">Today’s reading</span>' + (an.length
      ? "<b>" + an.length + "</b> reading" + (an.length === 1 ? " is" : "s are") + " outside " + (an.length === 1 ? "its" : "their") +
        " own normal range in this collection." + (far ? " Furthest out: " + esc(far.text) + "." : "")
      : emptyText(emptyState(s, UNUSUAL, "readings outside their own normal range")));

    document.getElementById("tiles").innerHTML = [
      ["Unusual now", an.length, UNUSUAL, "readings outside their normal range"], ["Currencies", fx.length, ["ecb-eurofxref"], "currencies"],
      ["Energy, food and commodity series", en.length + fao.length + ps.length, PRICES, "price series"],
      ["Countries with local prices", fresh.length, ["wfp-food-prices-hdx"], "countries with local prices"]
    ].map(function (t) {
      var r = emptyState(s, t[2], t[3]), unread = unreadZero(t[1], r);
      return '<div class="tile"' + (unread && r ? ' title="' + esc(r.sentence) + '"' : "") + '><span class="k">' + esc(t[0]) +
        '</span><span class="v">' + (unread ? "–" : esc(t[1])) + "</span>" +
        (unread ? '<span class="k">' + esc(r ? r.label : "Not checked") + "</span>" : "") + "</div>";
    }).join("");
    if (T && T.renderAll) { T.renderAll(document.querySelector("main")); }

    // "How unusual (z)" is the robust z; "How often flagged" is the series' usual flag rate (Terms on this page).
    table("fx-table", ["Currency", "Per US dollar", "5-day change", "How unusual (z)", "How often flagged", "As of"], fx.map(function (f) {
      return [esc((names[f.country] || (f.currency === "EUR" ? "Euro area" : "")) + " " + f.currency) + flag(f.anomaly), esc(Number(f.per_usd).toPrecision(5)),
        esc(Math.abs(f.change_pct).toFixed(1) + "% " + f.direction), esc(zText(f.z)), esc(rate(f.flag_rate)), esc(f.date)];
    }));
    table("energy-table", ["Series", "Price", "5-day change", "How unusual (z)", "As of"], en.map(function (e) {
      return [esc(e.name) + flag(e.anomaly), esc(Number(e.price).toFixed(2)), esc(pct(e.change_pct)), esc(zText(e.z)), esc(e.date)];
    }));
    table("fao-table", ["Index", "Value", "On the month", "How unusual (z)", "Month"], fao.map(function (c) {
      return [esc(c.name) + flag(c.anomaly), esc(Number(c.value).toFixed(1)), esc(pct(c.change_pct)), esc(zText(c.z)), esc(c.period)];
    }));
    table("pinksheet-table", ["Commodity", "Price", "On the month", "How unusual (z)", "How often flagged", "Month"], ps.map(function (c) {
      return [esc(c.name) + flag(c.anomaly) + (c.critical_list_name ? ' <span class="small muted">critical list</span>' : ""),
        esc(Number(c.value).toLocaleString(undefined, { maximumSignificantDigits: 6 }) + " " + c.unit), esc(pct(c.change_pct)),
        esc(zText(c.z)), esc(rate(c.flag_rate)), esc(c.period)];
    }));
    if (s.pinksheet_updated) { document.getElementById("ps-note").textContent += " The World Bank updated the file on " + s.pinksheet_updated + "."; }
    table("wfp-table", ["Country", "3-month median change", "How unusual (z)", "Series rising", "Price series", "Markets", "Month",
      "FAO price-anomaly indicator"],
      fresh.slice().sort(function (a, b) { return (a.held ? 1 : 0) - (b.held ? 1 : 0) || b.median_change_pct - a.median_change_pct; }).map(function (w) {
        return [esc(names[w.country] || w.country) + flag(w.anomaly), esc(w.held ? "held back" : pct(w.median_change_pct)),
          esc(w.held ? "" : zText(w.z)), esc(w.held ? "" : Math.round(w.share_rising * 100) + "%"), esc(w.series), esc(w.markets), esc(w.period), esc(ifpaText(w))];
      }));
    function num(v) { return v === null || v === undefined ? "" : Number(v).toLocaleString(undefined, { maximumSignificantDigits: 6 }); }
    function cell(x, level, change, period, extra) {
      if (!x) { return '<span class="muted">none</span>'; }
      var bits = [change, x.z === null || x.z === undefined ? "" : "z " + zText(x.z)].filter(function (b) { return b; });
      return esc(level + (bits.length ? " (" + bits.join(", ") + ")" : "")) + flag(x.anomaly && !x.stale) +
        '<br><span class="small muted">' + esc(period + (x.stale ? ", old data" : "") + (extra ? "; " + extra : "")) + "</span>";
    }
    table("country-table", ["Country", "Daily rate (ECB)", "Official, monthly (World Bank)", "Market, monthly (WFP)", "Market against official", "Local food, 3 months"],
      (s.country_view || []).map(function (r) {
        var d = r.daily, o = r.official, m = r.market, f = r.local_food, g = r.market_vs_official;
        return [esc(r.name) + ((r.indicators_present || []).length ? ' <span class="badge badge-warn" title="Headwind\'s indicator numbers: HW-IND-4 a currency, HW-IND-6 local food">' + esc(r.indicators_present.join(", ")) + "</span>" : ""),
          cell(d, d ? d.currency + " " + num(d.per_usd) : "", d ? pct(d.change_pct) + " in 5 days" : "", d ? d.date : "", d && d.note),
          cell(o, o ? num(o.per_usd) : "", o ? (o.held ? "change held back" : pct(o.change_pct) + " on the month") : "", o ? o.period : ""),
          cell(m, m ? (m.split ? num(m.per_usd_low) + " to " + num(m.per_usd_high) : num(m.per_usd_median)) : "", m ? (m.held ? "change held back" : pct(m.median_change_pct) + " on the month") : "", m ? m.period : "",
            m ? m.markets + " market" + (m.markets === 1 ? "" : "s") + (m.unofficial ? ", unofficial" : "") + (m.split ? ", too far apart to be one market" : "") : ""),
          g ? esc(pct(g.pct)) + (g.caveat ? ' <span class="badge">caveat</span>' : "") + '<br><span class="small muted">' + esc(g.period) + (g.caveat ? "; " + esc(g.caveat) : "") + "</span>" : '<span class="muted">none</span>',
          f ? cell(f, f.held ? "change held back" : pct(f.median_change_pct), "", f.period) : '<span class="muted">' + esc(r.local_food_missing || "none") + "</span>"];
      }));
    document.getElementById("country-note").textContent = "No official monthly rate: " + ((s.fx_official_missing || []).map(function (m) { return names[m.country] || m.country; }).join(", ") || "none") +
      ". A badge names the HW-WP-2 indicators present (HW-IND-4 a currency, HW-IND-6 local food). The World Bank last updated its monthly rates " + (s.fx_official_updated || "on a date it does not give") + ".";
    relatedCountries(s.country_view || [], names);
    heldNote(s, fresh, names);
    var gone = lf.filter(function (w) { return w.stale; }).map(function (w) { return (names[w.country] || w.country) + " (newest month " + w.period + ")"; })
      .concat((s.local_food_missing || []).map(function (m) { return (names[m.country] || m.country) + " (" + m.reason + ")"; }));
    document.getElementById("wfp-missing").textContent = gone.length ? "No recent data: " + gone.join("; ") + "." : "";

    // Dates that share a day and a title stem (one notice per country, as in a USTR Section 301 batch) become one row
    // that opens to the list. Fewer than three never group, so the single scheduled decisions stay as they are.
    function eventStem(e) {
      return String(e.title).replace(/ \(date named in the rule\)$/, "").replace(/(Practices|Investigation) of (the )?.+? (Relating|Concerning|Regarding)/, "$1 of {country} $3");
    }
    function eventLabel(stem) {
      var m = /^(.+?): .*Section 301 Investigation.* Relating to (.+)$/.exec(stem);
      return m ? m[1] + " Section 301, " + m[2].replace(/\s+in Manufacturing Sectors$/, "").replace(/^Structural/, "structural").replace(/ and Production$/, "") : stem;
    }
    var evGroups = {}, evOrder = [];
    (s.events || []).forEach(function (e) {
      var k = e.date + "|" + eventStem(e);
      if (!evGroups[k]) { evGroups[k] = []; evOrder.push(k); }
      evGroups[k].push(e);
    });
    document.getElementById("calendar").innerHTML = evOrder.map(function (k) {
      var g = evGroups[k], e = g[0];
      if (g.length < 3) {
        return g.map(function (x) {
          return '<div class="row"><div class="row-title"><span>' + kindBadge("scheduled") + esc(x.title) + '</span><span class="badge">' + esc(x.date) + "</span></div></div>";
        }).join("");
      }
      return '<div class="row"><div class="row-title"><span>' + kindBadge("scheduled") + esc(eventLabel(eventStem(e)) + ": " + g.length + " notices") + '</span><span class="badge">' + esc(e.date) + "</span></div>" +
        '<details class="small"><summary>Show the ' + g.length + " notices</summary>" + g.map(function (x) {
          return '<div><a href="' + href((x.source || {}).url || "") + '" rel="noopener">' + esc(x.title) + "</a></div>";
        }).join("") + "</details></div>";
    }).join("") || '<p class="small muted">No dates collected.</p>';

    var lists = s.sanctions_lists || [];
    document.getElementById("sanction-lists").innerHTML = lists.map(function (l) {
      var types = Object.keys(l.by_type || {}).map(function (k) { return k + " " + Number(l.by_type[k]).toLocaleString(); }).join(", ");
      var note = l.error ? " The last run (" + when(l.failed_at) + ") could not read this list: " + plainError(l.error) + ". These figures are from the last good reading, " + when(l.checked_at) + "." : "";
      return '<div class="row"><div class="row-title"><span><a href="' + href(l.url) + '" rel="noopener">' + esc(l.name) + '</a></span><span class="badge">' + esc(Number(l.total).toLocaleString()) + ' entries</span></div><div class="small muted">' +
        esc(types + ". Read " + when(l.checked_at) + "; compared since " + when(l.baseline_set_at) + "." + note) + "</div></div>";
    }).join("") || '<p class="small muted">No list has been read yet.</p>';
    var listName = {};
    lists.forEach(function (l) { listName[l.id] = l.name; });
    function alsoOn(v) { return (v.also_on || []).length ? ", also on " + v.also_on.map(function (l) { return listName[l] || l; }).join(" and ") : ""; }
    var vc = s.vessel_crosslist || {};
    document.getElementById("vessel-cross").innerHTML = vc.imo_numbers ? '<p class="small muted">' + esc(
      "Ships matched by IMO number: " + Number(vc.imo_numbers).toLocaleString() + " numbers, " +
      Number(vc.on_both).toLocaleString() + " on both the OFAC and UK lists, " +
      (vc.on_two_or_more !== undefined ? Number(vc.on_two_or_more).toLocaleString() + " on two or more of the OFAC, UK, French, Canadian, Australian and Japanese lists, " : "") +
      Number((vc.only || {})["ofac-sdn"] || 0).toLocaleString() + " on OFAC's only, " +
      Number((vc.only || {})["uk-sanctions"] || 0).toLocaleString() + " on the UK's only, " +
      Number((vc.only || {})["france-gels"] || 0).toLocaleString() + " on France's only, " +
      Number((vc.only || {})["canada-sema"] || 0).toLocaleString() + " on Canada's only, " +
      Number((vc.only || {})["australia-dfat"] || 0).toLocaleString() + " on Australia's only, " +
      Number((vc.only || {})["japan-mof"] || 0).toLocaleString() + " on Japan's only; " +
      Number((vc.without_imo || {})["ofac-sdn"] || 0) + " OFAC, " + Number((vc.without_imo || {})["uk-sanctions"] || 0) +
      " UK, " + Number((vc.without_imo || {})["france-gels"] || 0) + " French, " + Number((vc.without_imo || {})["canada-sema"] || 0) +
      " Canadian and " + Number((vc.without_imo || {})["australia-dfat"] || 0) +
      " Australian entries give no IMO number (Australia's ships under UN regimes are counted only, not matched)." + ((vc.from_earlier_run || []).length ? " From an earlier reading: " + vc.from_earlier_run.join(", ") + "." : "")) +
      ' <a href="data/vessels.json">Every ship, with each list\'s entry ids, name and flag</a>.</p>' : "";
    // Which publisher listed a ship first, by the lists' own dates (OFAC, UK, Canada, Japan).
    var vl = s.vessel_lead || {};
    var short = { "ofac-sdn": "OFAC", "uk-sanctions": "the UK", "canada-sema": "Canada", "japan-mof": "Japan" };
    var cap = { "ofac-sdn": "OFAC", "uk-sanctions": "UK", "canada-sema": "Canada", "japan-mof": "Japan" };
    function firstText(p, l) {
      var f = (p.first || {})[l] || {};
      return short[l] + " first for " + Number(f.ships || 0).toLocaleString() + (f.ships ? " (median " + f.median_days + " days, at most " + Number(f.max_days).toLocaleString() + ")" : "");
    }
    document.getElementById("vessel-lead").innerHTML = (vl.pairs || []).length ? '<p class="small muted">' + esc(
      "Who listed a ship first, by each list's own date: " + Number(vl.ships_on_two_or_more_dated || 0).toLocaleString() +
      " ships are on two or more of the OFAC, UK, Canadian and Japanese lists. " + vl.pairs.map(function (p) {
        return cap[p.lists[0]] + " and " + cap[p.lists[1]] + ", " + Number(p.ships).toLocaleString() + " ships: " +
          firstText(p, p.lists[0]) + ", " + firstText(p, p.lists[1]) + ", same day " + Number(p.same_day).toLocaleString();
      }).join("; ") + ". Each list's ship dates run " + Object.keys(vl.date_range || {}).map(function (l) {
        var r = vl.date_range[l];
        return "for " + short[l] + (r[0] === r[1] ? " only on " + r[0] : " from " + r[0] + " to " + r[1]);
      }).join(", ") + ", so a list whose ship measure began later can only follow. OFAC's date is the day its entry was created. France's and Australia's files give no date. These are the publishers' dates: they measure the publishers, not Headwind, and say nothing about the ship.") +
      ' <a href="data/lead-time.json">Every ship, with each list\'s date</a>.</p>' : "";
    // ideas#264: a bare two-letter country code (some lists print RU, UA) reads as the country's name; names pass through.
    var REGION = (function () { try { return new Intl.DisplayNames(["en"], { type: "region" }); } catch (e) { return null; } })();
    function country(c) {
      if (REGION && /^[A-Z]{2}$/.test(c || "")) { try { var n = REGION.of(c); if (n && n !== c && n !== "Unknown Region") { return n; } } catch (e) { } }
      return c;
    }
    function counts(o) { return Object.keys(o || {}).slice(0, 6).map(function (k) { return country(k) + " " + o[k]; }).join(", "); }
    function batchWhy(x) {   // which rule marked a batch (headwind/batches.py); one marked before headwind-1.15 met z
      var words = { z: "z of 3.5 or more", rank: "larger than 95% of them" };
      return x.anomaly ? ", unusual: " + (x.rules || ["z"]).map(function (r) { return words[r]; }).join(" and ") : "";
    }
    function batchLine(lines, d) {
      var b = d.batches || [];
      if (!b.length) { return; }
      lines.push("Designation batches: " + b.map(function (x) {
        var z = x.z === null || x.z === undefined ? "no baseline yet" : "z " + zText(x.z);
        return x.basis === "designation date"
          ? x.date + ", " + x.size + " entries with that date (" + x.added + " in this change; " + z + " against " + x.baseline_n + " earlier dates" + batchWhy(x) + ")"
          : x.added + " added at once (" + z + " against " + x.baseline_n + " earlier changes Headwind saw" + batchWhy(x) + ")";
      }).join("; ") + ".");
    }
    // headwind-1.9: people and organizations named, as the publisher prints them. A removed entry is no longer on
    // the list; it is shown for the 30 days a change is kept, then goes.
    var NAMES_SHOWN = 40;
    function who(r) {
      var bits = [r.type, (r.programs || []).join("; ")].filter(Boolean);
      if ((r.countries || []).length) { bits.push((r.countries || []).map(country).join(", ")); }
      if (r.listed) { bits.push("listed " + r.listed); }
      return r.name + " (" + bits.join(", ") + ")";
    }
    function changedWho(r) {
      var what = [];
      if (r.name_before) { what.push("was " + r.name_before); }
      else if (r.aliases_changed) { what.push("its other names changed"); }
      if (r.type_before) { what.push("was " + r.type_before); }
      if ((r.gained || []).length) { what.push("programs gained " + r.gained.join(", ")); }
      if ((r.lost || []).length) { what.push("programs lost " + r.lost.join(", ")); }
      if (r.countries_before) { what.push("address countries were " + (r.countries_before.map(country).join(", ") || "none")); }
      return r.name + " (" + r.type + "; " + (what.join("; ") || "details changed") + ")";
    }
    function named(d) {
      var groups = [["Named, added", (d.named_added || []).map(who)],
        ["Named, changed", (d.named_changed || []).map(changedWho)],
        ["Removed, no longer on the list (seen " + when(d.detected_at) + ")", (d.named_removed || []).map(who)]];
      var html = groups.filter(function (g) { return g[1].length; }).map(function (g) {
        // Each group of names opens on a press (19 Nov 2026: the names made the Sanctions section 9,800 px tall on a
        // phone); the counts above stay in view. Printing opens them (style.css).
        var shown = g[1].slice(0, NAMES_SHOWN), more = g[1].length - shown.length;
        return '<details class="more names"><summary>' + esc(g[0] + ": " + g[1].length) + '</summary><div class="small">' + esc(shown.join("; ") + ".") +
          (more > 0 ? ' <a href="data/list-changes.json">' + esc(more + " more in the data file") + "</a>" : "") + "</div></details>";
      }).join("");
      if (d.unnamed_removed) { html += '<div class="small muted">' + esc(d.unnamed_removed + " removed from a reading kept before names were carried: counted only.") + "</div>"; }
      return html;
    }
    function edited(lines, d) {
      if (!d.changed) { return; }
      var bits = ["Changed " + d.changed + " that stayed on the list"];
      if (Object.keys(d.programs_gained || {}).length) { bits.push("programs gained: " + counts(d.programs_gained)); }
      if (Object.keys(d.programs_lost || {}).length) { bits.push("programs lost: " + counts(d.programs_lost)); }
      lines.push(bits.join("; ") + ".");
    }
    document.getElementById("sanction-deltas").innerHTML = (s.sanctions || []).map(function (d) {
      var lines = [], nat = d.national, rest = d.restated, base = nat || d;
      if (base.added) { lines.push((nat ? "National freezes added" : "Added") + " by program: " + counts(base.added_by_program) + ". By type: " + counts(base.added_by_type) + "."); }
      if (base.removed) { lines.push((nat ? "National freezes removed" : "Removed") + " by program: " + counts(base.removed_by_program) + "."); }
      if (rest) { lines.push("Restating EU and UN measures (read on those lists too, so counted, not scored): " + rest.added + " added, " + rest.removed + " removed, " + rest.changed + " changed."); }
      function ships(word, vs) {
        if (!vs || !vs.length) { return; }
        lines.push("Vessels " + word + ": " + vs.map(function (v) {
          return (v.name || "unnamed") + " (" + (v.name_is_alias ? "alias, " : "") + (v.imo ? "IMO " + v.imo : "no IMO number given") + (v.flag ? ", flag " + v.flag : "") + alsoOn(v) + ")";
        }).join("; ") + ".");
      }
      ships("added", d.vessels_added); ships("removed", d.vessels_removed);
      if ((d.vessels_rekeyed || []).length) {
        lines.push("Vessels removed and listed again under a new entry id with the same IMO number, counted as the same entry: " + d.vessels_rekeyed.map(function (v) {
          return (v.name || "unnamed") + " (IMO " + v.imo + ", " + v.old_id + " to " + v.list_id + ")";
        }).join("; ") + ".");
      }
      edited(lines, base);
      if ((d.vessels_changed || []).length) {
        lines.push("Vessels still listed whose details changed: " + d.vessels_changed.map(function (v) {
          return (v.name || "unnamed") + (v.imo ? " (IMO " + v.imo + ")" : "") + ": " + Object.keys(v.changed).map(function (f) {
            return f + " " + (v.changed[f][0] || "none") + " to " + (v.changed[f][1] || "none");
          }).join(", ");
        }).join("; ") + ".");
      }
      batchLine(lines, d);
      var head = nat ? d.list_name + ": " + nat.added + " national freezes added, " + nat.removed + " removed" + (nat.changed ? ", " + nat.changed + " changed" : "") + "; " + rest.added + " added and " + rest.removed + " removed restating EU and UN measures"
        : d.list_name + ": " + d.added + " added, " + d.removed + " removed" + (d.changed ? ", " + d.changed + " changed" : "") + (d.rekeyed ? ", " + d.rekeyed + " under a new id" : "");
      return '<div class="row"><div class="row-title"><span>' + kindBadge("list") + esc(head) + flag(d.anomaly) + '</span><span class="badge">seen ' + esc(when(d.detected_at)) + '</span></div><div class="small muted">' + esc(lines.join(" ")) + "</div>" + named(d) + "</div>";
    }).join("") || (lists.length ? emptyText(emptyState(s, LISTS, "list changes in the last 30 days of readings")) : "");

    // The batch rule run over each list's own past (headwind/backtest.py), old rule beside new.
    var bt = s.batch_backtest || {}, done = (bt.lists || []).filter(function (l) { return l.tested; });
    if (done.length) {
      var was = bt.total.result.z, is = bt.total.result.z_or_rank, miss = bt.missed;
      document.getElementById("batch-test-note").innerHTML = esc("On 16 December 2026 the EU's file gained " + miss.added.toLocaleString() +
        " entries of its round of 12 October, the largest on that list, and Headwind's rule at the time left it unmarked (z " + miss.z +
        "). The rule now also marks a batch larger than 95% of the 60 before it. Run over " + bt.total.scored.toLocaleString() + " past batches on " +
        done.length + (done.length === 1 ? " list that dates its" : " lists that date their") + " entries, it finds " + is.hits + " of the " + bt.total.large + " largest rounds, where the earlier rule found " +
        was.hits + ". It also marks " + is.false_alarms + " batches that are not among the largest, where the earlier rule marked " + was.false_alarms + ". ") +
        '<a href="data/batch-backtest.json">Every batch marked or missed</a>.';
      table("batch-test-table", ["List", "Batches scored", "Largest rounds", "Found, earlier rule", "Found, rule now", "False alarms, earlier rule", "False alarms, rule now"],
        done.map(function (l) {
          var a = l.result.z, b = l.result.z_or_rank;
          return [esc(l.name), esc(l.scored), esc(l.large + " (" + l.large_from + " entries or more)"), esc(a.hits), esc(b.hits), esc(a.false_alarms), esc(b.false_alarms)];
        }));
      document.getElementById("batch-test-limits").textContent = bt.yardstick + " " + bt.limits.join(" ");
    } else {
      document.getElementById("batch-test-note").textContent = "No list with dated entries has been read yet.";
    }

    var up = s.un_press || {}, ur = s.un_committee_releases || [];
    document.getElementById("un-releases").innerHTML = (ur.length ? '<p class="small muted">' + ur.map(function (r) {
      return '<a href="' + href(r.url) + '" rel="noopener">' + esc(r.id) + "</a> (" + esc(r.published.slice(0, 10)) + ")";
    }).join(", ") + ".</p>" : emptyText(emptyState(s, ["un-press"], "UN committee releases in the last 60 days"))) +
      '<p class="small muted">' + esc("Document number, date and link only (UN terms of use). The UN's press feed holds its ten newest releases of every kind, so a release can come and go between two of Headwind's readings" +
      (up.checked_at ? "; on the last reading (" + when(up.checked_at) + ") the feed reached back to " + when(up.oldest) + (!up.previous_read ? " (the first reading, so nothing to compare)." : up.may_have_missed ? ", after the reading before it (" + when(up.previous_read) + "): a release in between may be missed." : ", which covers the time since the reading before.") : ".")) + "</p>";

    var so = s.scotus_opinions || [], st = s.scotus_tracked || [];
    document.getElementById("scotus-tracked").innerHTML = st.map(function (t) {
      var last = t.last_entry || {};
      return '<div class="row"><div class="row-title"><span>' + kindBadge("court") + '<a href="' + href(t.url || "") + '" rel="noopener">No. ' + esc(t.docket) + "</a>: " + esc((t.petitioner || "") + " v. " + (t.respondent || "")) + '</span><span class="badge">tariff authority</span></div><div class="small muted">' +
        esc((t.decided ? "Decided " + t.decided + ": " + (t.decision || "") + " " : "Not decided. ") + (last.date ? "Newest docket entry " + last.date + ": " + last.text : "") + (t.error ? " Not read on the last run: " + plainError(t.error) + "." : "")) + "</div></div>";
    }).join("");
    var soShown = 12;
    function soRow(o) {
      return '<div class="row"><div class="row-title"><span>' + kindBadge("court") + '<a href="' + href(o.link) + '" rel="noopener">' + esc(o.title) + "</a>, No. " + esc(o.docket) + '</span><span class="badge">' + esc(o.decided || ("posted " + String(o.posted || "").slice(0, 10))) + '</span></div><div class="small muted">' +
        esc((o.kind === "signed" ? (o.author || "Signed opinion") : "Per curiam (unsigned, for the whole Court)") + "; term 20" + o.term + ". ") + '<a href="' + href(o.docket_url) + '" rel="noopener">Docket</a></div></div>';
    }
    // The newest soShown opinions, then "Show all N" with a find box (tic-fold.js).
    document.getElementById("scotus-opinions").innerHTML = so.length ? '<div data-tic-fold="' + soShown + '" data-tic-fold-find>' + so.map(soRow).join("") + "</div>" +
      ((s.scotus_errors || []).length ? '<p class="small muted">' + esc("Not read on the last run: " + plainErrors(s.scotus_errors) + ".") + "</p>" : "")
      : '<p class="small muted">No opinion read yet.</p>';

    var uj = s.uksc_judgments || [], us = s.uksc_sitemap || {}, ujShown = 12;
    function ujRow(j) {
      var cs = j.cases || [], first = cs[0] || {};
      return '<div class="row"><div class="row-title"><span>' + kindBadge("court") + '<a href="' + href(j.judgment_pdf || first.url || "") + '" rel="noopener">' + esc(j.citation) + "</a>: " +
        cs.map(function (c) { return '<a href="' + href(c.url) + '" rel="noopener">' + esc(c.title) + "</a> (" + esc(c.case_id) + ")"; }).join("; ") +
        '</span><span class="badge">' + esc(j.judgment_date) + "</span></div></div>";
    }
    document.getElementById("uksc-judgments").innerHTML = (uj.length ? '<div data-tic-fold="' + ujShown + '" data-tic-fold-find>' + uj.map(ujRow).join("") + "</div>"
      : '<p class="small muted">No judgment read yet.</p>') +
      (us.pending ? '<p class="small muted">' + esc(us.pending + " case pages are still to be read; the list fills in on the next runs.") + "</p>" : "") +
      ((s.uksc_errors || []).length ? '<p class="small muted">' + esc("Not read on the last run: " + plainErrors(s.uksc_errors) + ".") + "</p>" : "");

    var cj = s.cjeu_judgments || [], cr = s.cjeu_read || {}, cjShown = 12;
    function cjRow(j) {
      var mark = (j.selected ? ' <span class="badge">' + esc(j.selected) + "</span>" : "") +
        (j.restrictive_measures && j.selected !== "restrictive measures" ? ' <span class="badge" title="Restrictive measures is the EU\'s term">sanctions (restrictive measures)</span>' : "");
      return '<div class="row"><div class="row-title"><span>' + kindBadge("court") + '<a href="' + href(j.url) + '" rel="noopener">' +
        esc((j.cases || []).join(", ")) + "</a>: " + esc(j.parties || "parties not yet published") + " (" +
        esc(j.court + (j.formation ? ", " + j.formation : "")) + ")" + (j.language === "en" ? "" : " [" + esc(j.language || "?") + "]") +
        mark + '</span><span class="badge">' + esc(j.date) + "</span></div></div>";
    }
    document.getElementById("cjeu-judgments").innerHTML = cj.length ? '<div data-tic-fold="' + cjShown + '" data-tic-fold-find>' + cj.map(cjRow).join("") + "</div>" +
      '<p class="small muted">' + esc(cj.length + " judgments since " + (cr.since || "") + ", " + (cr.selected || 0) + " in the feed's selection, " +
        cj.filter(function (j) { return j.restrictive_measures; }).length + " on restrictive measures" +
        (cr.not_in_english ? ", " + cr.not_in_english + " not yet in English" : "") + ".") + "</p>"
      : '<p class="small muted">No judgment read yet.</p>';

    var tr = s.mineral_trade || {};
    function usd(v) { return v === null || v === undefined ? "" : "$" + (v >= 1e9 ? (v / 1e9).toFixed(2) + " bn" : v >= 1e6 ? (v / 1e6).toFixed(1) + " m" : Math.round(v).toLocaleString()); }
    if ((tr.codes || []).length) {
      document.getElementById("trade-note").textContent = "General imports, customs value, for HS codes that stand for minerals on the 2025 List of Critical Minerals; the last 12 months to " +
        (tr.newest_month || "") + " against the 12 before. An HS heading can hold more than one mineral, and ores, metals and compounds are separate codes, so a row is not a mineral's whole trade. " + (tr.notice || "");
      table("trade-table", ["HS code", "For", "Last 12 months", "Against the 12 before", "China's share (before)", "Leading sources"], tr.codes.filter(function (c) { return c.newest_month; }).map(function (c) {
        return [esc(c.hs + " " + (c.description || "")), esc((c.minerals || []).join(", ")), esc(usd(c.imports_12m_usd)), esc(c.change_pct !== null && c.change_pct !== undefined ? pct(c.change_pct) : c.imports_prior_12m_usd === 0 ? "none the year before" : "no earlier year"),
          esc(c.china_share_pct === null ? "" : c.china_share_pct + "%" + (c.china_share_prior_pct === null || c.china_share_prior_pct === undefined ? "" : " (" + c.china_share_prior_pct + "%)")),
          esc((c.sources || []).map(function (x) { return country(x.country) + " " + x.share_pct + "%"; }).join(", "))];
      }));
    }
    var sl = s.screening_lists || [];
    function day(iso) {
      if (!iso) { return ""; }
      try { return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }); } catch (e) { return iso; }
    }
    document.getElementById("screening-deltas").innerHTML = (s.screening || []).map(function (d) {
      var lines = [];
      if (d.added) { lines.push("Added by address country: " + counts(d.added_by_country) + "."); }
      if (d.removed) { lines.push("Removed by address country: " + counts(d.removed_by_country) + "."); }
      edited(lines, d);
      if (d.rekeyed) { lines.push(d.rekeyed + " came back under a new id with the same name and type, counted as the same entry."); }
      batchLine(lines, d);
      return '<div class="row"><div class="row-title"><span>' + kindBadge("list") + esc(d.list_name + ": " + d.added + " added, " + d.removed + " removed" + (d.changed ? ", " + d.changed + " changed" : "") + (d.rekeyed ? ", " + d.rekeyed + " under a new id" : "")) + flag(d.anomaly) + '</span><span class="badge">seen ' + esc(when(d.detected_at)) + '</span></div><div class="small muted">' + esc(d.publisher + ". " + lines.join(" ")) + "</div>" + named(d) + "</div>";
    }).join("") || (sl.length ? '<p class="small muted">No change seen in the last 30 days of readings. Compared since ' + esc(when(sl[0].baseline_set_at)) + ".</p>" : "");
    table("screening-table", ["List", "Publisher", "Entries", "Publisher's last update"], sl.map(function (l) {
      return ['<a href="' + href(l.url) + '" rel="noopener">' + esc(l.name) + "</a>", esc(l.publisher), esc(Number(l.total).toLocaleString() + (l.ended ? " (" + Number(l.ended).toLocaleString() + " past their end date)" : "")), esc(day(l.source_last_updated))];
    }));

    var mn = s.minerals || {};
    if ((mn.import_sources || []).length) {
      document.getElementById("minerals-note").innerHTML = esc("Net import reliance in " + mn.reliance_year + " is imports less exports, adjusted for stock changes, as a share of US consumption. Import shares are for " + mn.sources_period + ". Annual figures, copied as published in the ") +
        '<a href="' + href(mn.url) + '" rel="noopener">' + esc("USGS Mineral Commodity Summaries " + String(mn.edition || "").replace("MCS", "") + " data release") + "</a>" + esc(mn.published ? " of " + day(mn.published + "T12:00:00Z") + "." : ".") +
        esc(" The table lists the " + mn.import_sources.length + " commodities in the Summaries' import-sources figure; the ") + '<a href="data/minerals.json">data file</a>' + esc(" also has net import reliance for " + (mn.reliance || []).length + " commodities." +
          (mn.read_from && mn.read_from.copy === "stored" ? " ScienceBase did not answer the last reading, so these figures come from Headwind's stored copy of the same release, which matches the checksums USGS lists." : ""));
      table("minerals-table", ["Commodity", "Net import reliance", "Import sources and their share"], mn.import_sources.map(function (m) {
        return [esc(m.commodity), esc(m.reliance_text ? m.reliance_text + "%" : "not given"),
          esc((m.shares || []).map(function (x) { return x.source + " " + x.pct + "%"; }).join(", ") || "not given")];
      }));
      var cl = mn.critical_list;
      if (cl) {
        var listed = mn.import_sources.filter(function (m) { return (m.critical || []).length; }).length;
        var relRows = (mn.reliance || []).filter(function (r) { return (r.critical || []).length; }).length;
        document.getElementById("minerals-list").innerHTML = esc((listed === mn.import_sources.length ? "Every commodity in this table is" : listed + " of these " + mn.import_sources.length + " commodities are") + " on the ") +
          '<a href="' + href(cl.url) + '" rel="noopener">' + esc(cl.title) + "</a>" +
          esc(" (" + cl.count + " minerals, " + cl.citation + ", published " + day(cl.published + "T12:00:00Z") + "). USGS reports fourteen of them together as rare earths." +
            (cl.not_in_import_sources.length ? " Not in this table: " + cl.not_in_import_sources.join(", ") + "." : "") +
            " In the net import reliance table, " + relRows + " of " + (mn.reliance || []).length + " rows are list minerals; that table has no row for " + cl.not_in_reliance_table.join(", ") + ".");
      }
      var firsts = (mn.by_source || []).filter(function (b) { return b.named_first > 1; }).slice(0, 8).map(function (b) { return b.source + " " + b.named_first; });
      document.getElementById("minerals-first").textContent = firsts.length ? "Named first among major import sources, out of the " + mn.with_sources + " commodities with sources given: " + firsts.join(", ") + "." : "";
      var wd = mn.world || {}, eu = mn.eu_list;
      var euNote = eu ? " EU marks the commodity's entry in the " + eu.title + " (" + eu.citation + "): strategic (" + eu.strategic_count + " materials) or critical (" + eu.critical_count + ")." : "";
      if (wd.status === "ok" && (wd.series || []).length) {
        var prod = wd.series.filter(function (x) { return x.kind === "production"; });
        document.getElementById("world-note").innerHTML = esc("World production by country, latest year USGS gives, from the ") +
          '<a href="' + href(wd.item_url) + '" rel="noopener">' + esc(wd.title || "Mineral Commodity Summaries") + "</a>" +
          esc(" (" + wd.file + ", CC0). " + wd.note + euNote + (wd.read_from && wd.read_from.copy === "stored" ? " ScienceBase did not answer the last reading, so this table comes from Headwind's stored copy of the same file, which matches the checksum USGS lists." : "") + " Reserves are in the ") + '<a href="data/minerals.json">data file</a>' + esc(".");
        table("world-table", ["Commodity", "Statistic", "Year", "Largest producer", "Top 3", "China", "HHI", "EU"], prod.map(function (x) {
          return [esc(x.commodity), esc(x.statistic + (x.unit ? ", " + x.unit : "")), esc(x.year),
            esc(x.top.country + " " + Math.round(x.top.share * 100) + "%"), esc(Math.round(x.top3_share * 100) + "%"),
            esc(x.china_share === null || x.china_share === undefined ? "not named" : Math.round(x.china_share * 100) + "%"),
            esc(Number(x.hhi).toLocaleString()), esc(x.eu ? x.eu.list : "")];
        }));
      } else {
        document.getElementById("world-note").textContent = wd.status === "failed" ? "The world production table was not read on the last run" + (wd.error ? ": " + plainError(wd.error) : "") + "." : "Not read yet.";
        table("world-table", [], []);
      }
    } else {
      table("minerals-table", [], []);
    }

    // A notice on public inspection carries its coming Federal Register date; until that date arrives it is "to be published".
    var todayUtc = String(s.generated_at || new Date().toISOString()).slice(0, 10);
    var ruleRows = (s.controls || []).map(function (r) {
      var bits = [String(r.action || "").replace(/[.;\s]+$/, "")];
      if (r.effective_on) { bits.push("effective " + r.effective_on); }
      if ((r.named_dates || []).length) { bits.push("later dates named: " + r.named_dates.join(", ")); }
      return '<div class="row"><div class="row-title"><span>' + kindBadge(String(r.published_date) > todayUtc ? "filed" : "record") + '<a href="' + href(r.url) + '" rel="noopener">' + esc(r.agency + ": " + r.title) + '</a></span><span class="badge">' + esc(String(r.published_date) > todayUtc ? "to be published " + r.published_date : r.published_date) + '</span></div><div class="small muted">' + esc(bits.filter(Boolean).join("; ")) + "</div></div>";
    });
    // #rules-list carries data-tic-fold="6": the newest six, then "Show all N" (tic-fold.js).
    document.getElementById("rules-list").innerHTML = ruleRows.length ? ruleRows.join("")
      : '<p class="small muted">No rules collected.</p>';

    function paceLine(p, noun) {
      if (!p || p.count === undefined || p.count === null) { return ""; }
      var z = p.z === null || p.z === undefined ? "no baseline yet" : "z " + (p.z >= 0 ? "+" : "") + p.z.toFixed(1);
      return '<div class="row"><div class="row-title"><span>' + kindBadge("measured") + esc(p.count + " " + noun + " from " + p.from + " to " + p.to) + "</span>" +
        (p.anomaly ? '<span class="badge badge-warn">unusual</span>' : "") + '</div><div class="small muted">' +
        esc("Median of the " + p.baseline_windows + " windows before: " + p.median + "; " + z + (p.flag_rate !== null && p.flag_rate !== undefined ? "; flag rate " + p.flag_rate : "")) + "</div></div>";
    }
    var hts = s.hts_releases || {};
    var revs = (hts.revisions || []).slice(0, 4).map(function (r) {
      return r.title + " (posted " + r.posted + (r.in_effect_from ? ", in effect from " + r.in_effect_from : "") + ")";
    });
    var years = Object.keys(hts.by_year || {}).slice(-4).map(function (y) { return y + " " + hts.by_year[y]; });
    var pending = (s.signed_actions || []).filter(function (a) { return !a.fr_document; }).map(function (a) {
      return '<div class="row"><div class="row-title"><span>' + kindBadge("signed") + '<a href="' + href(a.url) + '" rel="noopener">' + esc("The White House: " + a.title) + '</a></span><span class="badge">' + esc(a.date) + '</span></div><div class="small muted">Signed; not yet in the Federal Register.</div></div>';
    });
    document.getElementById("tariffs-list").innerHTML =
      paceLine(s.tariff_pace, "presidential tariff actions published") +
      paceLine(s.hts_pace, "tariff schedule revisions posted") +
      (revs.length ? '<p class="small muted">' + esc("Newest revisions: " + revs.join("; ") + ". Revisions a year: " + years.join(", ") + ".") + "</p>" : "") +
      (pending.length ? "<div data-tic-fold>" + pending.join("") + "</div>" : "") +
      (s.signed_error ? '<p class="small muted">The White House feed could not be read this run.</p>' : "");

    var counted = {};
    (s.inspection || []).forEach(function (r) { if (r.counted_only) { counted[r.agency] = (counted[r.agency] || 0) + 1; } });
    // HW-IND-2: a filing that comes within 14 days before a date already set (index.html, Rules).
    var stateWord = { present: "Just before a set date (HW-IND-2)", absent: "Not just before a set date (HW-IND-2)", no_data: "Date check not run (HW-IND-2)" };
    var piRows = (s.inspection || []).filter(function (r) { return !r.counted_only; }).map(function (r) {
      var t = r.text || {}, bits = [];
      bits.push("filed " + (r.filed_at_utc ? when(r.filed_at_utc) : "in the issue of " + r.issue) + (r.publication_date ? ", to be published " + r.publication_date : ""));
      if (t.action && t.action.toLowerCase() !== "notice") { bits.push(t.action); }
      (r.matches || []).slice(0, 3).forEach(function (m) {
        bits.push("scheduled date " + m.date + " (" + (m.days === 0 ? "the day it was filed" : m.days + " days after the filing") + "; " +
          (m.sentence ? "the filing says it was scheduled" : m.basis + ", document " + m.doc) + ")");
      });
      if (r.withdrawn) { bits.push("withdrawn after it was filed"); }
      if (r.text_error) { bits.push("its text could not be read"); }
      var badge = r.indicator_state ? '<span class="badge' + (r.indicator_state === "present" ? " badge-warn" : "") + '">' + esc(stateWord[r.indicator_state]) + "</span>" : "";
      return '<div class="row"><div class="row-title"><span>' + (r.withdrawn ? "" : kindBadge(r.publication_date && r.publication_date <= todayUtc ? "record" : "filed")) + '<a href="' + href(r.url) + '" rel="noopener">' + esc(r.agency + ": " + r.title) + "</a></span>" + badge + '</div><div class="small muted">' + esc(bits.join("; ")) + "</div></div>";
    });
    var piLane = (s.lanes || {}).inspection || {};
    var countedText = Object.keys(counted).map(function (k) { return k + " " + counted[k]; }).join(", ");
    document.getElementById("inspection-list").innerHTML = (piRows.length ? "<div data-tic-fold>" + piRows.join("") + "</div>"
      : '<p class="small muted">' + (piLane.status === "ok" ? "No BIS, OFAC or USTR rule, and no USTR notice, on public inspection in the last 30 days."
        : "Public inspection could not be read this run; see Sources and their state.") + "</p>")
      + (countedText ? '<p class="small muted">Also on public inspection in the last 30 days, kept from before titles were published (counted only until they age out): notices, ' + esc(countedText) + ".</p>" : "");

    var labels = { sanctions: "Sanctions lists (OFAC, UN Security Council, EU, UK, France, Canada, Australia, Japan)", unpress: "UN sanctions committee press releases", scotus: "US Supreme Court opinions and dockets", uksc: "UK Supreme Court judgments", cjeu: "EU court judgments (Court of Justice and General Court, EUR-Lex)", inspection: "Public inspection (Office of the Federal Register)", screening: "US screening lists (trade.gov)", minerals: "Mineral import reliance (USGS)", trade: "Mineral imports by country (US Census Bureau)", tariffs: "Tariff schedule revisions (USITC) and signed actions (White House)", controls: "Rules and USTR notices (US Federal Register)", fx: "Exchange rates (ECB)", gem: "Official monthly exchange rates (World Bank)", energy: "Energy prices (EIA)", fao: "Food indices (FAO)", pinksheet: "Fertilizer and metal prices (World Bank Pink Sheet)", wfp: "Local food prices (WFP via HDX)", baseline: "Country baselines (World Bank)", calendar: "Calendars (Federal Reserve, ECB)" };
    var health = s.health || {};
    var stateText = { fresh: "fresh", late: "late", stale: "stale", failing: "not read", up: "read", never: "never read" };
    document.getElementById("lanes").innerHTML = Object.keys(s.lanes || {}).map(function (k) {
      var l = s.lanes[k], ok = l.status === "ok";
      var note = ok ? "collected " + when(l.fetched_at) : (l.from_previous && l.fetched_at ? "failed; showing the copy from " + when(l.fetched_at) : "failed; no data");
      var subs = Object.keys(health).filter(function (h) { return health[h].lane === k; }).map(function (h) {
        var e = health[h], good = e.state === "fresh" || e.state === "up";
        var bits = [e.detail];
        if (e.data_as_of) { bits.push("newest data " + e.data_as_of); }
        if (e.state === "failing") { bits.push("not read since " + (e.last_ok ? when(e.last_ok) : "it began") + (e.failures > 1 ? " (" + e.failures + " runs)" : "") + (e.error ? ", because " + plainError(e.error) : "")); }
        (e.warnings || []).forEach(function (w) { bits.push("note: " + plainError(w)); });
        return '<div class="small"><span class="badge ' + (good ? "" : "badge-warn") + '">' + esc(stateText[e.state] || e.state) + "</span> " + esc(h) + ": " + esc(bits.filter(Boolean).join("; ")) + "</div>";
      }).join("");
      return '<div class="row"><div class="row-title"><span>' + esc(labels[k] || k) + '</span><span class="badge ' + (ok ? "" : "badge-warn") + '">' + esc(ok ? "current" : "not current") + '</span></div><div class="small muted">' + esc(note) + "</div>" + subs + "</div>";
    }).join("");
    regions();
  }
  // Long tables and lists fold with the hub's tic-fold.js: each element carries data-tic-fold in index.html (or in
  // the markup drawn above), and the fold re-applies after every redraw. Each list keeps its own order, strongest
  // or newest first. A printout shows every name too.
  window.addEventListener("beforeprint", function () {
    Array.prototype.forEach.call(document.querySelectorAll("details.names"), function (d) { d.open = true; });
  });

  // A link to a section (#local-food, from COP) lands before the tables above it fill in, fold, and "Elsewhere
  // today" arrives (19 Nov 2026: it stopped 1,500 px short). Keep the section in view while the page settles, for
  // up to four seconds, and stop as soon as the reader scrolls, presses a key or touches the page.
  function land() {
    var id = location.hash.length > 1 ? decodeURIComponent(location.hash.slice(1)) : "";
    var target = id ? document.getElementById(id) : null;
    var main = document.querySelector("main");
    if (!target || !main) { return; }
    target.scrollIntoView();
    if (!window.ResizeObserver) { return; }
    var until = Date.now() + 4000, ro;
    function stop() { if (ro) { ro.disconnect(); ro = null; } }
    ["wheel", "touchstart", "keydown", "mousedown"].forEach(function (ev) { window.addEventListener(ev, stop, { once: true, passive: true }); });
    ro = new ResizeObserver(function () { if (Date.now() > until) { stop(); return; } target.scrollIntoView(); });
    ro.observe(main);
    setTimeout(stop, 4000);
  }

  var gotKit = import("./tic-doctrine.js").then(function (m) { kit = m; }).catch(function () { kit = null; });
  fetch("data/snapshot.json")
    .then(function (r) { return r.json(); })
    .then(function (s) { return gotKit.then(function () { return s; }); })
    .then(function (s) {
      render(s);
      if (T && T.renderAll) { T.renderAll(document.querySelector("main")); }
      land();
      if (T) {
        var slot = document.getElementById("time-settings");
        if (slot) { T.mountSettings(slot); }
        T.onChange(function () { render(s); });
      }
    })
    .catch(function () { document.getElementById("asof").textContent = "The data could not be loaded."; });
})();
