/* AI Trends Daily — Lean Interactive Broadsheet, Date Jumper, Instant Search & 2D Ontology Explorer
 * Zero external dependencies. Zero root-relative URLs. Pure safe DOM APIs only.
 */
(function () {
  "use strict";

  var ROOT = (document.documentElement.getAttribute("data-root") || ".").replace(/\/+$/, "");

  function resolveRoot(relPath) {
    var clean = String(relPath || "").replace(/^\/+/, "");
    if (!clean) return ROOT === "." ? "./" : ROOT + "/";
    return (ROOT === "." ? "" : ROOT + "/") + clean;
  }

  function editionUrl(dateStr, queryStr) {
    var parts = String(dateStr || "").split("-");
    if (parts.length !== 3) return resolveRoot("index.html");
    var base = resolveRoot("editions/" + parts[0] + "/" + parts[1] + "/" + parts[2] + "/index.html");
    return queryStr ? base + "?" + queryStr : base;
  }

  function itemParamOf(it) {
    if (it.ip) return it.ip;
    var pref = it.k === "t" ? "trend" : (it.k === "r" ? "radar" : "ambient");
    return pref + ":" + it.id;
  }

  function isSafeHttps(url) {
    if (typeof url !== "string" || url.indexOf("https://") !== 0) return false;
    try {
      var u = new URL(url);
      return u.protocol === "https:" && Boolean(u.hostname);
    } catch (_e) {
      return false;
    }
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function announce(msg) {
    var live = document.getElementById("live-announcer");
    if (live) live.textContent = String(msg || "");
  }

  function pulseColor(band) {
    if (band === "SEISMIC") return "#B8292F";
    if (band === "HEATED") return "#A35A0D";
    if (band === "ACTIVE") return "#237356";
    return "#526070";
  }

  var MONTH_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  function fmtShortDate(iso) {
    var parts = String(iso || "").split("-");
    if (parts.length !== 3) return iso || "";
    var m = parseInt(parts[1], 10) - 1;
    var d = parseInt(parts[2], 10);
    return (MONTH_SHORT[m] || parts[1]) + " " + d;
  }

  function fmtDateSpan(firstIso, lastIso) {
    if (!firstIso) return "";
    if (!lastIso || firstIso === lastIso) return fmtShortDate(firstIso);
    var p1 = firstIso.split("-");
    var p2 = lastIso.split("-");
    if (p1[0] === p2[0] && p1[1] === p2[1]) {
      return fmtShortDate(firstIso) + "\u2013" + parseInt(p2[2], 10);
    }
    return fmtShortDate(firstIso) + "\u2013" + fmtShortDate(lastIso);
  }

  function isoWeekOf(isoDate) {
    var pts = String(isoDate || "").split("-");
    if (pts.length !== 3) return "";
    var d = new Date(Date.UTC(parseInt(pts[0], 10), parseInt(pts[1], 10) - 1, parseInt(pts[2], 10)));
    var dayNum = d.getUTCDay() || 7;
    d.setUTCDate(d.getUTCDate() + 4 - dayNum);
    var yearStart = new Date(Date.UTC(d.getUTCFullYear(), 0, 1));
    var wk = Math.ceil((((d - yearStart) / 86400000) + 1) / 7);
    return d.getUTCFullYear() + "-W" + String(wk).padStart(2, "0");
  }

  function matchesBucket(isoDate, bucketLbl, bucketMode) {
    if (!bucketLbl) return true;
    if (bucketMode === "week") return isoWeekOf(isoDate) === bucketLbl;
    return isoDate === bucketLbl;
  }

  function fmtPillarLabel(cat) {
    var map = {
      models: "FRONTIER MODELS",
      agents: "AGENTS & DEV",
      opensource: "OPEN-SOURCE",
      research: "RESEARCH",
      industry: "INDUSTRY",
      security: "SECURITY"
    };
    return map[cat] || String(cat || "").toUpperCase();
  }

  function cleanSnippet(text, fallback) {
    var s = String(text || "").trim();
    if (!s) return String(fallback || "").trim();
    if (!/(?:\u2026|\.\.\.)$/.test(s)) return s;
    var body = s.replace(/(?:\u2026|\.)+$/, "").trim();
    var p = Math.max(body.lastIndexOf(". "), body.lastIndexOf("! "), body.lastIndexOf("? "));
    if (p >= 55) return body.slice(0, p + 1).trim();
    return s;
  }

  function isEditableTarget(target) {
    if (!target) return false;
    var tag = target.tagName;
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
  }

  function trapFocus(container, ev) {
    if (ev.key !== "Tab" || !container) return;
    var focusable = Array.prototype.slice.call(
      container.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])')
    ).filter(function (node) {
      return !node.hidden && node.offsetParent !== null;
    });
    if (!focusable.length) return;
    var first = focusable[0];
    var last = focusable[focusable.length - 1];
    if (ev.shiftKey && document.activeElement === first) {
      ev.preventDefault();
      last.focus();
    } else if (!ev.shiftKey && document.activeElement === last) {
      ev.preventDefault();
      first.focus();
    }
  }

  function fold(s) {
    return String(s || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
  }

  function tokenizeQuery(q) {
    return fold(q)
      .replace(/[_\-.\/]+/g, " ")
      .split(/\s+/)
      .filter(function (t) { return t.length > 0; });
  }

  function editDistanceMax2(a, b) {
    var la = a.length;
    var lb = b.length;
    if (Math.abs(la - lb) > 2) return 3;
    var prev = [];
    var curr = [];
    for (var j = 0; j <= lb; j++) prev[j] = j;
    for (var i = 1; i <= la; i++) {
      curr[0] = i;
      var rowMin = i;
      for (var k = 1; k <= lb; k++) {
        var cost = a[i - 1] === b[k - 1] ? 0 : 1;
        var v = Math.min(prev[k] + 1, curr[k - 1] + 1, prev[k - 1] + cost);
        curr[k] = v;
        if (v < rowMin) rowMin = v;
      }
      if (rowMin > 2) return 3;
      var tmp = prev;
      prev = curr;
      curr = tmp;
    }
    return prev[lb];
  }

  function matchToken(tok, words) {
    var best = 0;
    for (var i = 0; i < words.length; i++) {
      var w = words[i];
      if (w === tok) return 1.0;
      if (w.indexOf(tok) === 0) {
        if (0.82 > best) best = 0.82;
      } else if (tok.length >= 3 && w.indexOf(tok) !== -1) {
        if (0.62 > best) best = 0.62;
      } else if (tok.length >= 4 && best < 0.45 && Math.abs(w.length - tok.length) <= 2) {
        var lim = tok.length >= 7 ? 2 : 1;
        if (editDistanceMax2(tok, w) <= lim) best = 0.45;
      }
    }
    return best;
  }

  function appendHighlighted(container, text, tokens) {
    var str = String(text || "");
    if (!tokens || !tokens.length) {
      container.textContent = str;
      return;
    }
    var low = fold(str);
    var ranges = [];
    tokens.forEach(function (t) {
      if (t.length < 2) return;
      var idx = 0;
      while (idx < low.length) {
        var pos = low.indexOf(t, idx);
        if (pos === -1) break;
        ranges.push([pos, pos + t.length]);
        idx = pos + t.length;
      }
    });
    if (!ranges.length) {
      container.textContent = str;
      return;
    }
    ranges.sort(function (a, b) { return a[0] - b[0]; });
    var merged = [ranges[0]];
    for (var i = 1; i < ranges.length; i++) {
      var last = merged[merged.length - 1];
      if (ranges[i][0] <= last[1]) {
        if (ranges[i][1] > last[1]) last[1] = ranges[i][1];
      } else {
        merged.push(ranges[i]);
      }
    }
    var cur = 0;
    merged.forEach(function (r) {
      if (r[0] > cur) container.appendChild(document.createTextNode(str.slice(cur, r[0])));
      var m = document.createElement("mark");
      m.textContent = str.slice(r[0], r[1]);
      container.appendChild(m);
      cur = r[1];
    });
    if (cur < str.length) container.appendChild(document.createTextNode(str.slice(cur)));
  }

  /* -------------------------------------------------------------------------
   * Shared Lazy Data Store (ontology.json + item shards)
   * ------------------------------------------------------------------------- */

  var dataCache = {
    ontology: null,
    ontologyPromise: null,
    items: null,
    itemsPromise: null,
    domainMap: {},
    conceptMap: {},
    clusterMap: {},
    entityMap: {},
    editionMap: {},
    searchPrepared: false
  };

  function loadOntology() {
    if (dataCache.ontology) return Promise.resolve(dataCache.ontology);
    if (dataCache.ontologyPromise) return dataCache.ontologyPromise;
    dataCache.ontologyPromise = fetch(resolveRoot("assets/ontology.json"))
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .then(function (doc) {
        dataCache.ontology = doc;
        (doc.domains || []).forEach(function (d) { dataCache.domainMap[d.id] = d; });
        (doc.concepts || []).forEach(function (c) { dataCache.conceptMap[c.id] = c; });
        (doc.clusters || []).forEach(function (cl) { dataCache.clusterMap[cl.id] = cl; });
        (doc.entities || []).forEach(function (e) { dataCache.entityMap[e.id] = e; });
        (doc.editions || []).forEach(function (ed) { dataCache.editionMap[ed.d] = ed; });
        return doc;
      })
      .catch(function (err) {
        dataCache.ontologyPromise = null;
        throw err;
      });
    return dataCache.ontologyPromise;
  }

  function loadItemsIndex(shards) {
    if (dataCache.items) return Promise.resolve(dataCache.items);
    if (dataCache.itemsPromise) return dataCache.itemsPromise;
    var shardList = (shards && shards.length) ? shards : ["assets/items-index.json"];
    dataCache.itemsPromise = Promise.all(
      shardList.map(function (sh) {
        return fetch(resolveRoot(sh)).then(function (r) {
          if (!r.ok) throw new Error("HTTP " + r.status);
          return r.json();
        });
      })
    )
      .then(function (docs) {
        var primary = docs[0] || { concept_keys: [], entity_keys: [], cluster_keys: [], items: [] };
        if (docs.length > 1) {
          var combined = (primary.items || []).slice();
          for (var i = 1; i < docs.length; i++) {
            combined = combined.concat(docs[i].items || []);
          }
          primary = {
            schema_version: primary.schema_version,
            generated_at: primary.generated_at,
            concept_keys: primary.concept_keys || [],
            entity_keys: primary.entity_keys || [],
            cluster_keys: primary.cluster_keys || [],
            items: combined
          };
        }
        dataCache.items = primary;
        return primary;
      })
      .catch(function (err) {
        dataCache.itemsPromise = null;
        throw err;
      });
    return dataCache.itemsPromise;
  }

  function loadAllData() {
    return loadOntology().then(function (ont) {
      return loadItemsIndex(ont.item_shards).then(function (itemsDoc) {
        prepareSearchFields(ont, itemsDoc);
        return { ontology: ont, itemsDoc: itemsDoc };
      });
    });
  }

  function prepareSearchFields(ont, itemsDoc) {
    if (dataCache.searchPrepared) return;
    dataCache.searchPrepared = true;

    (ont.concepts || []).forEach(function (c) {
      c._wLbl = tokenizeQuery(c.label);
      c._wKw = tokenizeQuery((c.keywords || []).join(" ") + " " + c.domain + " " + c.status);
    });
    (ont.entities || []).forEach(function (e) {
      e._wName = tokenizeQuery(e.name);
      e._wAlias = tokenizeQuery((e.aliases || []).join(" ") + " " + e.type);
    });
    (ont.clusters || []).forEach(function (cl) {
      var entStr = (cl.entities || []).map(function (id) { return (dataCache.entityMap[id] || {}).name || id; }).join(" ");
      var concStr = (cl.concepts || []).map(function (id) { return (dataCache.conceptMap[id] || {}).label || id; }).join(" ");
      var tlStr = (cl.timeline || []).map(function (x) { return x.hl; }).join(" ");
      cl._wTitle = tokenizeQuery(cl.title);
      cl._wMeta = tokenizeQuery(entStr + " " + concStr + " " + cl.summary);
      cl._wTl = tokenizeQuery(tlStr);
    });
    (ont.editions || []).forEach(function (ed) {
      ed._wDate = tokenizeQuery(ed.d + " ed " + ed.n + " #" + String(ed.n).padStart(3, "0"));
      ed._wText = tokenizeQuery(ed.hl + " " + ed.tg + " " + ed.m + " " + ed.b);
    });

    var cKeys = itemsDoc.concept_keys || [];
    var eKeys = itemsDoc.entity_keys || [];
    var clKeys = itemsDoc.cluster_keys || [];
    (itemsDoc.items || []).forEach(function (it) {
      it.ip = itemParamOf(it);
      var cLabels = (it.c || []).map(function (i) {
        var cid = cKeys[i];
        return (dataCache.conceptMap[cid] || {}).label || cid || "";
      }).join(" ");
      var eNames = (it.e || []).map(function (i) {
        var eid = eKeys[i];
        return (dataCache.entityMap[eid] || {}).name || eid || "";
      }).join(" ");
      it._wHl = tokenizeQuery(it.hl);
      it._wEnt = tokenizeQuery(eNames + " " + cLabels);
      it._wSub = tokenizeQuery((it.w || "") + " " + (it.m || "") + " " + it.d);
      it._cIds = (it.c || []).map(function (i) { return cKeys[i]; }).filter(Boolean);
      it._eIds = (it.e || []).map(function (i) { return eKeys[i]; }).filter(Boolean);
      it._clId = it.cl !== null && it.cl !== undefined ? clKeys[it.cl] || null : null;
    });
  }

  function domainColors(domId) {
    var d = dataCache.domainMap[domId];
    if (d && d.colors) return d.colors;
    var fallback = {
      models: { ink: "#143F66", bar: "#226296", wash: "#CFE1F0" },
      opensource: { ink: "#144B37", bar: "#237356", wash: "#CBE4D9" },
      agents: { ink: "#733D05", bar: "#A35A0D", wash: "#F0DEC4" },
      security: { ink: "#9E1F28", bar: "#B8292F", wash: "#F5E2E4" },
      research: { ink: "#4C2766", bar: "#6F4091", wash: "#E0D3EB" },
      industry: { ink: "#313B46", bar: "#526070", wash: "#D5DCE3" }
    };
    return fallback[domId] || fallback.industry;
  }

  function makeSparkBars(series, barColor) {
    var wrap = el("span", "spark-bars");
    wrap.setAttribute("aria-hidden", "true");
    if (!series || !series.length) return wrap;
    var maxBars = 14;
    var vals = series;
    if (series.length > maxBars) {
      vals = [];
      var step = series.length / maxBars;
      for (var i = 0; i < maxBars; i++) {
        var s = Math.floor(i * step);
        var e = Math.max(s + 1, Math.floor((i + 1) * step));
        var sum = 0;
        for (var j = s; j < e && j < series.length; j++) sum += series[j];
        vals.push(sum);
      }
    }
    var mx = 1;
    vals.forEach(function (v) { if (v > mx) mx = v; });
    vals.forEach(function (v) {
      var b = el("span", "spark-bar" + (v === 0 ? " is-zero" : ""));
      if (v > 0) {
        b.style.height = Math.max(20, Math.round((v / mx) * 100)) + "%";
        if (barColor) b.style.background = barColor;
      }
      wrap.appendChild(b);
    });
    return wrap;
  }

  function makeStatusPill(status, labelOverride) {
    var st = String(status || "active").toLowerCase();
    var txt = labelOverride || st;
    if (st === "surging") txt = "\u25b2 " + txt;
    else if (st === "emerging") txt = "\u25cf " + txt;
    else if (st === "breaking") txt = "\u25cf " + txt;
    else if (st === "cooling") txt = "\u25bd " + txt;
    return el("span", "st-pill st-" + st, txt);
  }

  /* -------------------------------------------------------------------------
   * Copy Buttons & Lightbox
   * ------------------------------------------------------------------------- */

  function copyText(text, btn, doneLabel) {
    if (!text) return;
    var labelNode = (btn && btn.querySelector && btn.querySelector("span:first-child")) || btn;
    var orig = labelNode ? labelNode.textContent : "";
    function markDone() {
      if (labelNode) {
        labelNode.textContent = doneLabel || "Copied!";
        setTimeout(function () { labelNode.textContent = orig; }, 1600);
      }
      announce("Copied to clipboard.");
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(markDone).catch(function () { fallbackCopy(text, markDone); });
    } else {
      fallbackCopy(text, markDone);
    }
  }

  function fallbackCopy(text, cb) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); } catch (_e) { /* ignore */ }
    document.body.removeChild(ta);
    if (cb) cb();
  }

  /* -------------------------------------------------------------------------
   * Overlay Coordinator (strict single-layer modal discipline)
   * ------------------------------------------------------------------------- */

  var overlayApi = {
    openSearch: function () {},
    closeSearch: function () {},
    openOntology: function () {},
    closeOntology: function () {},
    openDateJump: function () {},
    closeAllPopovers: function () {},
    openItemDrawer: function () { return false; },
    closeDrawer: function () {},
    exitZoomMode: function () {}
  };

  function initCopyAndLightbox() {
    document.addEventListener("click", function (ev) {
      var copyUrlBtn = ev.target && ev.target.closest ? ev.target.closest("[data-copy-url]") : null;
      if (copyUrlBtn) {
        copyText(copyUrlBtn.getAttribute("data-copy-url"), copyUrlBtn, "Link Copied");
        return;
      }
      var copyTargetBtn = ev.target && ev.target.closest ? ev.target.closest("[data-copy-target]") : null;
      if (copyTargetBtn) {
        var sel = copyTargetBtn.getAttribute("data-copy-target");
        var src = sel ? document.querySelector(sel) : null;
        if (src) copyText(src.textContent || "", copyTargetBtn, "Copied");
      }
    });

    var dialog = document.getElementById("graphic-lightbox");
    if (!dialog) return;
    var lbImg = document.getElementById("lightbox-img");
    var lbMeta = document.getElementById("lightbox-meta");
    var lbTitle = document.getElementById("lightbox-title");
    var lbDl = document.getElementById("lightbox-download");
    var lbTabEd = document.getElementById("lightbox-tab-edition");
    var lbTabLi = document.getElementById("lightbox-tab-linkedin");
    var lbClose = document.getElementById("lightbox-close");
    var curState = null;

    function setVariant(v) {
      if (!curState) return;
      curState.variant = v;
      var src = v === "linkedin" ? curState.linkedin : curState.edition;
      if (lbImg) {
        lbImg.src = resolveRoot(src);
        lbImg.alt = (v === "linkedin" ? "4:5 LinkedIn poster" : "16:9 Broadsheet") + " for " + curState.date;
      }
      if (lbDl) {
        lbDl.href = resolveRoot(src);
        lbDl.setAttribute("download", "ai-trends-" + curState.date + "-" + v + ".png");
      }
      if (lbTabEd) lbTabEd.setAttribute("aria-pressed", v === "edition" ? "true" : "false");
      if (lbTabLi) lbTabLi.setAttribute("aria-pressed", v === "linkedin" ? "true" : "false");
    }

    document.addEventListener("click", function (ev) {
      var trig = ev.target && ev.target.closest ? ev.target.closest("[data-lightbox]") : null;
      if (!trig) return;
      ev.preventDefault();
      overlayApi.closeAllPopovers(false);
      curState = {
        date: trig.getAttribute("data-edition-date") || "",
        edNum: trig.getAttribute("data-ed-num") || "",
        headline: trig.getAttribute("data-headline") || "Edition Graphic",
        edition: trig.getAttribute("data-img-edition") || "",
        linkedin: trig.getAttribute("data-img-linkedin") || "",
        variant: trig.getAttribute("data-variant") || "edition"
      };
      if (lbMeta) lbMeta.textContent = curState.date + (curState.edNum ? " \u00b7 Ed. #" + curState.edNum : "");
      if (lbTitle) lbTitle.textContent = curState.headline;
      setVariant(curState.variant);
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
    });

    if (lbTabEd) lbTabEd.addEventListener("click", function () { setVariant("edition"); });
    if (lbTabLi) lbTabLi.addEventListener("click", function () { setVariant("linkedin"); });
    if (lbClose) lbClose.addEventListener("click", function () {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    });
    dialog.addEventListener("click", function (ev) {
      if (ev.target === dialog && typeof dialog.close === "function") dialog.close();
    });
  }

  /* -------------------------------------------------------------------------
   * 1. Interactive Broadsheet Viewer + Enriched Evidence Drawer + Mobile Zoom
   * ------------------------------------------------------------------------- */

  function initBroadsheetViewer() {
    var dataEl = document.getElementById("edition-data");
    if (!dataEl) return;

    var DATA = {};
    try { DATA = JSON.parse(dataEl.textContent || "{}"); } catch (_e) { return; }
    var ONT_SLICE = { items: {}, concepts: {}, entities: {}, clusters: {} };
    var ontEl = document.getElementById("edition-ontology");
    if (ontEl) {
      try { ONT_SLICE = JSON.parse(ontEl.textContent || "{}"); } catch (_e2) { /* ignore */ }
    }

    var currentDate = DATA.edition_date || "";
    var trendsById = {};
    var orderedKeys = [];
    (DATA.trends || []).forEach(function (t) {
      trendsById[t.id] = t;
      orderedKeys.push("trend:" + t.id);
    });
    var radarBySlot = {};
    (DATA.radar || []).forEach(function (r) {
      radarBySlot[r.slot] = r;
      orderedKeys.push("radar:" + r.slot);
    });
    var ambById = {};
    (DATA.ambient_signals || []).forEach(function (a) {
      ambById[a.id] = a;
      orderedKeys.push("ambient:" + a.id);
    });

    // Responsive 1920x1080 broadsheet scaling (rAF-throttled)
    var zoomScale = 0;
    var fitRaf = 0;
    function fitPoster() {
      fitRaf = 0;
      var frame = document.querySelector(".poster-fit-frame");
      var box = document.querySelector(".poster-scale-box");
      if (!frame || !box) return;
      var isZoom = document.body.classList.contains("poster-zoom-mode");
      var isMobile = window.innerWidth < 860;
      var s;
      if (isZoom && zoomScale > 0) {
        s = zoomScale;
      } else if (isMobile && !isZoom) {
        var availW = Math.max(280, window.innerWidth - 20);
        s = Math.min(1, availW / 1920);
      } else {
        var barH = isZoom ? 48 : ((document.querySelector(".vb-bar") || {}).offsetHeight || 50);
        var railH = isZoom ? 0 : ((document.querySelector(".vb-rail") || {}).offsetHeight || 26);
        var wAvail = Math.max(280, window.innerWidth - 28);
        var hAvail = Math.max(200, window.innerHeight - barH - railH - 16);
        s = Math.min(1, wAvail / 1920, hAvail / 1080);
      }
      var scaled = s < 1 ? Math.floor(s * 10000) / 10000 : 1;
      frame.style.width = Math.round(1920 * scaled) + "px";
      frame.style.height = Math.round(1080 * scaled) + "px";
      box.style.width = "1920px";
      box.style.height = "1080px";
      box.style.transform = scaled < 1 ? "scale(" + scaled.toFixed(4) + ")" : "none";
    }
    window.addEventListener("resize", function () {
      if (!fitRaf) fitRaf = window.requestAnimationFrame(fitPoster);
    });
    fitPoster();

    // Mobile full-screen pan/zoom toggle
    var zoomOpenBtn = document.getElementById("mb-zoom-open");
    var zoomCloseBtn = document.getElementById("zoom-close-btn");
    var zoomLevelBtns = Array.prototype.slice.call(document.querySelectorAll("[data-zoom-scale]"));

    function setZoomMode(active, scaleVal) {
      document.body.classList.toggle("poster-zoom-mode", !!active);
      zoomScale = active ? (scaleVal || 0.72) : 0;
      zoomLevelBtns.forEach(function (b) {
        var val = parseFloat(b.getAttribute("data-zoom-scale") || "0");
        b.setAttribute("aria-pressed", active && Math.abs(val - zoomScale) < 0.02 ? "true" : "false");
      });
      fitPoster();
    }

    overlayApi.exitZoomMode = function () {
      if (document.body.classList.contains("poster-zoom-mode")) setZoomMode(false, 0);
    };

    if (zoomOpenBtn) zoomOpenBtn.addEventListener("click", function () { setZoomMode(true, 0.72); });
    if (zoomCloseBtn) zoomCloseBtn.addEventListener("click", function () { setZoomMode(false, 0); });
    zoomLevelBtns.forEach(function (b) {
      b.addEventListener("click", function () {
        setZoomMode(true, parseFloat(b.getAttribute("data-zoom-scale") || "0"));
      });
    });

    // Cached poster story/radar/ambient nodes (zero selector interpolation)
    var storyNodes = Array.prototype.slice.call(document.querySelectorAll(".poster [data-story-id]"));
    var radarNodes = Array.prototype.slice.call(document.querySelectorAll(".poster [data-radar-slot]"));
    var ambientNodes = Array.prototype.slice.call(document.querySelectorAll(".poster .ambient-dot"));

    function highlightPosterTarget(itemKey) {
      storyNodes.forEach(function (n) { n.classList.remove("is-deep-target"); });
      radarNodes.forEach(function (n) { n.classList.remove("is-deep-target"); });
      ambientNodes.forEach(function (n) { n.classList.remove("is-deep-target"); });
      if (!itemKey) return;
      var sep = itemKey.indexOf(":");
      if (sep === -1) return;
      var k = itemKey.slice(0, sep);
      var id = itemKey.slice(sep + 1);
      if (k === "trend") {
        storyNodes.forEach(function (n) {
          if (n.getAttribute("data-story-id") === id) n.classList.add("is-deep-target");
        });
      } else if (k === "radar") {
        radarNodes.forEach(function (n) {
          if (n.getAttribute("data-radar-slot") === id) n.classList.add("is-deep-target");
        });
      } else if (k === "ambient") {
        ambientNodes.forEach(function (n) {
          if (n.getAttribute("data-amb-id") === id) n.classList.add("is-deep-target");
        });
      }
    }

    function setHover(id) {
      storyNodes.forEach(function (node) {
        node.classList.toggle("is-active", !!id && node.getAttribute("data-story-id") === id);
      });
    }

    storyNodes.forEach(function (node) {
      var id = node.getAttribute("data-story-id");
      node.addEventListener("mouseenter", function () { setHover(id); });
      node.addEventListener("mouseleave", function () { setHover(null); });
      node.addEventListener("click", function () { openDrawerByKey("trend:" + id, node); });
      node.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          openDrawerByKey("trend:" + id, node);
        }
      });
    });

    radarNodes.forEach(function (node) {
      var slot = node.getAttribute("data-radar-slot");
      node.addEventListener("click", function () { openDrawerByKey("radar:" + slot, node); });
      node.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          openDrawerByKey("radar:" + slot, node);
        }
      });
    });

    // Pillar chips filter on broadsheet
    var activeCat = null;
    function applyPillarFilter(cat) {
      activeCat = cat || null;
      document.querySelectorAll(".poster .pillar-chip").forEach(function (b) {
        var isOn = b.getAttribute("data-cat") === activeCat;
        b.classList.toggle("active-filter", isOn);
        b.setAttribute("aria-pressed", isOn ? "true" : "false");
      });
      document.querySelectorAll(".poster .bubble-node, .poster .matrix-row, .poster .hero-card, .poster .ambient-dot").forEach(function (node) {
        var ec = node.getAttribute("data-cat");
        node.classList.toggle("is-dim", !!activeCat && ec !== activeCat);
      });
    }

    document.querySelectorAll(".poster .pillar-chip").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var c = btn.getAttribute("data-cat");
        applyPillarFilter(activeCat === c ? null : c);
      });
      btn.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          var c = btn.getAttribute("data-cat");
          applyPillarFilter(activeCat === c ? null : c);
        }
      });
    });

    // Ambient dots: hover tooltip + click opens enriched drawer
    var tip = document.getElementById("amb-tooltip");
    ambientNodes.forEach(function (dot) {
      var aid = dot.getAttribute("data-amb-id");
      var item = ambById[aid];
      if (!item) return;
      dot.style.cursor = "pointer";
      dot.setAttribute("tabindex", "0");
      dot.setAttribute("role", "button");
      dot.setAttribute("aria-label", "Inspect ambient signal: " + (item.headline || aid));
      if (tip) {
        dot.addEventListener("mouseenter", function (ev) {
          tip.replaceChildren(
            el("div", "", item.headline || ""),
            el("div", "at-meta", "Heat " + item.heat + " \u00b7 " + (item.metric_label || "Click to inspect"))
          );
          tip.style.display = "block";
          tip.style.left = Math.max(8, Math.min(window.innerWidth - 300, ev.clientX + 14)) + "px";
          tip.style.top = Math.max(12, ev.clientY - 12) + "px";
        });
        dot.addEventListener("mouseleave", function () { tip.style.display = "none"; });
      }
      dot.addEventListener("click", function () {
        if (tip) tip.style.display = "none";
        openDrawerByKey("ambient:" + aid, dot);
      });
      dot.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          openDrawerByKey("ambient:" + aid, dot);
        }
      });
    });

    // Mobile signal ticker rows open exact same drawer
    document.querySelectorAll("[data-open-item]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        openDrawerByKey(btn.getAttribute("data-open-item"), btn);
      });
    });

    // Enriched Evidence Drawer (with inert + focus trap)
    var backdrop = document.getElementById("dr-backdrop");
    var drawer = document.getElementById("dr-panel");
    var drKicker = document.getElementById("dr-kicker");
    var drBody = document.getElementById("dr-body");
    var drClose = document.getElementById("dr-close");
    var drCopyLink = document.getElementById("dr-copy-link");
    var drPrev = document.getElementById("dr-prev");
    var drNext = document.getElementById("dr-next");
    var drCount = document.getElementById("dr-count");
    var currentKey = null;
    var lastTrigger = null;

    if (drawer) {
      drawer.inert = true;
      drawer.setAttribute("aria-hidden", "true");
    }

    function closeDrawer(restoreFocus) {
      if (!drawer || !drawer.classList.contains("open")) return;
      drawer.classList.remove("open");
      drawer.inert = true;
      drawer.setAttribute("aria-hidden", "true");
      if (backdrop) backdrop.classList.remove("open");
      highlightPosterTarget(null);
      currentKey = null;
      if (restoreFocus !== false && lastTrigger && typeof lastTrigger.focus === "function") {
        lastTrigger.focus();
      }
      lastTrigger = null;
    }

    overlayApi.closeDrawer = closeDrawer;

    function renderSourceLinks(sources) {
      var box = el("div", "dr-sources");
      var famNames = { community: "COMM", research: "RES", code: "CODE", lab: "LAB", press: "PRESS" };
      (sources || []).forEach(function (s) {
        if (!isSafeHttps(s.url)) return;
        var a = el("a", "dr-src-link");
        a.href = s.url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        var fc = famNames[s.family] || "SRC";
        a.appendChild(el("span", "dr-src-lbl", (s.label || s.publisher || "Primary Source") + " \u2197"));
        a.appendChild(el("span", "dr-src-meta", [fc, s.publisher, s.metric_label].filter(Boolean).join(" \u00b7 ")));
        box.appendChild(a);
      });
      return box;
    }

    function openDrawerByKey(itemKey, triggerEl) {
      if (!drawer || !drBody || !itemKey) return false;
      var sep = itemKey.indexOf(":");
      if (sep === -1) return false;
      var kind = itemKey.slice(0, sep);
      var localId = itemKey.slice(sep + 1);
      var item = null;
      var kickerTxt = "";
      var titleTxt = "";
      var whyTxt = "";
      var detailTxt = "";
      var sources = [];

      if (kind === "trend") {
        item = trendsById[localId];
        if (!item) return false;
        kickerTxt = "#" + item.rank + " \u00b7 " + fmtPillarLabel(item.category) + " \u00b7 H" + item.heat + " \u00b7 V" + item.velocity;
        titleTxt = item.headline || "";
        whyTxt = item.why_it_matters || "";
        detailTxt = cleanSnippet(item.detail, "");
        sources = item.sources || [];
      } else if (kind === "radar") {
        item = radarBySlot[localId];
        if (!item) return false;
        kickerTxt = (item.kicker || localId.toUpperCase()) + " \u00b7 " + (item.metric || item.source_label || "");
        titleTxt = item.big_figure ? item.big_figure + " \u2014 " + (item.note || "") : (item.title || "");
        whyTxt = item.note || "";
        detailTxt = cleanSnippet(item.detail, "");
        if (isSafeHttps(item.url)) {
          sources = [{ label: item.title || item.source_label || "Open Primary Source", publisher: item.kicker || "Radar", family: "code", url: item.url, metric_label: item.metric || "" }];
        }
      } else if (kind === "ambient") {
        item = ambById[localId];
        if (!item) return false;
        kickerTxt = "AMBIENT \u00b7 " + fmtPillarLabel(item.category) + " \u00b7 H" + item.heat + " \u00b7 V" + item.velocity;
        titleTxt = item.headline || "";
        whyTxt = item.metric_label ? "Tracked below primary cutoff (" + item.metric_label + ")." : "Tracked below primary cutoff.";
        detailTxt = "";
        if (isSafeHttps(item.url)) {
          sources = [{ label: item.headline || "Open Primary Source", publisher: "Primary Source", family: "community", url: item.url, metric_label: item.metric_label || "" }];
        }
      } else {
        return false;
      }

      if (triggerEl) lastTrigger = triggerEl;
      currentKey = itemKey;
      highlightPosterTarget(itemKey);
      if (drKicker) drKicker.textContent = kickerTxt;

      var frag = document.createDocumentFragment();
      frag.appendChild(el("h2", "dr-title", titleTxt));
      if (whyTxt) frag.appendChild(el("p", "dr-why", whyTxt));
      if (detailTxt && detailTxt !== whyTxt) frag.appendChild(el("p", "dr-detail", detailTxt));

      // Ontology enrichment from inline slice (zero latency)
      var meta = (ONT_SLICE.items || {})[itemKey] || null;
      if (meta && meta.cl && (ONT_SLICE.clusters || {})[meta.cl]) {
        var cl = ONT_SLICE.clusters[meta.cl];
        var dc = domainColors(cl.dom);
        var clCard = el("div", "dr-cluster-card");
        clCard.style.setProperty("--cluster-accent", dc.bar);
        clCard.appendChild(el("div", "dr-cluster-kicker", "STORY CLUSTER \u00b7 " + cl.span + "D SPAN \u00b7 " + cl.n + " SIGNALS"));
        clCard.appendChild(el("div", "dr-cluster-title", cl.t));
        var dots = el("div", "dr-cluster-dots");
        (cl.dates || []).forEach(function (dStr) {
          var pill = el("a", "dr-date-pill" + (dStr === currentDate ? " is-here" : ""), fmtShortDate(dStr));
          var matchTl = (cl.tl || []).find(function (x) { return x.d === dStr; });
          pill.href = editionUrl(dStr, matchTl ? "item=" + encodeURIComponent(matchTl.ip) : "");
          dots.appendChild(pill);
        });
        clCard.appendChild(dots);
        var expBtn = el("button", "dr-cluster-btn", "Explore Cluster Arc \u2192");
        expBtn.type = "button";
        expBtn.addEventListener("click", function () {
          closeDrawer(false);
          overlayApi.openOntology({ tab: "clusters", clusterId: meta.cl });
        });
        clCard.appendChild(expBtn);
        frag.appendChild(clCard);
      }

      if (meta && meta.c && meta.c.length) {
        frag.appendChild(el("div", "dr-section-lbl", "Ontology Concepts"));
        var cChips = el("div", "dr-chips");
        meta.c.forEach(function (cid) {
          var cm = (ONT_SLICE.concepts || {})[cid];
          if (!cm) return;
          var dc = domainColors(cm.dom);
          var btn = el("button", "ont-chip", cm.l);
          btn.type = "button";
          btn.style.setProperty("--chip-wash", dc.wash);
          btn.style.setProperty("--chip-ink", dc.ink);
          btn.style.setProperty("--chip-border", dc.bar);
          btn.addEventListener("click", function () {
            closeDrawer(false);
            overlayApi.openOntology({ tab: "concepts", conceptId: cid });
          });
          cChips.appendChild(btn);
        });
        frag.appendChild(cChips);
      }

      if (meta && meta.e && meta.e.length) {
        frag.appendChild(el("div", "dr-section-lbl", "Key Entities"));
        var eChips = el("div", "dr-chips");
        meta.e.forEach(function (eid) {
          var em = (ONT_SLICE.entities || {})[eid];
          if (!em) return;
          var btn = el("button", "ont-chip is-entity", em.n);
          btn.type = "button";
          btn.addEventListener("click", function () {
            closeDrawer(false);
            overlayApi.openOntology({ tab: "entities", entityId: eid });
          });
          eChips.appendChild(btn);
        });
        frag.appendChild(eChips);
      }

      // Cross-date distinct related signals (avoids repeating exact same cluster dates already shown above)
      var relWrap = el("div");
      frag.appendChild(relWrap);
      if (meta && (meta.c && meta.c.length)) {
        populateRelatedSignals(relWrap, itemKey, currentDate, meta, titleTxt);
      }

      if (sources.length) {
        frag.appendChild(el("div", "dr-section-lbl", "Primary Sources"));
        frag.appendChild(renderSourceLinks(sources));
      }

      drBody.replaceChildren(frag);

      var pos = orderedKeys.indexOf(itemKey);
      if (drCount) drCount.textContent = pos >= 0 ? (pos + 1) + " / " + orderedKeys.length + " signals" : "";
      if (drPrev) drPrev.disabled = pos <= 0;
      if (drNext) drNext.disabled = pos < 0 || pos >= orderedKeys.length - 1;

      if (drCopyLink) {
        drCopyLink.onclick = function () {
          var permHref = new URL(editionUrl(currentDate, "item=" + encodeURIComponent(itemKey)), window.location.href).href;
          copyText(permHref, drCopyLink, "Copied!");
        };
      }

      drawer.inert = false;
      drawer.setAttribute("aria-hidden", "false");
      if (backdrop) backdrop.classList.add("open");
      drawer.classList.add("open");
      if (drClose) drClose.focus();
      return true;
    }

    function populateRelatedSignals(container, itemKey, curDate, meta, curTitle) {
      loadAllData().then(function (bundle) {
        if (currentKey !== itemKey) return;
        var items = bundle.itemsDoc.items || [];
        var cSet = {};
        (meta.c || []).forEach(function (c) { cSet[c] = true; });
        var curNorm = fold(curTitle);
        var matches = [];
        for (var i = 0; i < items.length; i++) {
          var it = items[i];
          if (it.d === curDate) continue;
          // Skip items already represented in the Story Cluster card right above
          if (meta.cl && it._clId === meta.cl) continue;
          var sharedC = (it._cIds || []).some(function (c) { return !!cSet[c]; });
          if (!sharedC) continue;
          if (fold(it.hl) === curNorm) continue;
          var kindBoost = it.k === "t" ? 18 : (it.k === "r" ? 6 : 0);
          matches.push({ item: it, prio: it.h + kindBoost });
        }
        matches.sort(function (a, b) { return b.prio - a.prio || b.item.d.localeCompare(a.item.d); });
        var picked = [];
        var seenHl = {};
        var seenDate = {};
        for (var j = 0; j < matches.length && picked.length < 3; j++) {
          var m = matches[j].item;
          var hk = fold(m.hl);
          if (seenHl[hk] || seenDate[m.d]) continue;
          seenHl[hk] = true;
          seenDate[m.d] = true;
          picked.push(m);
        }
        if (!picked.length) return;
        var frag = document.createDocumentFragment();
        frag.appendChild(el("div", "dr-section-lbl", "Related Signals in Ontology"));
        var list = el("div", "dr-related-list");
        picked.forEach(function (it) {
          var a = el("a", "dr-related-link");
          a.href = editionUrl(it.d, "item=" + encodeURIComponent(it.ip));
          var rankTag = it.k === "t" ? "#" + it.r : (it.k === "r" ? String(it.r || "RADAR").toUpperCase() : "AMBIENT");
          a.appendChild(el("span", "dr-related-meta", it.d + " \u00b7 " + rankTag + " \u00b7 Heat " + it.h));
          a.appendChild(el("span", "dr-related-hl", it.hl + " \u2192"));
          list.appendChild(a);
        });
        frag.appendChild(list);
        container.replaceChildren(frag);
      }).catch(function () { /* silent offline */ });
    }

    function stepDrawer(delta) {
      if (!currentKey) return;
      var pos = orderedKeys.indexOf(currentKey);
      var nextPos = pos + delta;
      if (nextPos >= 0 && nextPos < orderedKeys.length) {
        openDrawerByKey(orderedKeys[nextPos], null);
      }
    }

    if (backdrop) backdrop.addEventListener("click", function () { closeDrawer(true); });
    if (drClose) drClose.addEventListener("click", function () { closeDrawer(true); });
    if (drPrev) drPrev.addEventListener("click", function () { stepDrawer(-1); });
    if (drNext) drNext.addEventListener("click", function () { stepDrawer(1); });

    if (drawer) {
      drawer.addEventListener("keydown", function (ev) {
        if (!drawer.classList.contains("open")) return;
        trapFocus(drawer, ev);
      });
    }

    document.addEventListener("keydown", function (ev) {
      if (!drawer || !drawer.classList.contains("open")) return;
      if (isEditableTarget(ev.target)) return;
      if (ev.key === "[") {
        ev.preventDefault();
        stepDrawer(-1);
      } else if (ev.key === "]") {
        ev.preventDefault();
        stepDrawer(1);
      }
    });

    overlayApi.openItemDrawer = function (itemKey) {
      return openDrawerByKey(itemKey, null);
    };
  }

  /* -------------------------------------------------------------------------
   * 2. Date Jump Calendar Popover & Overflow Menu
   * ------------------------------------------------------------------------- */

  function initDateJumpAndMoreMenu() {
    var popBackdrop = document.getElementById("pop-backdrop");
    var dpTrigger = document.getElementById("date-jump-trigger");
    var dpPop = document.getElementById("dp-popover");
    var moreTrigger = document.getElementById("more-menu-trigger");
    var moreMenu = document.getElementById("more-menu");

    var currentEditionDate = document.documentElement.getAttribute("data-edition-date") || "";
    var viewYear = 2026;
    var viewMonth = 12;
    if (currentEditionDate && currentEditionDate.indexOf("-") !== -1) {
      var pts = currentEditionDate.split("-");
      viewYear = parseInt(pts[0], 10);
      viewMonth = parseInt(pts[1], 10);
    }

    function closePopovers(restoreFocus) {
      var dpWasOpen = dpPop && !dpPop.hidden;
      var moreWasOpen = moreMenu && !moreMenu.hidden;
      if (dpPop) dpPop.hidden = true;
      if (moreMenu) moreMenu.hidden = true;
      if (popBackdrop) popBackdrop.hidden = true;
      if (dpTrigger) dpTrigger.setAttribute("aria-expanded", "false");
      if (moreTrigger) moreTrigger.setAttribute("aria-expanded", "false");
      if (restoreFocus) {
        if (dpWasOpen && dpTrigger) dpTrigger.focus();
        else if (moreWasOpen && moreTrigger) moreTrigger.focus();
      }
    }

    overlayApi.closeAllPopovers = closePopovers;

    if (popBackdrop) popBackdrop.addEventListener("click", function () { closePopovers(true); });

    if (moreTrigger && moreMenu) {
      moreTrigger.addEventListener("click", function () {
        var willOpen = moreMenu.hidden;
        closePopovers(false);
        if (willOpen) {
          moreMenu.hidden = false;
          if (popBackdrop) popBackdrop.hidden = false;
          moreTrigger.setAttribute("aria-expanded", "true");
          var firstItem = moreMenu.querySelector('[role="menuitem"]');
          if (firstItem) firstItem.focus();
        }
      });
      moreMenu.addEventListener("click", function (ev) {
        var item = ev.target && ev.target.closest ? ev.target.closest('[role="menuitem"]') : null;
        if (item && !item.hasAttribute("data-copy-url") && !item.hasAttribute("data-copy-target")) {
          closePopovers(false);
        }
      });
      moreMenu.addEventListener("keydown", function (ev) {
        var items = Array.prototype.slice.call(moreMenu.querySelectorAll('[role="menuitem"]'));
        if (!items.length) return;
        var idx = items.indexOf(document.activeElement);
        if (ev.key === "ArrowDown") {
          ev.preventDefault();
          items[(idx + 1) % items.length].focus();
        } else if (ev.key === "ArrowUp") {
          ev.preventDefault();
          items[(idx - 1 + items.length) % items.length].focus();
        } else {
          trapFocus(moreMenu, ev);
        }
      });
    }

    if (!dpTrigger || !dpPop) return;

    var dpTitle = document.getElementById("dp-month-title");
    var dpPrev = document.getElementById("dp-prev-month");
    var dpNext = document.getElementById("dp-next-month");
    var dpLatestBtn = document.getElementById("dp-latest-btn");
    var dpGrid = document.getElementById("dp-grid");
    var dpPreview = document.getElementById("dp-preview");
    var dpMonths = document.getElementById("dp-months");
    var dpInput = document.getElementById("dp-quick-input");
    var dpMatches = document.getElementById("dp-quick-matches");

    var availableMonths = [];

    function renderPreview(ed) {
      if (!dpPreview) return;
      if (!ed) {
        dpPreview.replaceChildren(el("div", "dp-preview-meta", "Hover or focus a date to preview"));
        return;
      }
      dpPreview.replaceChildren(
        el("div", "dp-preview-meta", ed.d + " \u00b7 Ed. #" + String(ed.n).padStart(3, "0") + " \u00b7 Pulse " + ed.p + " " + ed.b),
        el("div", "dp-preview-hl", ed.hl)
      );
    }

    function renderCalendar() {
      var ont = dataCache.ontology;
      if (!ont || !dpGrid) return;
      var editions = ont.editions || [];
      var monthsSet = {};
      editions.forEach(function (e) {
        monthsSet[e.d.slice(0, 7)] = (monthsSet[e.d.slice(0, 7)] || 0) + 1;
      });
      availableMonths = Object.keys(monthsSet).sort();

      var ymKey = String(viewYear) + "-" + String(viewMonth).padStart(2, "0");
      var mIdx = availableMonths.indexOf(ymKey);
      if (mIdx === -1 && availableMonths.length) {
        ymKey = availableMonths[availableMonths.length - 1];
        viewYear = parseInt(ymKey.slice(0, 4), 10);
        viewMonth = parseInt(ymKey.slice(5, 7), 10);
        mIdx = availableMonths.length - 1;
      }

      var monthNames = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
      if (dpTitle) dpTitle.textContent = monthNames[viewMonth - 1] + " " + viewYear;
      if (dpPrev) dpPrev.disabled = mIdx <= 0;
      if (dpNext) dpNext.disabled = mIdx < 0 || mIdx >= availableMonths.length - 1;
      if (dpLatestBtn) {
        var onLatest = currentEditionDate === ont.latest_date;
        dpLatestBtn.classList.toggle("is-disabled", onLatest);
        if (onLatest) {
          dpLatestBtn.setAttribute("aria-disabled", "true");
          dpLatestBtn.setAttribute("tabindex", "-1");
        } else {
          dpLatestBtn.removeAttribute("aria-disabled");
          dpLatestBtn.removeAttribute("tabindex");
        }
      }

      var firstDay = new Date(Date.UTC(viewYear, viewMonth - 1, 1));
      var startCol = (firstDay.getUTCDay() + 6) % 7;
      var daysInMonth = new Date(Date.UTC(viewYear, viewMonth, 0)).getUTCDate();

      var frag = document.createDocumentFragment();
      for (var pad = 0; pad < startCol; pad++) {
        frag.appendChild(el("span", "dp-cell is-empty", ""));
      }
      for (var d = 1; d <= daysInMonth; d++) {
        var iso = ymKey + "-" + String(d).padStart(2, "0");
        var ed = dataCache.editionMap[iso];
        if (ed) {
          var isCur = iso === currentEditionDate;
          var a = el("a", "dp-cell is-live" + (isCur ? " is-current" : ""));
          a.href = editionUrl(iso);
          a.setAttribute("aria-label", iso + " Ed. #" + ed.n + " Pulse " + ed.p + ": " + ed.hl);
          a.appendChild(el("span", "", String(d)));
          var dot = el("span", "dp-cell-dot");
          dot.style.background = isCur ? "#FAF7F2" : pulseColor(ed.b);
          a.appendChild(dot);
          (function (edRef) {
            a.addEventListener("mouseenter", function () { renderPreview(edRef); });
            a.addEventListener("focus", function () { renderPreview(edRef); });
          })(ed);
          frag.appendChild(a);
        } else {
          frag.appendChild(el("span", "dp-cell is-off", String(d)));
        }
      }
      dpGrid.replaceChildren(frag);

      if (dpMonths) {
        var mFrag = document.createDocumentFragment();
        availableMonths.slice().reverse().forEach(function (ym) {
          var y = ym.slice(0, 4);
          var m = parseInt(ym.slice(5, 7), 10);
          var chip = el("button", "dp-month-chip" + (ym === ymKey ? " is-active" : ""), monthNames[m - 1].slice(0, 3) + " '" + y.slice(2) + " (" + monthsSet[ym] + ")");
          chip.type = "button";
          chip.addEventListener("click", function () {
            viewYear = parseInt(y, 10);
            viewMonth = m;
            renderCalendar();
          });
          mFrag.appendChild(chip);
        });
        dpMonths.replaceChildren(mFrag);
      }

      renderPreview(dataCache.editionMap[currentEditionDate] || editions[0] || null);
    }

    if (dpPrev) {
      dpPrev.addEventListener("click", function () {
        var ymKey = String(viewYear) + "-" + String(viewMonth).padStart(2, "0");
        var idx = availableMonths.indexOf(ymKey);
        if (idx > 0) {
          var prev = availableMonths[idx - 1];
          viewYear = parseInt(prev.slice(0, 4), 10);
          viewMonth = parseInt(prev.slice(5, 7), 10);
          renderCalendar();
        }
      });
    }
    if (dpNext) {
      dpNext.addEventListener("click", function () {
        var ymKey = String(viewYear) + "-" + String(viewMonth).padStart(2, "0");
        var idx = availableMonths.indexOf(ymKey);
        if (idx >= 0 && idx + 1 < availableMonths.length) {
          var nxt = availableMonths[idx + 1];
          viewYear = parseInt(nxt.slice(0, 4), 10);
          viewMonth = parseInt(nxt.slice(5, 7), 10);
          renderCalendar();
        }
      });
    }

    dpPop.addEventListener("keydown", function (ev) {
      if (!dpPop.hidden) trapFocus(dpPop, ev);
    });

    if (dpInput && dpMatches) {
      dpInput.addEventListener("input", function () {
        var q = fold(dpInput.value.trim());
        if (!q || !dataCache.ontology) {
          dpMatches.hidden = true;
          dpMatches.replaceChildren();
          return;
        }
        var eds = (dataCache.ontology.editions || []).filter(function (e) {
          var hay = fold(e.d + " #" + e.n + " #" + String(e.n).padStart(3, "0") + " " + e.hl + " " + e.b);
          return hay.indexOf(q) !== -1;
        }).slice(0, 8);
        var frag = document.createDocumentFragment();
        if (!eds.length) {
          frag.appendChild(el("div", "dp-match-item", "No edition matches '" + dpInput.value.trim() + "'"));
        } else {
          eds.forEach(function (e) {
            var a = el("a", "dp-match-item");
            a.href = editionUrl(e.d);
            a.appendChild(el("strong", "", e.d + " (#" + String(e.n).padStart(3, "0") + ")"));
            a.appendChild(el("span", "mono-meta", "P" + e.p));
            frag.appendChild(a);
          });
        }
        dpMatches.replaceChildren(frag);
        dpMatches.hidden = false;
      });
      dpInput.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter") {
          var firstLink = dpMatches.querySelector("a.dp-match-item");
          if (firstLink) window.location.href = firstLink.href;
        }
      });
    }

    function openDateJump() {
      var wasOpen = !dpPop.hidden;
      closePopovers(false);
      if (wasOpen) return;
      dpPop.hidden = false;
      if (popBackdrop) popBackdrop.hidden = false;
      dpTrigger.setAttribute("aria-expanded", "true");
      if (dpInput) dpInput.value = "";
      if (dpMatches) dpMatches.hidden = true;
      loadOntology().then(function () {
        renderCalendar();
        if (dpInput) dpInput.focus();
      }).catch(function () {
        if (dpPreview) dpPreview.textContent = "Archive index unavailable offline.";
      });
    }

    overlayApi.openDateJump = openDateJump;
    dpTrigger.addEventListener("click", openDateJump);
    dpTrigger.addEventListener("mouseenter", function () { loadOntology().catch(function () {}); });
  }

  /* -------------------------------------------------------------------------
   * 3. Instant Client-Side Search Command Palette (/ or Cmd+K)
   * ------------------------------------------------------------------------- */

  function runSearchQuery(rawQuery, domainFilter) {
    var ont = dataCache.ontology;
    var itemsDoc = dataCache.items;
    if (!ont || !itemsDoc) return { clusters: [], concepts: [], entities: [], items: [], editions: [] };

    var tokens = tokenizeQuery(rawQuery);
    var fullFold = fold(rawQuery.trim());
    var dom = domainFilter && domainFilter !== "all" ? domainFilter : null;

    function scoreRecord(fields, baseBoost, primaryText) {
      if (!tokens.length) return baseBoost;
      var matched = 0;
      var sum = 0;
      for (var t = 0; t < tokens.length; t++) {
        var tok = tokens[t];
        var best = 0;
        for (var f = 0; f < fields.length; f++) {
          var m = matchToken(tok, fields[f][0]);
          if (m > 0) {
            var s = m * fields[f][1];
            if (s > best) best = s;
          }
        }
        if (best > 0) {
          matched++;
          sum += best;
        }
      }
      if (matched === 0) return 0;
      if (tokens.length >= 2 && matched < Math.ceil(tokens.length * 0.67)) return 0;
      var penalty = matched < tokens.length ? 0.45 : 1.0;
      var phraseBonus = fullFold.length >= 3 && fold(primaryText).indexOf(fullFold) !== -1 ? 1.35 : 1.0;
      return sum * penalty * phraseBonus * baseBoost;
    }

    var concepts = [];
    (ont.concepts || []).forEach(function (c) {
      if (dom && c.domain !== dom) return;
      var boost = 1 + 0.12 * Math.log(1 + c.story_count) + (c.status === "surging" || c.status === "emerging" ? 0.16 : 0);
      var sc = scoreRecord([[c._wLbl || [], 11], [c._wKw || [], 6]], boost, c.label);
      if (sc > 0) concepts.push({ obj: c, score: sc });
    });
    concepts.sort(function (a, b) { return b.score - a.score; });

    var clusters = [];
    (ont.clusters || []).forEach(function (cl) {
      if (dom && cl.domain !== dom) return;
      var boost = 1 + 0.15 * (cl.peak_heat / 100) + 0.12 * Math.min(1, cl.day_span / 7) + (cl.status !== "cooling" ? 0.14 : 0);
      var sc = scoreRecord([[cl._wTitle || [], 11], [cl._wMeta || [], 7], [cl._wTl || [], 3.5]], boost, cl.title);
      if (sc > 0) clusters.push({ obj: cl, score: sc });
    });
    clusters.sort(function (a, b) { return b.score - a.score; });

    var entities = [];
    (ont.entities || []).forEach(function (e) {
      if (dom && (e.domains || []).indexOf(dom) === -1) return;
      var boost = 1 + 0.12 * Math.log(1 + e.story_count);
      var sc = scoreRecord([[e._wName || [], 12], [e._wAlias || [], 8]], boost, e.name);
      if (sc > 0) entities.push({ obj: e, score: sc });
    });
    entities.sort(function (a, b) { return b.score - a.score; });

    var items = [];
    (itemsDoc.items || []).forEach(function (it) {
      if (dom && it.dom !== dom && it.p !== dom) return;
      var kindBonus = it.k === "t" ? 0.16 : (it.k === "r" ? 0.08 : 0);
      var boost = 1 + 0.18 * (it.h / 100) + kindBonus;
      var sc = scoreRecord([[it._wHl || [], 10], [it._wEnt || [], 7.5], [it._wSub || [], 4.5]], boost, it.hl);
      if (sc > 0) items.push({ obj: it, score: sc });
    });
    items.sort(function (a, b) { return b.score - a.score || b.obj.d.localeCompare(a.obj.d); });

    var editions = [];
    (ont.editions || []).forEach(function (ed) {
      if (dom && ed.dp !== dom) return;
      var boost = 1 + 0.08 * (ed.p / 100);
      var sc = scoreRecord([[ed._wDate || [], 10], [ed._wText || [], 6.5]], boost, ed.d + " " + ed.hl);
      if (sc > 0) editions.push({ obj: ed, score: sc });
    });
    editions.sort(function (a, b) { return b.score - a.score || b.obj.d.localeCompare(a.obj.d); });

    return {
      concepts: concepts.map(function (x) { return x.obj; }),
      clusters: clusters.map(function (x) { return x.obj; }),
      entities: entities.map(function (x) { return x.obj; }),
      items: items.map(function (x) { return x.obj; }),
      editions: editions.map(function (x) { return x.obj; })
    };
  }

  function initSearchPalette() {
    var backdrop = document.getElementById("sp-backdrop");
    var modalEl = backdrop ? backdrop.querySelector(".sp-modal") : null;
    var input = document.getElementById("sp-input");
    var clearBtn = document.getElementById("sp-clear");
    var closeBtn = document.getElementById("sp-close");
    var resultsEl = document.getElementById("sp-results");
    var statusEl = document.getElementById("sp-status");
    var domainsEl = document.getElementById("sp-domains");
    var tabBtns = Array.prototype.slice.call(document.querySelectorAll("[data-sp-tab]"));
    var triggers = Array.prototype.slice.call(document.querySelectorAll("[data-open-search]"));

    if (!backdrop || !input || !resultsEl) return;

    var state = { q: "", tab: "all", domain: "all", selectedIdx: -1 };
    var lastFocus = null;
    var currentDate = document.documentElement.getAttribute("data-edition-date") || "";

    function closeSearch(restoreFocus) {
      if (backdrop.hidden) return;
      backdrop.hidden = true;
      if (restoreFocus !== false && lastFocus && typeof lastFocus.focus === "function") lastFocus.focus();
      lastFocus = null;
    }

    overlayApi.closeSearch = closeSearch;

    function buildDomainPills(ont) {
      if (!domainsEl || domainsEl.childElementCount > 0) return;
      var allBtn = el("button", "sp-dom-pill", "All Domains");
      allBtn.type = "button";
      allBtn.setAttribute("data-sp-domain", "all");
      allBtn.setAttribute("aria-pressed", "true");
      domainsEl.appendChild(allBtn);
      (ont.domains || []).forEach(function (d) {
        var b = el("button", "sp-dom-pill", d.short);
        b.type = "button";
        b.setAttribute("data-sp-domain", d.id);
        b.setAttribute("aria-pressed", "false");
        domainsEl.appendChild(b);
      });
      domainsEl.addEventListener("click", function (ev) {
        var btn = ev.target && ev.target.closest ? ev.target.closest("[data-sp-domain]") : null;
        if (!btn) return;
        state.domain = btn.getAttribute("data-sp-domain") || "all";
        domainsEl.querySelectorAll("[data-sp-domain]").forEach(function (b) {
          b.setAttribute("aria-pressed", b.getAttribute("data-sp-domain") === state.domain ? "true" : "false");
        });
        renderResults();
      });
    }

    function makeClusterRow(cl, tokens, compactDiscovery) {
      var dc = domainColors(cl.domain);
      var btn = el("button", "sp-row");
      btn.type = "button";
      btn.style.setProperty("--row-accent", dc.bar);
      var top = el("div", "sp-row-top");
      var left = el("span", "sp-row-badges");
      if (!compactDiscovery) left.appendChild(el("span", "sp-badge is-cluster", "Cluster \u00b7 " + cl.day_span + "d arc"));
      else left.appendChild(el("span", "sp-badge is-cluster", cl.day_span + "d arc"));
      left.appendChild(makeStatusPill(cl.status));
      top.append(left, el("span", "sp-row-meta", fmtDateSpan(cl.first_date, cl.last_date) + " \u00b7 H" + cl.peak_heat));
      var hl = el("div", "sp-row-hl");
      appendHighlighted(hl, cl.title, tokens);
      btn.append(top, hl);
      if (!compactDiscovery) {
        var sub = el("div", "sp-row-sub");
        var arcPrefix = cl.item_count + " signals across " + cl.edition_dates.length + " editions";
        var summaryTxt = cl.summary ? (arcPrefix + " \u2014 " + cl.summary) : arcPrefix;
        appendHighlighted(sub, summaryTxt, tokens);
        btn.appendChild(sub);
      }
      btn.addEventListener("click", function () {
        closeSearch(false);
        overlayApi.openOntology({ tab: "clusters", clusterId: cl.id });
      });
      return btn;
    }

    function makeConceptRow(c, tokens, compactDiscovery) {
      var dc = domainColors(c.domain);
      var btn = el("button", "sp-row");
      btn.type = "button";
      btn.style.setProperty("--row-accent", dc.bar);
      var top = el("div", "sp-row-top");
      var left = el("span", "sp-row-badges");
      if (!compactDiscovery) {
        left.appendChild(el("span", "sp-badge is-concept", c.origin === "emergent" ? "Evolved" : "Concept"));
      } else if (c.origin === "emergent") {
        left.appendChild(el("span", "st-pill st-evolved", "Evolved"));
      }
      left.appendChild(makeStatusPill(c.status));
      top.append(left, el("span", "sp-row-meta", c.story_count + " stories \u00b7 " + c.day_count + "d"));
      var hl = el("div", "sp-row-hl");
      appendHighlighted(hl, c.label, tokens);
      var sub = el("div", "sp-row-sub", ((dataCache.domainMap[c.domain] || {}).short || c.domain) + " \u00b7 " + fmtDateSpan(c.first_seen, c.last_seen));
      btn.append(top, hl, sub);
      btn.addEventListener("click", function () {
        closeSearch(false);
        overlayApi.openOntology({ tab: "concepts", conceptId: c.id });
      });
      return btn;
    }

    function makeEntityRow(e, tokens) {
      var btn = el("button", "sp-row");
      btn.type = "button";
      btn.style.setProperty("--row-accent", "#226296");
      var top = el("div", "sp-row-top");
      var left = el("span", "sp-row-badges");
      left.appendChild(el("span", "sp-badge is-entity", e.type));
      top.append(left, el("span", "sp-row-meta", e.story_count + " stories \u00b7 H" + e.peak_heat));
      var hl = el("div", "sp-row-hl");
      appendHighlighted(hl, e.name, tokens);
      btn.append(top, hl);
      if (e.aliases && e.aliases.length) {
        btn.appendChild(el("div", "sp-row-sub", "Also: " + e.aliases.join(", ")));
      }
      btn.addEventListener("click", function () {
        closeSearch(false);
        overlayApi.openOntology({ tab: "entities", entityId: e.id });
      });
      return btn;
    }

    function makeItemRow(it, tokens) {
      var dc = domainColors(it.dom || it.p);
      var a = el("a", "sp-row");
      a.href = editionUrl(it.d, "item=" + encodeURIComponent(it.ip));
      a.style.setProperty("--row-accent", dc.bar);
      var top = el("div", "sp-row-top");
      var left = el("span", "sp-row-badges");
      var kBadge = it.k === "t" ? "#" + it.r + " Ranked" : (it.k === "r" ? "Radar" : "Ambient");
      left.appendChild(el("span", "sp-badge", kBadge));
      if (it._clId) left.appendChild(el("span", "sp-badge is-cluster", "Cluster"));
      top.append(left, el("span", "sp-row-meta", it.d + " \u00b7 H" + it.h));
      var hl = el("div", "sp-row-hl");
      appendHighlighted(hl, it.hl, tokens);
      a.append(top, hl);
      if (it.w) {
        var sub = el("div", "sp-row-sub");
        appendHighlighted(sub, it.w, tokens);
        a.appendChild(sub);
      }
      a.addEventListener("click", function (ev) {
        if (currentDate && it.d === currentDate && overlayApi.openItemDrawer(it.ip)) {
          ev.preventDefault();
          closeSearch(false);
        }
      });
      return a;
    }

    function makeEditionRow(ed, tokens) {
      var a = el("a", "sp-row");
      a.href = editionUrl(ed.d);
      a.style.setProperty("--row-accent", pulseColor(ed.b));
      var top = el("div", "sp-row-top");
      var left = el("span", "sp-row-badges");
      left.appendChild(el("span", "sp-badge", ed.d + " \u00b7 #" + String(ed.n).padStart(3, "0")));
      top.append(left, el("span", "sp-row-meta", "Pulse " + ed.p + " " + ed.b));
      var hl = el("div", "sp-row-hl");
      appendHighlighted(hl, ed.hl, tokens);
      var sub = el("div", "sp-row-sub");
      appendHighlighted(sub, ed.tg, tokens);
      a.append(top, hl, sub);
      return a;
    }

    function makeSectionHeading(label, totalCount, targetTab) {
      var hd = el("div", "sp-group-title");
      hd.appendChild(el("span", "", label + " (" + totalCount + ")"));
      if (targetTab && state.tab === "all") {
        var more = el("button", "sp-more-link", "View all " + totalCount + " \u2192");
        more.type = "button";
        more.addEventListener("click", function () {
          state.tab = targetTab;
          renderResults();
        });
        hd.appendChild(more);
      }
      return hd;
    }

    function renderDiscovery(ont) {
      var grid = el("div", "sp-empty-grid");
      var leftCol = el("div");
      leftCol.appendChild(el("div", "sp-group-title", "Surging & Emerging Concepts"));
      var cList = el("div", "sp-list");
      (ont.concepts || []).filter(function (c) {
        return state.domain === "all" || c.domain === state.domain;
      }).slice(0, 6).forEach(function (c) {
        cList.appendChild(makeConceptRow(c, [], true));
      });
      leftCol.appendChild(cList);

      var rightCol = el("div");
      rightCol.appendChild(el("div", "sp-group-title", "Active Multi-Day Story Clusters"));
      var clList = el("div", "sp-list");
      (ont.clusters || []).filter(function (cl) {
        return state.domain === "all" || cl.domain === state.domain;
      }).slice(0, 6).forEach(function (cl) {
        clList.appendChild(makeClusterRow(cl, [], true));
      });
      rightCol.appendChild(clList);

      grid.append(leftCol, rightCol);
      resultsEl.replaceChildren(grid);
      if (statusEl) {
        statusEl.textContent = (ont.counts.items || 0) + " items \u00b7 " + (ont.counts.clusters || 0) + " clusters \u00b7 " + (ont.counts.concepts || 0) + " concepts";
      }
    }

    function updateSelection() {
      var rows = resultsEl.querySelectorAll(".sp-row");
      rows.forEach(function (r, idx) {
        r.classList.toggle("is-selected", idx === state.selectedIdx);
        if (idx === state.selectedIdx) r.scrollIntoView({ block: "nearest" });
      });
    }

    function renderResults() {
      if (!dataCache.ontology || !dataCache.items) return;
      if (clearBtn) clearBtn.hidden = !state.q;
      tabBtns.forEach(function (b) {
        b.setAttribute("aria-selected", b.getAttribute("data-sp-tab") === state.tab ? "true" : "false");
      });

      var q = state.q.trim();
      state.selectedIdx = -1;
      if (!q && state.tab === "all") {
        tabBtns.forEach(function (b) {
          var t = b.getAttribute("data-sp-tab");
          if (t === "all") b.textContent = "All";
          else if (t === "clusters") b.textContent = "Clusters & Topics";
          else if (t === "items") b.textContent = "Items";
          else if (t === "editions") b.textContent = "Editions";
        });
        renderDiscovery(dataCache.ontology);
        return;
      }

      var tokens = tokenizeQuery(q);
      var res = runSearchQuery(q, state.domain);
      var totalClustersTopics = res.clusters.length + res.concepts.length + res.entities.length;

      tabBtns.forEach(function (b) {
        var t = b.getAttribute("data-sp-tab");
        if (t === "all") b.textContent = "All (" + (totalClustersTopics + res.items.length + res.editions.length) + ")";
        else if (t === "clusters") b.textContent = "Clusters & Topics (" + totalClustersTopics + ")";
        else if (t === "items") b.textContent = "Items (" + res.items.length + ")";
        else if (t === "editions") b.textContent = "Editions (" + res.editions.length + ")";
      });

      var frag = document.createDocumentFragment();
      var shown = 0;

      // In ALL view, keep upper ontology groups tight (2 clusters + 2 concepts/entities) so Individual Signals appear immediately above the fold!
      if (state.tab === "all" || state.tab === "clusters") {
        var clLim = state.tab === "all" ? 2 : 24;
        var cLim = state.tab === "all" ? 2 : 16;
        var eLim = state.tab === "all" ? 1 : 16;
        if (res.clusters.length) {
          frag.appendChild(makeSectionHeading("Story Clusters", res.clusters.length, res.clusters.length > clLim ? "clusters" : null));
          var clBox = el("div", "sp-list");
          res.clusters.slice(0, clLim).forEach(function (cl) { clBox.appendChild(makeClusterRow(cl, tokens, false)); shown++; });
          frag.appendChild(clBox);
        }
        if (res.concepts.length) {
          frag.appendChild(makeSectionHeading("Ontology Concepts", res.concepts.length, res.concepts.length > cLim ? "clusters" : null));
          var cBox = el("div", "sp-list");
          res.concepts.slice(0, cLim).forEach(function (c) { cBox.appendChild(makeConceptRow(c, tokens, false)); shown++; });
          frag.appendChild(cBox);
        }
        if (res.entities.length && (state.tab === "clusters" || !res.items.length)) {
          frag.appendChild(makeSectionHeading("Entities", res.entities.length, null));
          var eBox = el("div", "sp-list");
          res.entities.slice(0, eLim).forEach(function (e) { eBox.appendChild(makeEntityRow(e, tokens)); shown++; });
          frag.appendChild(eBox);
        }
      }

      if (state.tab === "all" || state.tab === "items") {
        var iLim = state.tab === "all" ? 8 : 45;
        if (res.items.length) {
          frag.appendChild(makeSectionHeading("Individual Signals", res.items.length, res.items.length > iLim ? "items" : null));
          var iBox = el("div", "sp-list");
          res.items.slice(0, iLim).forEach(function (it) { iBox.appendChild(makeItemRow(it, tokens)); shown++; });
          frag.appendChild(iBox);
        }
      }

      if (state.tab === "all" && res.entities.length && res.items.length) {
        frag.appendChild(makeSectionHeading("Entities", res.entities.length, res.entities.length > 2 ? "clusters" : null));
        var eTail = el("div", "sp-list");
        res.entities.slice(0, 2).forEach(function (e) { eTail.appendChild(makeEntityRow(e, tokens)); shown++; });
        frag.appendChild(eTail);
      }

      if (state.tab === "all" || state.tab === "editions") {
        var edLim = state.tab === "all" ? 3 : 38;
        if (res.editions.length) {
          frag.appendChild(makeSectionHeading("Editions", res.editions.length, res.editions.length > edLim ? "editions" : null));
          var edBox = el("div", "sp-list");
          res.editions.slice(0, edLim).forEach(function (ed) { edBox.appendChild(makeEditionRow(ed, tokens)); shown++; });
          frag.appendChild(edBox);
        }
      }

      if (shown === 0) {
        frag.appendChild(el("p", "page-deck", "No signals, clusters, or concepts match '" + q + "'. Try a broader keyword or switch domain."));
      }

      resultsEl.replaceChildren(frag);
      if (statusEl) {
        statusEl.textContent = (res.items.length + totalClustersTopics + res.editions.length) + " matches";
      }
    }

    function openSearch(initialQ) {
      overlayApi.closeAllPopovers(false);
      overlayApi.closeDrawer(false);
      overlayApi.closeOntology(false);
      lastFocus = document.activeElement;
      backdrop.hidden = false;
      if (typeof initialQ === "string") {
        state.q = initialQ;
        input.value = initialQ;
      }
      input.focus();
      input.select();
      resultsEl.replaceChildren(el("p", "mono-meta", "Loading index\u2026"));
      loadAllData().then(function (bundle) {
        buildDomainPills(bundle.ontology);
        renderResults();
      }).catch(function () {
        resultsEl.replaceChildren(el("p", "page-deck", "Search index could not be loaded."));
      });
    }

    overlayApi.openSearch = openSearch;

    triggers.forEach(function (t) {
      t.addEventListener("click", function () { openSearch(); });
      t.addEventListener("mouseenter", function () { loadAllData().catch(function () {}); });
    });

    var searchTimer = 0;
    input.addEventListener("input", function () {
      state.q = input.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(renderResults, 50);
    });

    if (clearBtn) {
      clearBtn.addEventListener("click", function () {
        state.q = "";
        input.value = "";
        input.focus();
        renderResults();
      });
    }

    if (closeBtn) closeBtn.addEventListener("click", function () { closeSearch(true); });
    backdrop.addEventListener("click", function (ev) {
      if (ev.target === backdrop) closeSearch(true);
    });

    tabBtns.forEach(function (b, idx) {
      b.addEventListener("click", function () {
        state.tab = b.getAttribute("data-sp-tab") || "all";
        renderResults();
      });
      b.addEventListener("keydown", function (ev) {
        if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
          ev.preventDefault();
          var nextIdx = (idx + (ev.key === "ArrowRight" ? 1 : -1) + tabBtns.length) % tabBtns.length;
          tabBtns[nextIdx].focus();
          tabBtns[nextIdx].click();
        }
      });
    });

    backdrop.addEventListener("keydown", function (ev) {
      if (modalEl) trapFocus(modalEl, ev);
      var rows = resultsEl.querySelectorAll(".sp-row");
      if (!rows.length) return;
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        state.selectedIdx = Math.min(rows.length - 1, state.selectedIdx + 1);
        updateSelection();
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        state.selectedIdx = Math.max(0, state.selectedIdx - 1);
        updateSelection();
      } else if (ev.key === "Enter" && document.activeElement === input && state.selectedIdx >= 0 && rows[state.selectedIdx]) {
        ev.preventDefault();
        rows[state.selectedIdx].click();
      }
    });
  }

  /* -------------------------------------------------------------------------
   * 4. 2D Evolving Ontology Explorer (Modal + Standalone /ontology/ Page)
   * ------------------------------------------------------------------------- */

  function mountOntologyExplorer(rootEl, opts) {
    var isModal = !!(opts && opts.isModal);
    var onClose = (opts && opts.onClose) || function () {};
    var currentDate = document.documentElement.getAttribute("data-edition-date") || "";

    var state = {
      tab: "concepts", // concepts | clusters | entities | matrix
      domain: "all",
      status: "all",
      filter: "",
      selectedId: null,
      dateFilter: null,
      matrixFull: false
    };

    var statsEl = rootEl.querySelector("[data-ox-stats]");
    var tabs = Array.prototype.slice.call(rootEl.querySelectorAll("[data-ox-tab]"));
    var domBar = rootEl.querySelector("[data-ox-domains]");
    var statusBar = rootEl.querySelector("[data-ox-statuses]");
    var filterInput = rootEl.querySelector("[data-ox-filter]");
    var bodyEl = rootEl.querySelector("[data-ox-body]");
    var masterEl = rootEl.querySelector("[data-ox-master]");
    var detailEl = rootEl.querySelector("[data-ox-detail]");

    function buildDomainBar(ont) {
      if (!domBar || domBar.childElementCount > 0) return;
      var allB = el("button", "sp-dom-pill", "All");
      allB.type = "button";
      allB.setAttribute("data-ox-dom", "all");
      allB.setAttribute("aria-pressed", "true");
      domBar.appendChild(allB);
      (ont.domains || []).forEach(function (d) {
        var b = el("button", "sp-dom-pill", d.short);
        b.type = "button";
        b.title = d.label + " (" + d.story_count + " stories)";
        b.setAttribute("data-ox-dom", d.id);
        b.setAttribute("aria-pressed", "false");
        domBar.appendChild(b);
      });
      domBar.addEventListener("click", function (ev) {
        var btn = ev.target && ev.target.closest ? ev.target.closest("[data-ox-dom]") : null;
        if (!btn) return;
        state.domain = btn.getAttribute("data-ox-dom") || "all";
        state.dateFilter = null;
        render();
      });
    }

    function syncStatusBarForTab() {
      if (!statusBar) return;
      var mode = state.tab === "clusters" ? "clusters" : (state.tab === "entities" ? "entities" : "concepts");
      if (statusBar.getAttribute("data-mode") === mode) {
        statusBar.querySelectorAll("[data-ox-st]").forEach(function (b) {
          b.setAttribute("aria-pressed", b.getAttribute("data-ox-st") === state.status ? "true" : "false");
        });
        return;
      }
      statusBar.setAttribute("data-mode", mode);
      var pairs = mode === "clusters"
        ? [["all", "All"], ["breaking", "Breaking"], ["active", "Active"], ["cooling", "Cooling"]]
        : (mode === "entities"
          ? [["all", "All"], ["lab", "Labs"], ["model", "Models"], ["tool", "Tools"], ["person", "People"]]
          : [["all", "All"], ["surging", "Surging"], ["emerging", "Emerging"], ["active", "Active"], ["cooling", "Cooling"]]);
      if (!pairs.some(function (p) { return p[0] === state.status; })) state.status = "all";
      var frag = document.createDocumentFragment();
      pairs.forEach(function (pair) {
        var b = el("button", "sp-dom-pill", pair[1]);
        b.type = "button";
        b.setAttribute("data-ox-st", pair[0]);
        b.setAttribute("aria-pressed", pair[0] === state.status ? "true" : "false");
        frag.appendChild(b);
      });
      statusBar.replaceChildren(frag);
    }

    if (statusBar) {
      statusBar.addEventListener("click", function (ev) {
        var btn = ev.target && ev.target.closest ? ev.target.closest("[data-ox-st]") : null;
        if (!btn) return;
        state.status = btn.getAttribute("data-ox-st") || "all";
        render();
      });
    }

    function syncFacetAria() {
      tabs.forEach(function (t) {
        t.setAttribute("aria-selected", t.getAttribute("data-ox-tab") === state.tab ? "true" : "false");
      });
      if (domBar) {
        domBar.querySelectorAll("[data-ox-dom]").forEach(function (b) {
          b.setAttribute("aria-pressed", b.getAttribute("data-ox-dom") === state.domain ? "true" : "false");
        });
      }
      syncStatusBarForTab();
    }

    function makeItemFeedCard(it) {
      var dc = domainColors(it.dom || it.p);
      var a = el("a", "sp-row");
      a.href = editionUrl(it.d, "item=" + encodeURIComponent(it.ip));
      a.style.setProperty("--row-accent", dc.bar);
      var top = el("div", "sp-row-top");
      var kBadge = it.k === "t" ? "#" + it.r + " Ranked" : (it.k === "r" ? "Radar" : "Ambient");
      var left = el("span", "sp-row-badges");
      left.appendChild(el("span", "sp-badge", it.d));
      left.appendChild(el("span", "sp-badge", kBadge));
      top.append(left, el("span", "sp-row-meta", "H" + it.h + (it.m ? " \u00b7 " + it.m : "")));
      a.append(top, el("div", "sp-row-hl", it.hl));
      if (it.w) a.appendChild(el("div", "sp-row-sub", it.w));
      a.addEventListener("click", function (ev) {
        if (isModal && currentDate && it.d === currentDate && overlayApi.openItemDrawer(it.ip)) {
          ev.preventDefault();
          onClose(false);
        }
      });
      return a;
    }

    function renderActivityStrip(ont, spark, barColor, onPickDate) {
      var buckets = (ont.timeline && ont.timeline.buckets) || [];
      if (!buckets.length || !spark || !spark.length) return el("div");
      var box = el("div", "ox-activity-box");
      var head = el("div", "ox-activity-head");
      head.appendChild(el("span", "", "TEMPORAL ACTIVITY (" + (ont.timeline.bucket_mode === "week" ? "WEEKLY" : "DAILY") + ")"));
      if (state.dateFilter) {
        var clr = el("button", "sp-clear-btn", "Filtered: " + state.dateFilter + " \u00d7");
        clr.type = "button";
        clr.addEventListener("click", function () {
          state.dateFilter = null;
          render();
        });
        head.appendChild(clr);
      } else {
        head.appendChild(el("span", "", "Click any bar to filter"));
      }
      box.appendChild(head);

      var mx = 1;
      spark.forEach(function (v) { if (v > mx) mx = v; });
      var bars = el("div", "ox-activity-bars");
      buckets.forEach(function (bLbl, idx) {
        var v = spark[idx] || 0;
        var btn = el("button", "ox-bar-btn" + (v === 0 ? " is-zero" : "") + (state.dateFilter === bLbl ? " is-selected" : ""));
        btn.type = "button";
        btn.disabled = v === 0;
        btn.title = bLbl + ": " + v + (v === 1 ? " story" : " stories");
        btn.setAttribute("aria-label", btn.title);
        var fill = el("span", "ox-bar-fill");
        fill.style.height = v > 0 ? Math.max(18, Math.round((v / mx) * 100)) + "%" : "2px";
        if (barColor && state.dateFilter !== bLbl) fill.style.background = barColor;
        btn.appendChild(fill);
        btn.addEventListener("click", function () {
          state.dateFilter = state.dateFilter === bLbl ? null : bLbl;
          onPickDate();
        });
        bars.appendChild(btn);
      });
      box.appendChild(bars);

      var axis = el("div", "ox-activity-axis");
      if (buckets.length === 1) {
        axis.appendChild(el("span", "", buckets[0]));
      } else if (buckets.length === 2) {
        axis.append(el("span", "", buckets[0]), el("span", "", buckets[1]));
      } else {
        axis.append(el("span", "", buckets[0]), el("span", "", buckets[Math.floor(buckets.length / 2)]), el("span", "", buckets[buckets.length - 1]));
      }
      box.appendChild(axis);
      return box;
    }

    function renderConceptDetail(ont, itemsDoc, c) {
      if (!c) {
        detailEl.replaceChildren(el("p", "page-deck", "Select a concept from the left list to explore its timeline, clusters, and signals."));
        return;
      }
      var dc = domainColors(c.domain);
      var domObj = dataCache.domainMap[c.domain] || { label: c.domain };
      var bucketMode = (ont.timeline && ont.timeline.bucket_mode) || "day";
      var frag = document.createDocumentFragment();

      var head = el("div", "ox-dossier-head");
      var kick = el("div", "ox-dossier-kicker");
      kick.appendChild(el("span", "", domObj.label.toUpperCase()));
      kick.appendChild(makeStatusPill(c.status));
      if (c.origin === "emergent") kick.appendChild(el("span", "st-pill st-evolved", "Auto-Evolved"));
      head.append(
        kick,
        el("h2", "ox-dossier-title", c.label),
        el("div", "ox-dossier-stats", c.story_count + " stories \u00b7 " + c.day_count + " editions \u00b7 " + c.first_seen + " \u2192 " + c.last_seen + " \u00b7 Peak H" + c.peak_heat + " \u00b7 Momentum " + c.momentum + "x")
      );
      frag.appendChild(head);

      frag.appendChild(renderActivityStrip(ont, c.spark, dc.bar, render));

      if (c.related_concepts && c.related_concepts.length) {
        frag.appendChild(el("div", "dr-section-lbl", "Related Concepts"));
        var cChips = el("div", "dr-chips");
        c.related_concepts.forEach(function (rcId) {
          var rc = dataCache.conceptMap[rcId];
          if (!rc) return;
          var rdc = domainColors(rc.domain);
          var btn = el("button", "ont-chip", rc.label);
          btn.type = "button";
          btn.style.setProperty("--chip-wash", rdc.wash);
          btn.style.setProperty("--chip-ink", rdc.ink);
          btn.style.setProperty("--chip-border", rdc.bar);
          btn.addEventListener("click", function () {
            state.tab = "concepts";
            state.selectedId = rc.id;
            state.dateFilter = null;
            render();
          });
          cChips.appendChild(btn);
        });
        frag.appendChild(cChips);
      }

      if (c.top_entities && c.top_entities.length) {
        frag.appendChild(el("div", "dr-section-lbl", "Key Entities"));
        var eChips = el("div", "dr-chips");
        c.top_entities.forEach(function (eid) {
          var ent = dataCache.entityMap[eid];
          if (!ent) return;
          var btn = el("button", "ont-chip is-entity", ent.name);
          btn.type = "button";
          btn.addEventListener("click", function () {
            state.tab = "entities";
            state.selectedId = ent.id;
            state.dateFilter = null;
            render();
          });
          eChips.appendChild(btn);
        });
        frag.appendChild(eChips);
      }

      var clList = (c.cluster_ids || []).map(function (id) { return dataCache.clusterMap[id]; }).filter(Boolean);
      if (clList.length) {
        frag.appendChild(el("div", "dr-section-lbl", "Multi-Day Story Clusters (" + clList.length + ")"));
        var clBox = el("div", "sp-list");
        clList.slice(0, 6).forEach(function (cl) {
          var btn = el("button", "sp-row");
          btn.type = "button";
          btn.style.setProperty("--row-accent", dc.bar);
          var top = el("div", "sp-row-top");
          var bgs = el("span", "sp-row-badges");
          bgs.append(el("span", "sp-badge is-cluster", cl.day_span + "d arc"), makeStatusPill(cl.status));
          top.append(bgs, el("span", "sp-row-meta", fmtDateSpan(cl.first_date, cl.last_date) + " \u00b7 H" + cl.peak_heat));
          btn.append(top, el("div", "sp-row-hl", cl.title));
          btn.addEventListener("click", function () {
            state.tab = "clusters";
            state.selectedId = cl.id;
            state.dateFilter = null;
            render();
          });
          clBox.appendChild(btn);
        });
        frag.appendChild(clBox);
      }

      var matching = (itemsDoc.items || []).filter(function (it) {
        if ((it._cIds || []).indexOf(c.id) === -1) return false;
        return matchesBucket(it.d, state.dateFilter, bucketMode);
      });
      frag.appendChild(el("div", "dr-section-lbl", "Signals (" + matching.length + ")" + (state.dateFilter ? " in " + state.dateFilter : "")));
      var feed = el("div", "sp-list");
      matching.slice(0, 35).forEach(function (it) { feed.appendChild(makeItemFeedCard(it)); });
      frag.appendChild(feed);

      detailEl.replaceChildren(frag);
    }

    function renderClusterDetail(cl) {
      if (!cl) {
        detailEl.replaceChildren(el("p", "page-deck", "Select a story cluster to inspect its chronological multi-day arc."));
        return;
      }
      var dc = domainColors(cl.domain);
      var domObj = dataCache.domainMap[cl.domain] || { label: cl.domain };
      var frag = document.createDocumentFragment();

      var head = el("div", "ox-dossier-head");
      var kick = el("div", "ox-dossier-kicker");
      kick.append(el("span", "", "STORY CLUSTER \u00b7 " + domObj.label.toUpperCase()), makeStatusPill(cl.status));
      head.append(
        kick,
        el("h2", "ox-dossier-title", cl.title),
        el("div", "ox-dossier-stats", cl.day_span + "-day span (" + cl.first_date + " \u2192 " + cl.last_date + ") \u00b7 " + cl.edition_dates.length + " editions \u00b7 " + cl.item_count + " signals \u00b7 Peak H" + cl.peak_heat)
      );
      frag.appendChild(head);

      if (cl.concepts && cl.concepts.length) {
        frag.appendChild(el("div", "dr-section-lbl", "Ontology Concepts"));
        var cChips = el("div", "dr-chips");
        cl.concepts.forEach(function (cid) {
          var c = dataCache.conceptMap[cid];
          if (!c) return;
          var cdc = domainColors(c.domain);
          var btn = el("button", "ont-chip", c.label);
          btn.type = "button";
          btn.style.setProperty("--chip-wash", cdc.wash);
          btn.style.setProperty("--chip-ink", cdc.ink);
          btn.style.setProperty("--chip-border", cdc.bar);
          btn.addEventListener("click", function () {
            state.tab = "concepts";
            state.selectedId = c.id;
            render();
          });
          cChips.appendChild(btn);
        });
        frag.appendChild(cChips);
      }

      if (cl.entities && cl.entities.length) {
        frag.appendChild(el("div", "dr-section-lbl", "Key Entities"));
        var eChips = el("div", "dr-chips");
        cl.entities.forEach(function (eid) {
          var ent = dataCache.entityMap[eid];
          if (!ent) return;
          var btn = el("button", "ont-chip is-entity", ent.name);
          btn.type = "button";
          btn.addEventListener("click", function () {
            state.tab = "entities";
            state.selectedId = ent.id;
            render();
          });
          eChips.appendChild(btn);
        });
        frag.appendChild(eChips);
      }

      frag.appendChild(el("div", "dr-section-lbl", "Chronological Arc Timeline"));
      var tl = el("div", "ox-timeline");
      (cl.timeline || []).forEach(function (node) {
        var card = el("div", "ox-tl-node");
        card.style.setProperty("--dom-bar", dc.bar);
        var top = el("div", "ox-tl-top");
        var kLbl = node.k === "t" ? "RANK #" + node.r : (node.k === "r" ? "RADAR" : "AMBIENT");
        top.append(el("strong", "", node.d), el("span", "", kLbl + " \u00b7 Heat " + node.h));
        card.append(top, el("div", "ox-tl-hl", node.hl));
        var acts = el("div", "ox-tl-actions");
        var jump = el("a", "ox-jump-link", "Open on Broadsheet \u2192");
        jump.href = editionUrl(node.d, "item=" + encodeURIComponent(node.ip));
        jump.addEventListener("click", function (ev) {
          if (isModal && currentDate && node.d === currentDate && overlayApi.openItemDrawer(node.ip)) {
            ev.preventDefault();
            onClose(false);
          }
        });
        acts.appendChild(jump);
        card.appendChild(acts);
        tl.appendChild(card);
      });
      frag.appendChild(tl);
      detailEl.replaceChildren(frag);
    }

    function renderEntityDetail(ont, itemsDoc, e) {
      if (!e) {
        detailEl.replaceChildren(el("p", "page-deck", "Select an entity to inspect its coverage across concepts and dates."));
        return;
      }
      var primaryDom = (e.domains && e.domains[0]) || "models";
      var dc = domainColors(primaryDom);
      var bucketMode = (ont.timeline && ont.timeline.bucket_mode) || "day";
      var frag = document.createDocumentFragment();

      var head = el("div", "ox-dossier-head");
      var kick = el("div", "ox-dossier-kicker");
      kick.appendChild(el("span", "sp-badge is-entity", e.type));
      if (e.origin === "emergent") kick.appendChild(el("span", "st-pill st-evolved", "Auto-Discovered"));
      head.append(
        kick,
        el("h2", "ox-dossier-title", e.name),
        el("div", "ox-dossier-stats", e.story_count + " stories \u00b7 " + e.day_count + " editions \u00b7 " + e.first_seen + " \u2192 " + e.last_seen + " \u00b7 Peak H" + e.peak_heat)
      );
      if (e.aliases && e.aliases.length) {
        head.appendChild(el("div", "mono-meta", "Tracked variants: " + e.aliases.join(" \u00b7 ")));
      }
      frag.appendChild(head);

      frag.appendChild(renderActivityStrip(ont, e.spark, dc.bar, render));

      if (e.concepts && e.concepts.length) {
        frag.appendChild(el("div", "dr-section-lbl", "Active In Concepts"));
        var chips = el("div", "dr-chips");
        e.concepts.forEach(function (cid) {
          var c = dataCache.conceptMap[cid];
          if (!c) return;
          var cdc = domainColors(c.domain);
          var btn = el("button", "ont-chip", c.label);
          btn.type = "button";
          btn.style.setProperty("--chip-wash", cdc.wash);
          btn.style.setProperty("--chip-ink", cdc.ink);
          btn.style.setProperty("--chip-border", cdc.bar);
          btn.addEventListener("click", function () {
            state.tab = "concepts";
            state.selectedId = c.id;
            state.dateFilter = null;
            render();
          });
          chips.appendChild(btn);
        });
        frag.appendChild(chips);
      }

      var matching = (itemsDoc.items || []).filter(function (it) {
        if ((it._eIds || []).indexOf(e.id) === -1) return false;
        return matchesBucket(it.d, state.dateFilter, bucketMode);
      });
      frag.appendChild(el("div", "dr-section-lbl", "Signals (" + matching.length + ")" + (state.dateFilter ? " in " + state.dateFilter : "")));
      var feed = el("div", "sp-list");
      matching.slice(0, 35).forEach(function (it) { feed.appendChild(makeItemFeedCard(it)); });
      frag.appendChild(feed);

      detailEl.replaceChildren(frag);
    }

    function renderMatrix(ont) {
      var buckets = (ont.timeline && ont.timeline.buckets) || [];
      var bucketMode = (ont.timeline && ont.timeline.bucket_mode) || "day";
      var concepts = (ont.concepts || []).filter(function (c) {
        if (state.domain !== "all" && c.domain !== state.domain) return false;
        if (state.status !== "all" && c.status !== state.status) return false;
        if (state.filter && fold(c.label).indexOf(fold(state.filter)) === -1) return false;
        return true;
      }).slice(0, 24);

      var sliceStart = state.matrixFull ? 0 : Math.max(0, buckets.length - 18);
      var shownBuckets = buckets.slice(sliceStart);

      var wrap = el("div", "ox-matrix-wrap");
      var topBar = el("div", "ox-matrix-bar");
      topBar.appendChild(el("span", "mono-meta", "2D Ontology Evolution Matrix \u2014 click any cell to inspect signals."));
      if (buckets.length > 18) {
        var rngWrap = el("div", "ox-facet-group");
        var b18 = el("button", "sp-dom-pill", "Last 18");
        b18.type = "button";
        b18.setAttribute("aria-pressed", !state.matrixFull ? "true" : "false");
        b18.addEventListener("click", function () { state.matrixFull = false; render(); });
        var bAll = el("button", "sp-dom-pill", "All " + buckets.length);
        bAll.type = "button";
        bAll.setAttribute("aria-pressed", state.matrixFull ? "true" : "false");
        bAll.addEventListener("click", function () { state.matrixFull = true; render(); });
        rngWrap.append(b18, bAll);
        topBar.appendChild(rngWrap);
      }
      wrap.appendChild(topBar);

      var table = el("table", "ox-matrix-table");
      var thead = document.createElement("thead");

      // Grouped month super-headers when in daily mode (clean NOV / DEC over 2-digit days!)
      if (bucketMode === "day" && shownBuckets.length) {
        var mRow = el("tr", "ox-m-months");
        mRow.appendChild(el("th", "ox-m-lbl", ""));
        var groups = [];
        shownBuckets.forEach(function (b) {
          var ym = b.slice(0, 7);
          if (!groups.length || groups[groups.length - 1].ym !== ym) {
            var mIdx = parseInt(b.slice(5, 7), 10) - 1;
            groups.push({ ym: ym, lbl: (MONTH_SHORT[mIdx] || ym).toUpperCase() + " " + b.slice(0, 4), span: 1 });
          } else {
            groups[groups.length - 1].span++;
          }
        });
        groups.forEach(function (g) {
          var th = el("th", "", g.lbl);
          th.colSpan = g.span;
          mRow.appendChild(th);
        });
        mRow.appendChild(el("th", "ox-m-tot", ""));
        thead.appendChild(mRow);
      }

      var hrow = document.createElement("tr");
      hrow.appendChild(el("th", "ox-m-lbl", "Ontology Concept"));
      shownBuckets.forEach(function (b) {
        var lbl = bucketMode === "day" && b.length === 10 ? b.slice(8, 10) : b.replace(/^\d{4}-/, "");
        hrow.appendChild(el("th", "", lbl));
      });
      var totLbl = (!state.matrixFull && buckets.length > 18) ? (shownBuckets.length + (bucketMode === "day" ? "d" : "w")) : "Total";
      hrow.appendChild(el("th", "ox-m-tot", totLbl));
      thead.appendChild(hrow);
      table.appendChild(thead);

      var tbody = document.createElement("tbody");
      concepts.forEach(function (c) {
        var dc = domainColors(c.domain);
        var tr = document.createElement("tr");
        var tdLbl = el("td", "ox-m-lbl");
        var lblBtn = el("button", "ox-jump-link", c.label);
        lblBtn.type = "button";
        lblBtn.style.background = "none";
        lblBtn.style.border = "0";
        lblBtn.style.padding = "0";
        lblBtn.style.cursor = "pointer";
        lblBtn.style.color = dc.ink;
        lblBtn.addEventListener("click", function () {
          state.tab = "concepts";
          state.selectedId = c.id;
          state.dateFilter = null;
          render();
        });
        tdLbl.appendChild(lblBtn);
        tr.appendChild(tdLbl);

        var sp = (c.spark || []).slice(sliceStart);
        var rowSum = 0;
        shownBuckets.forEach(function (bLbl, idx) {
          var v = sp[idx] || 0;
          rowSum += v;
          var td = document.createElement("td");
          var cell = el("button", "ox-matrix-cell", v > 0 ? String(v) : "");
          cell.type = "button";
          cell.disabled = v === 0;
          if (v > 0) {
            cell.style.background = v >= 3 ? dc.bar : (v === 2 ? dc.wash : "#F2ECE0");
            cell.style.color = v >= 3 ? "#FFFDF9" : dc.ink;
            cell.title = c.label + " (" + bLbl + "): " + v + " stories";
            cell.setAttribute("aria-label", cell.title);
            cell.addEventListener("click", function () {
              state.tab = "concepts";
              state.selectedId = c.id;
              state.dateFilter = bLbl;
              render();
            });
          }
          td.appendChild(cell);
          tr.appendChild(td);
        });
        tr.appendChild(el("td", "ox-m-tot", String(rowSum)));
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      wrap.appendChild(table);
      detailEl.replaceChildren(wrap);
    }

    function render() {
      var ont = dataCache.ontology;
      var itemsDoc = dataCache.items;
      if (!ont || !itemsDoc) return;
      var wasMasterFocused = masterEl && masterEl.contains(document.activeElement);

      buildDomainBar(ont);
      syncFacetAria();

      if (statsEl) {
        var cnt = ont.counts || {};
        statsEl.textContent = (cnt.domains || 0) + " domains \u00b7 " + (cnt.concepts || 0) + " concepts (" + (cnt.emergent_concepts || 0) + " auto-evolved) \u00b7 " + (cnt.clusters || 0) + " clusters \u00b7 " + (cnt.editions || 0) + " editions";
      }

      if (state.tab === "matrix") {
        bodyEl.classList.add("is-matrix");
        masterEl.hidden = true;
        renderMatrix(ont);
        return;
      }

      bodyEl.classList.remove("is-matrix");
      masterEl.hidden = false;
      var q = fold(state.filter.trim());

      if (state.tab === "concepts") {
        var list = (ont.concepts || []).filter(function (c) {
          if (state.domain !== "all" && c.domain !== state.domain) return false;
          if (state.status !== "all" && c.status !== state.status) return false;
          if (q && fold(c.label + " " + (c.keywords || []).join(" ")).indexOf(q) === -1) return false;
          return true;
        });
        if (!state.selectedId || !list.some(function (x) { return x.id === state.selectedId; })) {
          state.selectedId = list[0] ? list[0].id : null;
        }
        var mFrag = document.createDocumentFragment();
        (ont.domains || []).forEach(function (dom) {
          var domConcepts = list.filter(function (c) { return c.domain === dom.id; });
          if (!domConcepts.length) return;
          var gh = el("div", "ox-group-head");
          gh.style.setProperty("--dom-bar", dom.colors.bar);
          gh.style.setProperty("--dom-ink", dom.colors.ink);
          gh.append(el("span", "", dom.label), el("span", "", String(domConcepts.length)));
          mFrag.appendChild(gh);
          domConcepts.forEach(function (c) {
            var isSel = c.id === state.selectedId;
            var btn = el("button", "ox-item-btn" + (isSel ? " is-active" : ""));
            btn.type = "button";
            btn.setAttribute("data-ox-id", c.id);
            if (isSel) btn.setAttribute("aria-current", "true");
            btn.style.setProperty("--dom-bar", dom.colors.bar);
            var top = el("div", "ox-item-top");
            var nameWrap = el("span", "ox-item-name", c.label);
            if (c.origin === "emergent") nameWrap.appendChild(el("span", "ox-evolved-tag", "Evolved"));
            top.append(nameWrap, makeStatusPill(c.status));
            var bot = el("div", "ox-item-bot");
            bot.append(
              el("span", "", c.story_count + " stories \u00b7 " + c.day_count + "d"),
              makeSparkBars(c.spark, dom.colors.bar)
            );
            btn.append(top, bot);
            btn.addEventListener("click", function () {
              state.selectedId = c.id;
              state.dateFilter = null;
              render();
            });
            mFrag.appendChild(btn);
          });
        });
        if (!list.length) mFrag.appendChild(el("p", "mono-meta", "No concepts match current filters."));
        masterEl.replaceChildren(mFrag);
        renderConceptDetail(ont, itemsDoc, dataCache.conceptMap[state.selectedId] || null);
      } else if (state.tab === "clusters") {
        var clList = (ont.clusters || []).filter(function (cl) {
          if (state.domain !== "all" && cl.domain !== state.domain) return false;
          if (state.status !== "all" && cl.status !== state.status) return false;
          if (q && fold(cl.title + " " + cl.summary).indexOf(q) === -1) return false;
          return true;
        });
        if (!state.selectedId || !clList.some(function (x) { return x.id === state.selectedId; })) {
          state.selectedId = clList[0] ? clList[0].id : null;
        }
        var clFrag = document.createDocumentFragment();
        clList.forEach(function (cl) {
          var dc = domainColors(cl.domain);
          var isSel = cl.id === state.selectedId;
          var btn = el("button", "ox-item-btn" + (isSel ? " is-active" : ""));
          btn.type = "button";
          btn.setAttribute("data-ox-id", cl.id);
          if (isSel) btn.setAttribute("aria-current", "true");
          btn.style.setProperty("--dom-bar", dc.bar);
          var top = el("div", "ox-item-top");
          top.append(el("span", "ox-item-name", cl.title), makeStatusPill(cl.status));
          var bot = el("div", "ox-item-bot");
          bot.append(
            el("span", "", cl.day_span + "d \u00b7 " + cl.item_count + " signals"),
            el("span", "", fmtDateSpan(cl.first_date, cl.last_date))
          );
          btn.append(top, bot);
          btn.addEventListener("click", function () {
            state.selectedId = cl.id;
            render();
          });
          clFrag.appendChild(btn);
        });
        if (!clList.length) clFrag.appendChild(el("p", "mono-meta", "No story clusters match current filters."));
        masterEl.replaceChildren(clFrag);
        renderClusterDetail(dataCache.clusterMap[state.selectedId] || null);
      } else if (state.tab === "entities") {
        var eList = (ont.entities || []).filter(function (e) {
          if (state.domain !== "all" && (e.domains || []).indexOf(state.domain) === -1) return false;
          if (state.status !== "all" && e.type !== state.status) return false;
          if (q && fold(e.name + " " + (e.aliases || []).join(" ") + " " + e.type).indexOf(q) === -1) return false;
          return true;
        });
        if (!state.selectedId || !eList.some(function (x) { return x.id === state.selectedId; })) {
          state.selectedId = eList[0] ? eList[0].id : null;
        }
        var eFrag = document.createDocumentFragment();
        eList.slice(0, 80).forEach(function (e) {
          var dc = domainColors((e.domains && e.domains[0]) || "models");
          var isSel = e.id === state.selectedId;
          var btn = el("button", "ox-item-btn" + (isSel ? " is-active" : ""));
          btn.type = "button";
          btn.setAttribute("data-ox-id", e.id);
          if (isSel) btn.setAttribute("aria-current", "true");
          btn.style.setProperty("--dom-bar", dc.bar);
          var top = el("div", "ox-item-top");
          top.append(el("span", "ox-item-name", e.name), el("span", "sp-badge is-entity", e.type));
          var bot = el("div", "ox-item-bot");
          bot.append(el("span", "", e.story_count + " stories \u00b7 " + e.day_count + "d"), makeSparkBars(e.spark, dc.bar));
          btn.append(top, bot);
          btn.addEventListener("click", function () {
            state.selectedId = e.id;
            state.dateFilter = null;
            render();
          });
          eFrag.appendChild(btn);
        });
        if (!eList.length) eFrag.appendChild(el("p", "mono-meta", "No entities match current filters."));
        masterEl.replaceChildren(eFrag);
        renderEntityDetail(ont, itemsDoc, dataCache.entityMap[state.selectedId] || null);
      }

      if (wasMasterFocused && state.selectedId) {
        var masterBtns = masterEl.querySelectorAll("[data-ox-id]");
        for (var i = 0; i < masterBtns.length; i++) {
          if (masterBtns[i].getAttribute("data-ox-id") === state.selectedId) {
            masterBtns[i].focus();
            break;
          }
        }
      }
    }

    tabs.forEach(function (t, idx) {
      t.addEventListener("click", function () {
        state.tab = t.getAttribute("data-ox-tab") || "concepts";
        state.selectedId = null;
        state.dateFilter = null;
        state.status = "all";
        render();
      });
      t.addEventListener("keydown", function (ev) {
        if (ev.key === "ArrowRight") {
          ev.preventDefault();
          tabs[(idx + 1) % tabs.length].focus();
          tabs[(idx + 1) % tabs.length].click();
        } else if (ev.key === "ArrowLeft") {
          ev.preventDefault();
          tabs[(idx - 1 + tabs.length) % tabs.length].focus();
          tabs[(idx - 1 + tabs.length) % tabs.length].click();
        }
      });
    });

    if (filterInput) {
      var oxTimer = 0;
      filterInput.addEventListener("input", function () {
        state.filter = filterInput.value;
        clearTimeout(oxTimer);
        oxTimer = setTimeout(render, 60);
      });
    }

    return {
      openWith: function (cfg) {
        if (cfg) {
          if (cfg.tab) state.tab = cfg.tab;
          if (cfg.conceptId) { state.tab = "concepts"; state.selectedId = cfg.conceptId; state.domain = "all"; state.status = "all"; }
          if (cfg.clusterId) { state.tab = "clusters"; state.selectedId = cfg.clusterId; state.domain = "all"; state.status = "all"; }
          if (cfg.entityId) { state.tab = "entities"; state.selectedId = cfg.entityId; state.domain = "all"; state.status = "all"; }
          state.dateFilter = null;
        }
        loadAllData().then(render).catch(function () {
          detailEl.replaceChildren(el("p", "page-deck", "Ontology data could not be loaded."));
        });
      }
    };
  }

  function initOntologyModalAndStandalone() {
    var modalBackdrop = document.getElementById("ox-backdrop");
    var modalBox = modalBackdrop ? modalBackdrop.querySelector(".ox-modal") : null;
    var modalClose = document.getElementById("ox-close");
    var triggers = Array.prototype.slice.call(document.querySelectorAll("[data-open-ontology]"));
    var lastFocus = null;
    var modalCtrl = null;

    function isVisibleFocusable(node) {
      if (!node || !document.body.contains(node) || typeof node.focus !== "function") return false;
      if (node === document.body || node.hidden || node.disabled) return false;
      if (node.closest && node.closest("[hidden], [inert], [aria-hidden='true']")) return false;
      return node.offsetParent !== null;
    }

    function closeModal(restoreFocus) {
      if (!modalBackdrop || modalBackdrop.hidden) return;
      modalBackdrop.hidden = true;
      if (restoreFocus !== false) {
        var target = isVisibleFocusable(lastFocus)
          ? lastFocus
          : (document.getElementById("ontology-trigger") || document.getElementById("main-content"));
        if (target && typeof target.focus === "function") target.focus();
      }
      lastFocus = null;
    }

    overlayApi.closeOntology = closeModal;

    if (modalBackdrop) {
      modalCtrl = mountOntologyExplorer(modalBackdrop, { isModal: true, onClose: closeModal });
      if (modalClose) modalClose.addEventListener("click", function () { closeModal(true); });
      modalBackdrop.addEventListener("click", function (ev) {
        if (ev.target === modalBackdrop) closeModal(true);
      });
      modalBackdrop.addEventListener("keydown", function (ev) {
        if (modalBox) trapFocus(modalBox, ev);
      });

      overlayApi.openOntology = function (cfg) {
        var prevActive = document.activeElement;
        overlayApi.closeAllPopovers(false);
        overlayApi.closeDrawer(false);
        overlayApi.closeSearch(false);
        lastFocus = isVisibleFocusable(prevActive)
          ? prevActive
          : (document.getElementById("ontology-trigger") || document.getElementById("main-content"));
        modalBackdrop.hidden = false;
        modalCtrl.openWith(cfg || {});
        var filterEl = modalBox ? modalBox.querySelector("[data-ox-filter]") : null;
        if (filterEl) filterEl.focus();
        else if (modalClose) modalClose.focus();
      };

      triggers.forEach(function (btn) {
        btn.addEventListener("click", function () { overlayApi.openOntology({}); });
        btn.addEventListener("mouseenter", function () { loadAllData().catch(function () {}); });
      });
    }

    var standalone = document.getElementById("ox-standalone");
    if (standalone) {
      var ctrl = mountOntologyExplorer(standalone, { isModal: false });
      var params = new URLSearchParams(window.location.search);
      ctrl.openWith({
        tab: params.get("tab") || undefined,
        conceptId: params.get("concept") || undefined,
        clusterId: params.get("cluster") || undefined,
        entityId: params.get("entity") || undefined
      });
    }
  }

  /* -------------------------------------------------------------------------
   * 5. Archive Page App (/archive/index.html) & Pulse Sparkline Readout
   * ------------------------------------------------------------------------- */

  function initArchivePage() {
    var app = document.querySelector("[data-archive-app]");
    if (!app) return;
    var searchInput = document.getElementById("archive-search");
    var sortSelect = document.getElementById("archive-sort");
    var resetBtn = document.getElementById("archive-reset");
    var resultsEl = document.getElementById("archive-results");
    var statusEl = document.getElementById("archive-status");
    var pillarBtns = Array.prototype.slice.call(app.querySelectorAll("[data-archive-pillar]"));
    var bandBtns = Array.prototype.slice.call(app.querySelectorAll("[data-archive-band]"));
    var indexUrl = resolveRoot("archive/search-index.json");

    var state = { q: "", pillar: "all", band: "all", sort: "newest" };
    var params = new URLSearchParams(window.location.search);
    if (params.get("q")) state.q = params.get("q");
    if (params.get("pillar")) state.pillar = params.get("pillar");
    if (params.get("band")) state.band = params.get("band");
    if (params.get("sort")) state.sort = params.get("sort");
    if (searchInput) searchInput.value = state.q;
    if (sortSelect) sortSelect.value = state.sort;

    var editionsData = null;

    function syncControls() {
      pillarBtns.forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-archive-pillar") === state.pillar ? "true" : "false"); });
      bandBtns.forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-archive-band") === state.band ? "true" : "false"); });
    }

    function makeCard(item) {
      var card = el("article", "archive-card");
      var head = el("div");
      var top = el("div", "kicker-row");
      top.appendChild(el("span", "mono-meta", item.date + " \u00b7 Ed. #" + String(item.edition_number).padStart(3, "0")));
      var pill = el("span", "pill", "Pulse " + item.pulse_index + " \u00b7 " + item.pulse_band);
      pill.style.background = item.pulse_band === "SEISMIC" ? "#F5E2E4" : "#F2ECE0";
      pill.style.color = item.pulse_band === "SEISMIC" ? "#9E1F28" : "#181715";
      top.appendChild(pill);
      var title = el("h2", "archive-card-title");
      var a = el("a", "", item.headline || item.date);
      a.href = resolveRoot(item.path);
      title.appendChild(a);
      head.append(top, title, el("p", "card-tagline", item.why_it_matters || item.tagline || ""));

      var thumbLink = el("a", "thumb-trigger");
      thumbLink.href = resolveRoot(item.path);
      var img = document.createElement("img");
      img.src = resolveRoot(item.thumb_edition);
      img.alt = "Broadsheet preview for " + item.date;
      img.loading = "lazy";
      img.width = 480;
      img.height = 270;
      thumbLink.appendChild(img);

      var actions = el("div", "graphic-card-actions");
      var openA = el("a", "inline-action-link", "Open Interactive Edition \u2192");
      openA.href = resolveRoot(item.path);
      actions.appendChild(openA);
      card.append(head, thumbLink, actions);
      return card;
    }

    function render() {
      syncControls();
      if (!editionsData) return;
      var q = fold(state.q.trim());
      var filtered = editionsData.filter(function (item) {
        if (state.pillar !== "all" && (item.pillars || []).indexOf(state.pillar) === -1) return false;
        if (state.band !== "all" && item.pulse_band !== state.band) return false;
        if (!q) return true;
        var hay = [item.date, "ed " + item.edition_number, item.headline, item.why_it_matters, item.tagline, item.mood_label];
        (item.trends || []).forEach(function (t) { hay.push(t.headline, t.why_it_matters, t.key_metric); });
        (item.radar_titles || []).forEach(function (rt) { hay.push(rt); });
        return fold(hay.join(" ")).indexOf(q) !== -1;
      });
      filtered.sort(function (a, b) {
        if (state.sort === "oldest") return a.date.localeCompare(b.date);
        if (state.sort === "pulse-desc") return (b.pulse_index - a.pulse_index) || b.date.localeCompare(a.date);
        if (state.sort === "pulse-asc") return (a.pulse_index - b.pulse_index) || b.date.localeCompare(a.date);
        return b.date.localeCompare(a.date);
      });
      if (resultsEl) {
        if (!filtered.length) {
          resultsEl.replaceChildren(el("p", "page-deck", "No archived editions match the selected filters."));
        } else {
          var frag = document.createDocumentFragment();
          filtered.forEach(function (it) { frag.appendChild(makeCard(it)); });
          resultsEl.replaceChildren(frag);
        }
      }
      if (statusEl) statusEl.textContent = "Showing " + filtered.length + " of " + editionsData.length + " editions";
    }

    if (searchInput) searchInput.addEventListener("input", function () { state.q = searchInput.value; render(); });
    if (sortSelect) sortSelect.addEventListener("change", function () { state.sort = sortSelect.value; render(); });
    pillarBtns.forEach(function (b) { b.addEventListener("click", function () { state.pillar = b.getAttribute("data-archive-pillar") || "all"; render(); }); });
    bandBtns.forEach(function (b) { b.addEventListener("click", function () { state.band = b.getAttribute("data-archive-band") || "all"; render(); }); });
    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        state = { q: "", pillar: "all", band: "all", sort: "newest" };
        if (searchInput) searchInput.value = "";
        if (sortSelect) sortSelect.value = "newest";
        render();
      });
    }

    fetch(indexUrl)
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (doc) { editionsData = doc.editions || []; render(); })
      .catch(function () { syncControls(); });
  }

  function initPulseCharts() {
    document.querySelectorAll("[data-pulse-chart]").forEach(function (chart) {
      var readout = chart.querySelector("[data-pulse-readout]");
      if (!readout) return;
      chart.querySelectorAll("[data-pulse-point]").forEach(function (pt) {
        function show() {
          readout.replaceChildren(
            el("strong", "", "Ed. #" + pt.getAttribute("data-ed") + " \u00b7 " + pt.getAttribute("data-date") + " \u00b7 Pulse " + pt.getAttribute("data-pulse") + "/100 (" + pt.getAttribute("data-band") + ")"),
            el("span", "", " \u00b7 " + pt.getAttribute("data-mood") + " \u2014 " + pt.getAttribute("data-headline"))
          );
        }
        pt.addEventListener("mouseenter", show);
        pt.addEventListener("focus", show);
      });
    });
  }

  /* -------------------------------------------------------------------------
   * 6. Centralized Top-Layer Escape, Global Shortcuts & URL Deep-Links
   * ------------------------------------------------------------------------- */

  function initGlobalShortcutsAndDeepLinks() {
    document.addEventListener("keydown", function (ev) {
      var key = ev.key;

      // Cmd+K / Ctrl+K always opens Search cleanly
      if ((ev.metaKey || ev.ctrlKey) && key.toLowerCase() === "k") {
        ev.preventDefault();
        overlayApi.openSearch();
        return;
      }

      var oxOpen = document.getElementById("ox-backdrop") && !document.getElementById("ox-backdrop").hidden;
      var spOpen = document.getElementById("sp-backdrop") && !document.getElementById("sp-backdrop").hidden;
      var drOpen = document.getElementById("dr-panel") && document.getElementById("dr-panel").classList.contains("open");
      var dpOpen = document.getElementById("dp-popover") && !document.getElementById("dp-popover").hidden;
      var moreOpen = document.getElementById("more-menu") && !document.getElementById("more-menu").hidden;
      var zoomOpen = document.body.classList.contains("poster-zoom-mode");

      // Strict top-layer Escape priority — works regardless of where focus sits
      if (key === "Escape") {
        if (oxOpen) { ev.preventDefault(); overlayApi.closeOntology(true); return; }
        if (spOpen) { ev.preventDefault(); overlayApi.closeSearch(true); return; }
        if (drOpen) { ev.preventDefault(); overlayApi.closeDrawer(true); return; }
        if (dpOpen || moreOpen) { ev.preventDefault(); overlayApi.closeAllPopovers(true); return; }
        if (zoomOpen) { ev.preventDefault(); overlayApi.exitZoomMode(); return; }
        return;
      }

      if (isEditableTarget(ev.target)) return;
      if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
      if (oxOpen || spOpen || drOpen) return;

      var low = key.toLowerCase();
      if (key === "/") {
        ev.preventDefault();
        overlayApi.openSearch();
      } else if (low === "t" || low === "o") {
        ev.preventDefault();
        var standaloneOx = document.getElementById("ox-standalone");
        if (standaloneOx) {
          var stFilter = standaloneOx.querySelector("[data-ox-filter]");
          if (stFilter) stFilter.focus();
        } else {
          overlayApi.openOntology({});
        }
      } else if (low === "d" || low === "c") {
        ev.preventDefault();
        overlayApi.openDateJump();
      } else if (key === "ArrowLeft") {
        var prevA = document.querySelector('a[data-pager="prev"]');
        if (prevA && prevA.href) window.location.href = prevA.href;
      } else if (key === "ArrowRight") {
        var nextA = document.querySelector('a[data-pager="next"]');
        if (nextA && nextA.href) window.location.href = nextA.href;
      }
    });

    // URL query / hash deep-linking
    var params = new URLSearchParams(window.location.search);
    var itemParam = params.get("item");
    if (!itemParam && window.location.hash) {
      var h = window.location.hash.slice(1);
      if (h.indexOf("trend-") === 0) itemParam = "trend:" + h.slice(6);
      else if (h.indexOf("radar-") === 0) itemParam = "radar:" + h.slice(6);
      else if (h.indexOf("ambient-") === 0) itemParam = "ambient:" + h.slice(8);
    }
    if (itemParam) {
      overlayApi.openItemDrawer(itemParam);
    } else if (params.get("q") && !document.querySelector("[data-archive-app]")) {
      overlayApi.openSearch(params.get("q"));
    } else if ((params.get("concept") || params.get("cluster") || params.get("entity")) && !document.getElementById("ox-standalone")) {
      overlayApi.openOntology({
        conceptId: params.get("concept") || undefined,
        clusterId: params.get("cluster") || undefined,
        entityId: params.get("entity") || undefined
      });
    }
  }

  initCopyAndLightbox();
  initBroadsheetViewer();
  initDateJumpAndMoreMenu();
  initSearchPalette();
  initOntologyModalAndStandalone();
  initArchivePage();
  initPulseCharts();
  initGlobalShortcutsAndDeepLinks();
})();
