/* MCP-CORE Personal — minimal vanilla JS (no dependencies). */
(function () {
    "use strict";

    // Accessible mobile navigation: button, outside click and Escape all keep
    // aria-expanded synchronized with the visible menu.
    var navButton = document.getElementById("nav-toggle");
    var siteNav = document.getElementById("site-nav");

    function setNavOpen(open) {
        if (!navButton || !siteNav) return;
        siteNav.classList.toggle("open", open);
        navButton.setAttribute("aria-expanded", open ? "true" : "false");
    }

    if (navButton && siteNav) {
        navButton.addEventListener("click", function () {
            setNavOpen(!siteNav.classList.contains("open"));
        });
    }

    document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && siteNav && siteNav.classList.contains("open")) {
            setNavOpen(false);
            navButton.focus();
        }
    });

    document.addEventListener("click", function (e) {
        if (!siteNav || !navButton || !siteNav.classList.contains("open")) return;
        if (!siteNav.contains(e.target) && !navButton.contains(e.target)) setNavOpen(false);
    });

    // Close the mobile nav after tapping a link.
    document.addEventListener("click", function (e) {
        var link = e.target.closest(".site-nav a");
        if (link) setNavOpen(false);
    });

    /* Backwards-compatible public hook for any cached markup. */
    window.toggleNav = function (btn) {
        var nav = document.getElementById("site-nav");
        if (!nav) return;
        var open = nav.classList.toggle("open");
        btn.setAttribute("aria-expanded", open ? "true" : "false");
    };

    // ---- Real rating widget (votes persisted by rate.php) ----
    (function initRating() {
        var el = document.getElementById("rating");
        if (!el) return;
        var stars = Array.prototype.slice.call(el.querySelectorAll(".star-btn"));
        var meta = el.querySelector(".rating-meta");
        var url = el.getAttribute("data-rate-url") || "rate.php";
        var votesLabel = el.getAttribute("data-label-votes") || "";
        var thanksLabel = el.getAttribute("data-label-thanks") || "";

        var avg = parseFloat(el.getAttribute("data-avg")) || 0;
        var count = parseInt(el.getAttribute("data-count"), 10) || 0;
        var rated = parseInt(el.getAttribute("data-rated"), 10) || 0;

        function paint(n) {
            stars.forEach(function (s, i) {
                s.classList.toggle("on", i < n);
            });
        }
        function showAggregate() { paint(Math.round(avg)); }
        function metaText() {
            if (count > 0) {
                meta.innerHTML = "<strong>" + avg + "/" + stars.length +
                    "</strong> · " + count + " " + votesLabel;
            }
        }

        showAggregate();

        if (rated) {
            el.classList.add("rated");
            paint(rated);
            stars.forEach(function (s, i) {
                s.setAttribute("aria-pressed", i + 1 === rated ? "true" : "false");
            });
            return; // already voted: read-only
        }

        stars.forEach(function (star) {
            var v = parseInt(star.getAttribute("data-value"), 10);
            star.addEventListener("mouseenter", function () { paint(v); });
            star.addEventListener("focus", function () { paint(v); });
            star.addEventListener("blur", showAggregate);
            star.addEventListener("click", function () {
                if (el.classList.contains("rated") ||
                    el.classList.contains("disabled")) return;
                el.classList.add("disabled");
                var body = "value=" + encodeURIComponent(v);
                fetch(url, {
                    method: "POST",
                    headers: { "Content-Type": "application/x-www-form-urlencoded" },
                    body: body
                }).then(function (r) { return r.json(); }).then(function (d) {
                    avg = (typeof d.avg === "number") ? d.avg : avg;
                    count = (typeof d.count === "number") ? d.count : count;
                    el.classList.remove("disabled");
                    el.classList.add("rated");
                    paint(d.rated || v);
                    stars.forEach(function (s, i) {
                        s.setAttribute("aria-pressed", i + 1 === (d.rated || v) ? "true" : "false");
                    });
                    if (meta) {
                        metaText();
                        if (thanksLabel) meta.setAttribute("title", thanksLabel);
                    }
                }).catch(function () {
                    el.classList.remove("disabled");
                    showAggregate();
                });
            });
        });
        el.addEventListener("mouseleave", showAggregate);
    })();
})();
