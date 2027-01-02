(function () {
  function announce(r, t) {
    if (r) r.textContent = t;
  }

  function verdict(ok, html) {
    return (
      '<span class="vt-fb-verdict">' +
      (ok ? "&#10004;" : "&#10008;") +
      "</span> " +
      html
    );
  }

  function wireQuiz(quiz) {
    var ensure = window.vtBase.ensure;
    // Optional: template.why-good, template.why-bad, template[data-opt="N"], [aria-live].
    if (!ensure(quiz, ["button.opt", ".feedback"])) return;

    var answers = quiz.dataset.answer
      ? quiz.dataset.answer.split(",").map(function (s) {
          return parseInt(s.trim(), 10);
        })
      : [0];

    var ctx = {
      quiz: quiz,
      opts: quiz.querySelectorAll("button.opt"),
      fb: quiz.querySelector(".feedback"),
    };
    var goodT = quiz.querySelector("template.why-good");
    var badT = quiz.querySelector("template.why-bad");
    var liveRegion = quiz.querySelector("[aria-live]");
    ctx.whyGood = goodT ? goodT.innerHTML : "Correct.";
    ctx.whyBad = badT ? badT.innerHTML : "Not quite.";
    ctx.showFeedback = function (ok, markup) {
      ctx.fb.className = "feedback show " + (ok ? "good" : "bad");
      ctx.fb.innerHTML = markup;
      announce(liveRegion, ctx.fb.textContent);
    };

    quiz.setAttribute("role", "group");
    ctx.opts.forEach(function (btn) {
      btn.setAttribute("type", "button");
    });

    if (quiz.hasAttribute("data-multi")) {
      var blockClass = window.vtBase.blockClass(quiz);
      if (!quiz.dataset.answer) {
        console.warn(
          "visual-teach: " +
            blockClass +
            " data-multi is missing data-answer — defaulting to index 0"
        );
      } else if (answers.length < 2) {
        console.warn(
          "visual-teach: " +
            blockClass +
            " data-multi has only one index in data-answer — did you mean to list multiple?"
        );
      }
      wireMulti(ctx, answers);
    } else {
      wireSingle(ctx, answers[0]);
    }
  }

  function wireSingle(ctx, answer) {
    var quiz = ctx.quiz,
      opts = ctx.opts;
    // Single-answer never locks: a wrong pick shows feedback without revealing the
    // answer, and buttons stay clickable after a correct pick so the learner can
    // browse the wrong-answer explanations.
    function reveal(chosen) {
      opts.forEach(function (b) {
        b.classList.remove("correct", "wrong");
      });

      var isCorrect = chosen === answer;
      if (isCorrect && opts[answer]) opts[answer].classList.add("correct");

      if (isCorrect) {
        ctx.showFeedback(true, verdict(true, ctx.whyGood));
      } else {
        var perOptT = quiz.querySelector('template[data-opt="' + chosen + '"]');
        opts[chosen].classList.add("wrong");
        ctx.showFeedback(
          false,
          verdict(false, perOptT ? perOptT.innerHTML : ctx.whyBad)
        );
      }
    }

    opts.forEach(function (btn, i) {
      btn.addEventListener("click", function () {
        reveal(i);
      });
    });
  }

  function wireMulti(ctx, answers) {
    var opts = ctx.opts,
      fb = ctx.fb;
    var selected = new Set();

    opts.forEach(function (btn, i) {
      btn.setAttribute("aria-pressed", "false");
      btn.addEventListener("click", function () {
        if (btn.disabled) return;
        var pressed = selected.has(i);
        if (pressed) {
          selected.delete(i);
          btn.setAttribute("aria-pressed", "false");
          btn.classList.remove("selected");
        } else {
          selected.add(i);
          btn.setAttribute("aria-pressed", "true");
          btn.classList.add("selected");
        }
      });
    });

    var checkBtn = document.createElement("button");
    checkBtn.type = "button";
    checkBtn.className = "vt-quiz-check";
    checkBtn.textContent = "Check answer";
    fb.parentNode.insertBefore(checkBtn, fb);

    checkBtn.addEventListener("click", function () {
      var allCorrect =
        answers.every(function (a) {
          return selected.has(a);
        }) &&
        Array.from(selected).every(function (s) {
          return answers.indexOf(s) !== -1;
        });

      opts.forEach(function (btn, i) {
        btn.classList.remove("correct", "wrong", "selected");
        btn.setAttribute("aria-pressed", "false");
        var isAnswer = answers.indexOf(i) !== -1;
        if (selected.has(i)) {
          btn.classList.add(isAnswer ? "correct" : "wrong");
        } else if (isAnswer) {
          btn.classList.add("correct");
        }
        btn.disabled = true;
      });

      var good = verdict(true, ctx.whyGood);
      ctx.showFeedback(
        allCorrect,
        allCorrect
          ? good
          : verdict(false, ctx.whyBad) +
              '<div class="vt-fb-correct">' +
              good +
              "</div>"
      );
      checkBtn.remove();
    });
  }

  if (window.vtBase?.register) {
    window.vtBase.register(".vt-quiz", wireQuiz, "quiz");
  } else {
    console.warn(
      "visual-teach: quiz.js loaded without visual-teach base.js — not wired"
    );
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { wireQuiz: wireQuiz };
  }
})();
