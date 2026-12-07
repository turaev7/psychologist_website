(function () {
  "use strict";
  var root = document.documentElement;

  /* ---------- Mobile menu ---------- */
  var menuBtn = document.querySelector(".menu-btn");
  var nav = document.getElementById("site-nav");
  if (menuBtn && nav) {
    menuBtn.addEventListener("click", function () {
      var open = menuBtn.getAttribute("aria-expanded") === "true";
      menuBtn.setAttribute("aria-expanded", String(!open));
      nav.classList.toggle("open", !open);
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && nav.classList.contains("open")) {
        menuBtn.setAttribute("aria-expanded", "false");
        nav.classList.remove("open");
        menuBtn.focus();
      }
    });
  }

  /* ---------- Theme ---------- */
  var themeBtn = document.getElementById("themeToggle");
  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      var current = root.dataset.theme ||
        (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
      var next = current === "dark" ? "light" : "dark";
      root.dataset.theme = next;
      try { localStorage.setItem("theme", next); } catch (e) {}
    });
  }

  /* ---------- Breathing pause (4 in, 2 hold, 6 out; 5 rounds) ---------- */
  var breathBtn = document.getElementById("breathBtn");
  var stage = document.querySelector(".breath-stage");
  var cue = document.getElementById("breathCue");
  if (breathBtn && stage && cue) {
    var timers = [];
    var running = false;
    var clear = function () { timers.forEach(clearTimeout); timers = []; };
    var stop = function (finished) {
      clear();
      running = false;
      stage.classList.remove("inhale", "hold", "exhale");
      cue.textContent = finished ? cue.dataset.done : "";
      breathBtn.textContent = breathBtn.dataset.start;
    };
    var at = function (ms, fn) { timers.push(setTimeout(fn, ms)); };
    breathBtn.addEventListener("click", function () {
      if (running) { stop(false); return; }
      running = true;
      breathBtn.textContent = breathBtn.dataset.stop;
      var cycle = 12000, rounds = 5;
      for (var i = 0; i < rounds; i++) {
        (function (t) {
          at(t, function () { stage.className = "breath-stage inhale"; cue.textContent = cue.dataset.in; });
          at(t + 4000, function () { stage.className = "breath-stage hold"; cue.textContent = cue.dataset.hold; });
          at(t + 6000, function () { stage.className = "breath-stage exhale"; cue.textContent = cue.dataset.out; });
        })(i * cycle);
      }
      at(rounds * cycle, function () { stop(true); });
    });
  }

  /* ---------- Password visibility ---------- */
  document.querySelectorAll(".pw-toggle").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var input = btn.parentElement.querySelector("input");
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.setAttribute("aria-pressed", String(show));
    });
  });

  /* ---------- Tabs (sign in / create account) ---------- */
  var tabs = document.querySelectorAll("[role=tab]");
  tabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
      tabs.forEach(function (t) {
        var on = t === tab;
        t.setAttribute("aria-selected", String(on));
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
    });
  });

  /* ---------- Booking: mark times already requested ---------- */
  var dateInput = document.getElementById("date");
  var slotBox = document.getElementById("slots");
  if (dateInput && slotBox) {
    var takenLabel = slotBox.dataset.taken;
    var refresh = function () {
      var day = dateInput.value;
      slotBox.querySelectorAll("input").forEach(function (i) {
        i.disabled = false;
        var s = i.nextElementSibling.querySelector("small");
        if (s) s.remove();
      });
      if (!day) return;
      fetch(slotBox.dataset.url + "?date=" + encodeURIComponent(day))
        .then(function (r) { return r.json(); })
        .then(function (data) {
          (data.taken || []).forEach(function (time) {
            var input = slotBox.querySelector('input[value="' + time + '"]');
            if (!input) return;
            input.disabled = true;
            input.checked = false;
            var s = document.createElement("small");
            s.textContent = takenLabel;
            input.nextElementSibling.appendChild(s);
          });
        })
        .catch(function () {});
    };
    dateInput.addEventListener("change", refresh);
    refresh();
  }

  /* ---------- Confirm destructive actions ---------- */
  document.querySelectorAll("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      if (!window.confirm(f.dataset.confirm)) e.preventDefault();
    });
  });

  /* ---------- YouTube: play in place instead of leaving the site ---------- */
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a.yt-player[data-yt]");
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    var id = a.dataset.yt;
    if (!/^[A-Za-z0-9_-]{11}$/.test(id)) return;
    var frame = document.createElement("iframe");
    frame.src = "https://www.youtube-nocookie.com/embed/" + id + "?autoplay=1&rel=0";
    frame.title = a.getAttribute("aria-label") || "YouTube";
    frame.allow = "autoplay; encrypted-media; picture-in-picture; fullscreen";
    frame.allowFullscreen = true;
    var box = document.createElement("div");
    box.className = "yt-player";
    box.appendChild(frame);
    a.replaceWith(box);
    frame.focus();
  });
})();
