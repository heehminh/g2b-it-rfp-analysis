/* 검색하면 화면이 새로 열리며 맨 위로 가는 것을 막고, 누를 때 보던 높이로 되돌린다.
   대상: 같은 화면으로 돌아오는 GET 검색·필터 폼(쪽 이동 폼 제외), 그리고 data-keep-scroll 이 붙은 버튼으로 보낸 폼. */
(function () {
  var KEY = "keepScroll";
  try {
    var saved = JSON.parse(sessionStorage.getItem(KEY) || "null");
    sessionStorage.removeItem(KEY);
    if (saved && saved.path === location.pathname && !location.hash) {
      window.scrollTo({top: saved.y, behavior: "instant"});
    }
  } catch (e) {}

  document.addEventListener("submit", function (e) {
    var f = e.target, btn = e.submitter;
    var keep = btn && btn.hasAttribute("data-keep-scroll");
    if (!keep && (f.method || "").toLowerCase() === "get" && !f.classList.contains("jump")) {
      var to = new URL(f.getAttribute("action") || location.href, location.href);
      keep = to.pathname === location.pathname;
    }
    if (!keep) return;
    try { sessionStorage.setItem(KEY, JSON.stringify({path: location.pathname, y: window.scrollY})); } catch (err) {}
  });
})();
