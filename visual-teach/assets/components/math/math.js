/* If the katex global is absent, injects katex.min.css, katex.min.js and
   auto-render.min.js (in that order) from assets/katex/, so consumers include
   only math.js. */
(function () {
  /* Resolve assets/ base from this script's own URL while currentScript is
     still valid (it's null inside the async callbacks below). */
  var mathBase = (function () {
    var s = typeof document !== "undefined" && document.currentScript;
    var src = (s && s.src) || "";
    return src.replace(/components\/math\/math\.js(\?.*)?$/, "");
  })();

  function renderKatex() {
    if (typeof katex === "undefined") return;

    document.querySelectorAll(".vt-math").forEach(function (el) {
      var tex = el.textContent.trim();
      try {
        el.innerHTML = katex.renderToString(tex, {
          displayMode: true,
          throwOnError: false,
        });
      } catch (e) {
        // leave raw text intact on parse error
      }
    });

    if (typeof renderMathInElement === "function") {
      try {
        renderMathInElement(document.body, {
          delimiters: [
            { left: "\\(", right: "\\)", display: false },
            { left: "\\[", right: "\\]", display: true },
          ],
          // katex: skip already-rendered output; vt-math: renderToString owns those
          ignoredClasses: ["katex", "vt-math"],
          throwOnError: false,
        });
      } catch (e) {
        // leave inline math as-is on failure
      }
    }
  }

  function loadScript(src) {
    return new Promise(function (resolve) {
      var el = document.createElement("script");
      el.src = src;
      el.onload = resolve;
      el.onerror = function () {
        console.warn("visual-teach math: could not load " + src);
        resolve(); // renderKatex() no-ops if katex never loaded
      };
      document.head.appendChild(el);
    });
  }

  function ensureKatex() {
    if (typeof katex !== "undefined") return Promise.resolve();
    var katexBase = mathBase + "katex/";

    if (
      !document.querySelector('link[href="' + katexBase + 'katex.min.css"]')
    ) {
      var link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = katexBase + "katex.min.css";
      // Insert at head START: katex.min.css sets .katex{font:…1.21em…} at the
      // same specificity as math.css's 1em reset — the reset only wins if the
      // KaTeX sheet loads first. Appending it last silently oversizes all math.
      document.head.insertBefore(link, document.head.firstChild);
    }

    return loadScript(katexBase + "katex.min.js").then(function () {
      return loadScript(katexBase + "auto-render.min.js");
    });
  }

  function initKatex() {
    if (typeof katex !== "undefined") {
      renderKatex();
      return;
    }
    ensureKatex().then(renderKatex);
  }

  if (window.vtBase?.register) {
    window.vtBase.register(null, initKatex, "math");
  } else {
    console.warn(
      "visual-teach: math.js loaded without visual-teach base.js — not wired"
    );
  }
})();
