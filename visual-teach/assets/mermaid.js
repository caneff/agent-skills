/* Opt-in mermaid bridge. Prefers the vendored mermaid.min.js sitting beside
   this file so diagrams render offline over file://; the CDN is only a fallback
   if that local copy fails to load. Include this in lessons that use computed
   graphs (sequence, state, ER); prefer the CSS diagram vocabulary otherwise. */
(function (root, factory) {
  "use strict";
  if (typeof module !== "undefined" && module.exports) {
    module.exports = factory();
  } else {
    root.vtMermaid = factory();
    if (typeof document !== "undefined") {
      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", function () {
          root.vtMermaid.init();
        });
      } else {
        root.vtMermaid.init();
      }
    }
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var CDN = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js";

  // Captured now: document.currentScript is null once we're inside init on
  // DOMContentLoaded. The vendored mermaid.min.js sits beside this script.
  var SELF =
    (typeof document !== "undefined" &&
      document.currentScript &&
      document.currentScript.src) ||
    "";

  function siblingMin(self) {
    return self ? self.replace(/[^/]*$/, "mermaid.min.js") : "";
  }

  // Use mermaid's native 'base'/'dark' themes rather than hand-mapping vt-*
  // tokens onto 'base' — that produced a monochromatic look and white-on-white
  // state-node labels.
  function darkTheme(labelBg) {
    // dark theme ignores primaryColor for node fills, so set mainBkg/secondary/
    // tertiary too. One light-grey token (tx) pins every text element: mermaid
    // pulls node text, titles, edge/transition labels, sequence actors/messages,
    // and class members from separate vars; left unset they fall back to the
    // dark theme's mix of white + grey.
    var tx = "#e6e9ef";
    return {
      startOnLoad: false,
      theme: "dark",
      themeVariables: {
        darkMode: true,
        primaryColor: "#1e3a5f",
        mainBkg: "#1e3a5f",
        secondaryColor: "#1e3a5f",
        tertiaryColor: "#1e3a5f",
        // ER attribute rows: neutral grey (blue header only), mirroring light's
        // blue-header / white-rows. Same odd+even = no stripe.
        rowOdd: "#2b313b",
        rowEven: "#2b313b",
        primaryTextColor: tx,
        secondaryTextColor: tx,
        tertiaryTextColor: tx,
        textColor: tx,
        nodeTextColor: tx,
        titleColor: tx,
        classText: tx,
        actorTextColor: tx,
        signalTextColor: tx,
        labelTextColor: tx,
        loopTextColor: tx,
        edgeLabelBackground: labelBg,
      },
    };
  }

  function lightTheme(labelBg) {
    return {
      startOnLoad: false,
      theme: "base",
      themeVariables: { primaryColor: "#dbe9ff", edgeLabelBackground: labelBg },
    };
  }

  // Match mermaid's edge-label boxes to the card the diagram sits on.
  function bgBehind(node, gcs) {
    gcs =
      gcs ||
      (typeof window !== "undefined"
        ? window.getComputedStyle.bind(window)
        : null);
    if (!gcs || !node) return null;
    for (var el = node; el; el = el.parentElement) {
      var c = gcs(el).backgroundColor;
      if (c && c !== "transparent" && c !== "rgba(0, 0, 0, 0)") return toRgb(c);
    }
    return null;
  }

  function clamp01(x) {
    return x < 0 ? 0 : x > 1 ? 1 : x;
  }

  function parseUnit(tok, pctScale) {
    if (!tok) return NaN;
    if (tok === "none") return 0;
    var pct = tok.endsWith("%");
    var raw = pct ? tok.slice(0, -1) : tok;
    if (!raw) return NaN;
    var n = Number(raw);
    if (!Number.isFinite(n)) return NaN;
    return pct ? (n / 100) * pctScale : n;
  }

  function parseAngleRad(tok) {
    if (!tok) return NaN;
    if (tok === "none") return 0;
    var m = /^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(deg|rad|grad|turn)?$/i.exec(
      tok
    );
    if (!m) return NaN;
    var n = Number(m[1]);
    var unit = (m[2] || "deg").toLowerCase();
    if (unit === "rad") return n;
    if (unit === "grad") return (n * Math.PI) / 200;
    if (unit === "turn") return n * 2 * Math.PI;
    return (n * Math.PI) / 180;
  }

  function srgbEncode(x) {
    var c = clamp01(x);
    return c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055;
  }

  function formatRgb(r, g, b, alpha) {
    var R = Math.round(clamp01(r) * 255);
    var G = Math.round(clamp01(g) * 255);
    var B = Math.round(clamp01(b) * 255);
    if (alpha >= 1) return "rgb(" + R + "," + G + "," + B + ")";
    return "rgba(" + R + "," + G + "," + B + "," + clamp01(alpha) + ")";
  }

  // Normalize CSS Color 4 color(srgb ...), oklab(...), and oklch(...) strings
  // to plain rgb()/rgba() in pure JS — mermaid's color lib throws on them, and
  // a canvas getImageData readback stalls headless Chromium (~30s) on WSL.
  function toRgb(c) {
    if (typeof c !== "string") return null;
    var s = c.trim();
    var m = /^(color|oklab|oklch)\(([^)]+)\)$/i.exec(s);
    if (!m) return s;
    var fn = m[1].toLowerCase();
    var parts = m[2].split("/");
    if (parts.length > 2) return null;
    var alpha = parts.length === 2 ? parseUnit(parts[1].trim(), 1) : 1;
    if (!Number.isFinite(alpha)) return null;
    var args = parts[0].trim().split(/\s+/);
    if (fn === "color") {
      if (args.length !== 4 || args[0].toLowerCase() !== "srgb") return null;
      var sr = parseUnit(args[1], 1);
      var sg = parseUnit(args[2], 1);
      var sb = parseUnit(args[3], 1);
      if (!Number.isFinite(sr) || !Number.isFinite(sg) || !Number.isFinite(sb)) {
        return null;
      }
      return formatRgb(sr, sg, sb, alpha);
    }
    if (args.length !== 3) return null;
    var L = parseUnit(args[0], 1);
    var a, b;
    if (fn === "oklab") {
      a = parseUnit(args[1], 0.4);
      b = parseUnit(args[2], 0.4);
    } else {
      var C = parseUnit(args[1], 0.4);
      var H = parseAngleRad(args[2]);
      a = C * Math.cos(H);
      b = C * Math.sin(H);
    }
    if (!Number.isFinite(L) || !Number.isFinite(a) || !Number.isFinite(b)) {
      return null;
    }
    var l_ = L + 0.3963377774 * a + 0.2158037573 * b;
    var m_ = L - 0.1055613458 * a - 0.0638541728 * b;
    var s_ = L - 0.0894841775 * a - 1.2914855480 * b;
    var l = l_ * l_ * l_;
    var mv = m_ * m_ * m_;
    var sv = s_ * s_ * s_;
    var lr = +4.0767416621 * l - 3.3077115913 * mv + 0.2309699292 * sv;
    var lg = -1.2684380046 * l + 2.6097574011 * mv - 0.3413193965 * sv;
    var lb = -0.0041960863 * l - 0.7034186147 * mv + 1.7076147010 * sv;
    return formatRgb(srgbEncode(lr), srgbEncode(lg), srgbEncode(lb), alpha);
  }

  function isDark(docEl, mm) {
    var t = docEl.dataset && docEl.dataset.theme;
    if (t === "dark") return true;
    if (t === "light") return false;
    var mq =
      mm ||
      (typeof window !== "undefined" && window.matchMedia
        ? window.matchMedia.bind(window)
        : null);
    return !!(mq && mq("(prefers-color-scheme: dark)").matches);
  }

  // No-ops when no .vt-mermaid elements are found — zero CDN cost.
  function init(doc, options) {
    doc = doc || (typeof document !== "undefined" ? document : null);
    if (!doc) return;
    var nodes = doc.querySelectorAll(".vt-mermaid");
    if (!nodes.length) return;

    options = options || {};
    // options.cdn forces an exact URL (used by tests).
    var src = options.cdn || siblingMin(options.self || SELF) || CDN;

    var list = Array.from(nodes);
    // Stash each diagram's source now; mermaid.run() replaces it with SVG, so we
    // need the original text to re-render when the theme flips.
    var sources = list.map(function (n) {
      return n.textContent;
    });

    function render() {
      var dark = isDark(doc.documentElement, options.matchMedia);
      list.forEach(function (n, i) {
        n.removeAttribute("data-processed");
        n.innerHTML = sources[i];
      });
      // Match the edge/transition-label background to whatever the diagram
      // actually sits on (a card, not necessarily --vt-paper), so labels never
      // get a muddy mismatched box. Read it live rather than hardcode.
      var labelBg =
        bgBehind(list[0], options.getComputedStyle) ||
        (dark ? "#13171d" : "#ffffff");
      // mermaid paints .labelBkg at 50% alpha (a baked-in CSS rule, no themeVar
      // for it) — over an ER relationship line that leaves the line showing
      // through and a faint tint. Force it opaque and card-matched.
      var styleEl = doc.getElementById("vt-mermaid-style");
      if (!styleEl) {
        styleEl = doc.createElement("style");
        styleEl.id = "vt-mermaid-style";
        doc.head.appendChild(styleEl);
      }
      styleEl.textContent =
        ".vt-mermaid .labelBkg{background-color:" + labelBg + " !important}";
      window.mermaid.initialize(
        dark ? darkTheme(labelBg) : lightTheme(labelBg)
      );
      window.mermaid.run({ nodes: list });
    }

    var script = doc.createElement("script");
    function onLoad() {
      render();
      if (typeof MutationObserver !== "undefined") {
        new MutationObserver(render).observe(doc.documentElement, {
          attributes: true,
          attributeFilter: ["data-theme"],
        });
      }
    }

    script.src = src;
    script.onload = onLoad;
    // If the vendored copy is missing (e.g. a stale downstream sync), retry
    // once over the CDN so online readers still get diagrams.
    script.onerror = function () {
      if (src === CDN) return;
      var fb = doc.createElement("script");
      fb.src = CDN;
      fb.onload = onLoad;
      doc.head.appendChild(fb);
    };
    doc.head.appendChild(script);
  }

  return { init: init, isDark: isDark, toRgb: toRgb };
});
