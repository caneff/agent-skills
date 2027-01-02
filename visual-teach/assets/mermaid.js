/* Opt-in mermaid bridge for computed graphs (sequence, state, ER); prefer the
   CSS diagram vocabulary otherwise. Loads the vendored mermaid.min.js beside
   this file, so diagrams render offline over file://; the CDN is a fallback. */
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
  // DOMContentLoaded.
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
    // The dark theme ignores primaryColor for node fills, so mainBkg/secondary/
    // tertiary are set too. mermaid reads each kind of text from its own variable;
    // left unset they fall back to a mix of white and grey, so `tx` pins them all.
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

  function parseChannel(tok, pctScale) {
    if (tok === "none") return 0;
    var pct = tok.endsWith("%");
    var raw = pct ? tok.slice(0, -1) : tok;
    if (!raw) return NaN;
    var n = Number(raw);
    if (!Number.isFinite(n)) return NaN;
    return pct ? (n / 100) * pctScale : n;
  }

  function parseHueRad(tok) {
    if (tok === "none") return 0;
    if (!tok) return NaN;
    var n = Number(tok);
    return Number.isFinite(n) ? (n * Math.PI) / 180 : NaN;
  }

  function srgbEncode(x) {
    var c = clamp01(x);
    return c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055;
  }

  function formatRgb(r, g, b, alpha) {
    var R = Math.round(clamp01(r) * 255);
    var G = Math.round(clamp01(g) * 255);
    var B = Math.round(clamp01(b) * 255);
    var a = Math.round(clamp01(alpha) * 10000) / 10000;
    if (a >= 1) return "rgb(" + R + "," + G + "," + B + ")";
    return "rgba(" + R + "," + G + "," + B + "," + a + ")";
  }

  function oklabToRgb(L, a, b, alpha) {
    var l_ = L + 0.3963377774 * a + 0.2158037573 * b;
    var m_ = L - 0.1055613458 * a - 0.0638541728 * b;
    var s_ = L - 0.0894841775 * a - 1.291485548 * b;
    var l = l_ * l_ * l_;
    var m = m_ * m_ * m_;
    var s = s_ * s_ * s_;
    var lr = +4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s;
    var lg = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s;
    var lb = -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s;
    return formatRgb(srgbEncode(lr), srgbEncode(lg), srgbEncode(lb), alpha);
  }

  // Normalize CSS Color 4 color(srgb ...), oklab(...), and oklch(...) strings
  // to plain rgb()/rgba() in pure JS — mermaid's color lib throws on them, and
  // a canvas getImageData readback stalls headless Chromium (~30s) on WSL.
  // Fail closed to null on unsupported or malformed formats so bgBehind falls
  // back to the theme paper color instead of crashing mermaid.
  function toRgb(c) {
    if (typeof c !== "string") return null;
    var trimmed = c.trim();
    if (
      /^#[0-9a-f]{3,8}$/i.test(trimmed) ||
      /^rgba?\([^)]+\)$/i.test(trimmed)
    ) {
      return trimmed;
    }
    var match = /^(color|oklab|oklch)\(([^)]+)\)$/i.exec(trimmed);
    if (!match) return null;
    var fn = match[1].toLowerCase();
    var parts = match[2].split("/");
    if (parts.length > 2) return null;
    var alpha = parts.length === 2 ? parseChannel(parts[1].trim(), 1) : 1;
    if (!Number.isFinite(alpha)) return null;
    var args = parts[0].trim().split(/\s+/);
    if (fn === "color") {
      if (args.length !== 4 || args[0].toLowerCase() !== "srgb") return null;
      var sr = parseChannel(args[1], 1);
      var sg = parseChannel(args[2], 1);
      var sb = parseChannel(args[3], 1);
      if (
        !Number.isFinite(sr) ||
        !Number.isFinite(sg) ||
        !Number.isFinite(sb)
      ) {
        return null;
      }
      return formatRgb(sr, sg, sb, alpha);
    }
    if (args.length !== 3) return null;
    var L = parseChannel(args[0], 1);
    var a, b;
    if (fn === "oklab") {
      a = parseChannel(args[1], 0.4);
      b = parseChannel(args[2], 0.4);
    } else {
      var C = parseChannel(args[1], 0.4);
      var H = parseHueRad(args[2]);
      a = C * Math.cos(H);
      b = C * Math.sin(H);
    }
    if (!Number.isFinite(L) || !Number.isFinite(a) || !Number.isFinite(b)) {
      return null;
    }
    return oklabToRgb(L, a, b, alpha);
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

  function init(doc, options) {
    doc = doc || (typeof document !== "undefined" ? document : null);
    if (!doc) return;
    var nodes = doc.querySelectorAll(".vt-mermaid");
    if (!nodes.length) return;

    options = options || {};
    // options.cdn forces an exact URL (used by tests).
    var src = options.cdn || siblingMin(options.self || SELF) || CDN;

    var list = Array.from(nodes);
    // mermaid.run() replaces each diagram's source with SVG, so stash it now to
    // re-render when the theme flips. Saved as HTML because render() writes it
    // back as HTML: textContent would drop a label's <br/>. Other markup and
    // comments are dropped, or Mermaid reads them as source.
    var sources = list.map(function (n) {
      var copy = n.cloneNode(true);
      copy.querySelectorAll("*:not(br)").forEach(function (el) {
        el.replaceWith.apply(el, el.childNodes);
      });
      return copy.innerHTML.replace(/<!--[\s\S]*?-->/g, "");
    });

    function render() {
      var dark = isDark(doc.documentElement, options.matchMedia);
      list.forEach(function (n, i) {
        n.removeAttribute("data-processed");
        n.innerHTML = sources[i];
      });
      // The label background is read live from whatever the diagram sits on (a card,
      // not necessarily --vt-paper), so labels never get a mismatched box.
      var labelBg =
        bgBehind(list[0], options.getComputedStyle) ||
        (dark ? "#13171d" : "#ffffff");
      // mermaid paints .labelBkg at 50% alpha (a baked-in CSS rule, no themeVar), so
      // an ER relationship line shows through. Force it opaque and card-matched.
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
