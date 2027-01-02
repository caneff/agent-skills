/* Components need this file: link it before any component script. */
(function () {
  function wireThemeToggle(win) {
    var doc = win.document;
    if (doc.querySelector(".vt-theme-toggle")) return;
    var stored = null;
    try {
      stored = win.localStorage.getItem("vtTheme");
    } catch (e) {}
    if (stored === "dark" || stored === "light")
      doc.documentElement.dataset.theme = stored;
    var btn = doc.createElement("button");
    btn.className = "vt-theme-toggle";
    btn.type = "button";
    btn.textContent = "◐ theme";
    btn.setAttribute("aria-label", "Toggle dark or light theme");
    btn.style.cssText =
      "position:fixed;top:1rem;right:1rem;z-index:99;font:inherit;font-size:.8rem;" +
      "padding:.35rem .7rem;border-radius:999px;cursor:pointer;border:1px solid var(--vt-rule);" +
      "background:var(--vt-soft);color:var(--vt-ink);";
    btn.addEventListener("click", function () {
      var dark =
        doc.documentElement.dataset.theme === "dark" ||
        (!doc.documentElement.dataset.theme &&
          win.matchMedia("(prefers-color-scheme: dark)").matches);
      var next = dark ? "light" : "dark";
      doc.documentElement.dataset.theme = next;
      try {
        win.localStorage.setItem("vtTheme", next);
      } catch (e) {}
    });
    doc.body.appendChild(btn);
  }

  function slugify(s) {
    return s
      .toLowerCase()
      .trim()
      .replace(/[^\w\s-]/g, "")
      .replace(/\s+/g, "-")
      .replace(/-+/g, "-");
  }

  function wireAnchors() {
    var seen = {};
    document.querySelectorAll("h2, h3").forEach(function (h) {
      if (h.querySelector(".vt-anchor")) return;
      var clone = h.cloneNode(true);
      clone.querySelectorAll(".vt-num, .vt-anchor").forEach(function (n) {
        n.remove();
      });
      var base = slugify(clone.textContent || "");
      if (!base) return;
      var slug = h.id || base,
        n = 1;
      while (!h.id && seen[slug]) {
        n++;
        slug = base + "-" + n;
      }
      seen[slug] = true;
      if (!h.id) h.id = slug;
      var a = document.createElement("a");
      a.className = "vt-anchor";
      a.href = "#" + h.id;
      a.setAttribute("aria-label", "Link to this section");
      a.textContent = "#";
      h.appendChild(a);
    });
  }

  function wireBreakout() {
    var doc = document;
    var main = doc.querySelector("main");
    if (!main) return;

    // Direct children only: base.css widens nothing nested.
    var BLOCKS = ":scope > :is(.vt-table-wrap, .vt-code, .vt-diagram)";

    function applyBreakout(blocks) {
      blocks.forEach(function (el) {
        // Strip a stale .vt-wide so this gives the at-rest column width.
        el.classList.remove("vt-wide");
        var columnWidth = el.getBoundingClientRect().width;
        var clone = el.cloneNode(true);
        clone.style.cssText =
          "position:absolute;top:-9999px;left:-9999px;" +
          "width:max-content;max-width:none;visibility:hidden;";
        // Lift svg max-width so a wide SVG is not capped by the column CSS rule.
        clone.querySelectorAll("svg").forEach(function (svg) {
          svg.style.maxWidth = "none";
        });
        doc.body.appendChild(clone);
        var naturalWidth = clone.scrollWidth;
        doc.body.removeChild(clone);

        el.classList.toggle("vt-wide", naturalWidth > columnWidth);
      });
    }

    function applyAll() {
      applyBreakout(main.querySelectorAll(BLOCKS));
    }

    applyAll();

    // A diagram drawn after load (Mermaid) is measured again, and only that
    // one: narrowing a wide block for a moment loses the reader's scroll.
    new MutationObserver(function (records) {
      var drawn = records
        .filter(function (record) {
          return Array.from(record.addedNodes).some(function (node) {
            return node.nodeName.toLowerCase() === "svg";
          });
        })
        .map(function (record) {
          return record.target.closest(".vt-diagram");
        });
      applyBreakout(
        Array.from(main.querySelectorAll(BLOCKS)).filter(function (el) {
          return drawn.indexOf(el) !== -1;
        })
      );
    }).observe(main, {
      childList: true,
      subtree: true,
    });

    var resizeTimer;
    window.addEventListener("resize", function () {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(applyAll, 150);
    });
  }

  function init() {
    wireAnchors();
    if (typeof window !== "undefined") {
      wireThemeToggle(window);
      wireBreakout();
    }
  }

  /* The block's own vt- class, to name it in a warning. */
  function blockClass(block) {
    return (
      Array.from(block.classList).find(function (c) {
        return c.startsWith("vt-");
      }) || block.className
    );
  }

  /* Warns and returns false if `block` is missing any of `selectors`. */
  function ensure(block, selectors) {
    var ok = true;
    selectors.forEach(function (sel) {
      if (!block.querySelector(sel)) {
        console.warn(
          "visual-teach: " +
            blockClass(block) +
            " missing required " +
            sel +
            " — left inert"
        );
        ok = false;
      }
    });
    return ok;
  }

  /* Pass a selector to wire each matching element (errors per-element are
   caught and warned); pass a falsy selector to run `fn` once, with no element,
   for global setup (e.g. math's document-wide KaTeX pass). */
  function register(selector, fn, name) {
    function run() {
      if (!selector) {
        try {
          fn();
        } catch (e) {
          console.warn("visual-teach " + name + ": failed to wire", e);
        }
        return;
      }
      document.querySelectorAll(selector).forEach(function (el) {
        try {
          fn(el);
        } catch (e) {
          console.warn("visual-teach " + name + ": failed to wire", e);
        }
      });
    }
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", run);
    } else {
      run();
    }
  }

  // Plain-script export (no ESM `export`) so lessons load via a classic
  // <script src> over file:// — no module CORS, no local server.
  var vtBase = {
    wireThemeToggle: wireThemeToggle,
    wireAnchors: wireAnchors,
    wireBreakout: wireBreakout,
    blockClass: blockClass,
    ensure: ensure,
    register: register,
    init: init,
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = vtBase;
  } else if (typeof window !== "undefined") {
    window.vtBase = vtBase;
  }

  if (typeof document !== "undefined") register(null, init, "base");
})();
