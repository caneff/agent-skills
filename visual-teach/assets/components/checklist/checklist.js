(function () {
  function wireChecklist(list) {
    var ensure = window.vtBase.ensure;
    if (!ensure(list, ['input[type="checkbox"]'])) return;

    /* Every list gets its own ids, and a list with no data-key its own storage
       key. The first keyless list keeps the bare pathname, so progress saved
       before lists were numbered stays. */
    var all = Array.from(document.querySelectorAll(".vt-checklist"));
    var n = all.indexOf(list);
    var keyless = all
      .filter(function (l) {
        return !l.dataset.key;
      })
      .indexOf(list);
    var key =
      "vt-checklist:" +
      (list.dataset.key ||
        location.pathname + (keyless > 0 ? "#" + keyless : ""));
    var boxes = list.querySelectorAll('input[type="checkbox"]');
    var total = boxes.length;

    boxes.forEach(function (b, i) {
      if (!b.dataset.i) b.dataset.i = String(i);
      if (!b.id) b.id = "vt-cl-" + n + "-" + i;
      if (!b.labels || b.labels.length === 0) {
        var lbl = document.createElement("label");
        lbl.setAttribute("for", b.id);
        var sibling = b.nextElementSibling;
        if (sibling && sibling.tagName !== "LABEL") {
          lbl.appendChild(sibling);
        }
        b.parentNode.insertBefore(lbl, b.nextSibling);
      }
    });

    var saved = {};
    try {
      saved = JSON.parse(localStorage.getItem(key) || "{}");
    } catch (e) {}

    var barWrap = document.createElement("div");
    barWrap.className = "vt-progress-bar";
    barWrap.setAttribute("role", "progressbar");
    barWrap.setAttribute("aria-label", "Checklist progress");
    barWrap.setAttribute("aria-valuemin", "0");
    barWrap.setAttribute("aria-valuemax", "100");
    barWrap.setAttribute("aria-valuenow", "0");

    var barFill = document.createElement("div");
    barFill.className = "vt-progress-bar-fill";
    barFill.style.width = "0%";
    barWrap.appendChild(barFill);

    var progress = document.createElement("p");
    progress.className = "vt-progress";
    progress.setAttribute("aria-live", "polite");

    var reset = document.createElement("button");
    reset.className = "vt-reset";
    reset.type = "button";
    reset.textContent = "Reset";

    var head = document.createElement("div");
    head.className = "vt-progress-head";
    head.appendChild(progress);
    head.appendChild(reset);

    list.parentNode.insertBefore(head, list);
    list.parentNode.insertBefore(barWrap, list);

    function render() {
      var done = 0;
      boxes.forEach(function (b) {
        if (b.checked) done++;
      });
      var pct = total > 0 ? Math.round((done / total) * 100) : 0;
      barFill.style.width = pct + "%";
      barWrap.setAttribute("aria-valuenow", String(pct));
      progress.textContent =
        done === total
          ? "✅ All " + total + " steps done."
          : done + " of " + total + " steps done";
    }

    function save() {
      try {
        localStorage.setItem(key, JSON.stringify(saved));
      } catch (e) {}
    }

    boxes.forEach(function (b) {
      b.checked = !!saved[b.dataset.i];
      b.addEventListener("change", function () {
        saved[b.dataset.i] = b.checked;
        save();
        render();
      });
    });

    reset.addEventListener("click", function () {
      boxes.forEach(function (b) {
        b.checked = false;
        saved[b.dataset.i] = false;
      });
      save();
      render();
    });

    render();
  }

  if (window.vtBase?.register) {
    window.vtBase.register(".vt-checklist", wireChecklist, "checklist");
  } else {
    console.warn(
      "visual-teach: checklist.js loaded without visual-teach base.js — not wired"
    );
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { wireChecklist: wireChecklist };
  }
})();
