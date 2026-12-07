/* 초안 같이 쓰기 표시줄
 * - 몇 초마다 서버에 "나 지금 보고 있음"을 알리고, 같이 보는 사람과 바뀐 내용을 받아 온다.
 * - 입력 중인 칸의 값은 절대 건드리지 않는다. 바뀐 것이 있으면 알려만 주고, 새로 고칠지는 사람이 정한다.
 * - 화면이 가려져 있으면(다른 탭) 쉬었다가 다시 보일 때 바로 확인한다.
 */
(function () {
  "use strict";
  var bar = document.getElementById("collab");
  if (!bar) return;
  var who = document.getElementById("collab-who"), msg = document.getElementById("collab-msg");
  var url = bar.dataset.url, sig = bar.dataset.sig, role = bar.dataset.role;
  var item = bar.dataset.item, rev = bar.dataset.rev;
  var INTERVAL = 5000, timer = null, failures = 0;

  function text(el, s) { el.textContent = s; }
  function clearMsg() { while (msg.firstChild) msg.removeChild(msg.firstChild); }

  function say(s, withReload) {  // 이름 등은 textContent 로만 넣는다
    clearMsg();
    msg.appendChild(document.createTextNode(s));
    if (withReload) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "light small";
      b.textContent = withReload;
      b.addEventListener("click", function () { window.location.reload(); });
      msg.appendChild(b);
    }
    bar.hidden = false;
  }

  function render(d) {
    var others = d.others || [];
    if (others.length) {
      bar.hidden = false;
      var names = others.map(function (o) {
        return o.name + (item && o.item && String(o.item) === item ? " (이 요구사항을 보는 중)" : "");
      });
      text(who, "지금 같이 보는 사람: " + names.join(", "));
    } else {
      text(who, "");
    }
    if (d.role && d.role !== role) {
      say("내 권한이 바뀌었습니다.", "새로 고침");
    } else if (item && d.item) {
      if (d.item.deleted) say("다른 사람이 이 요구사항을 지웠습니다. 저장하면 새 요구사항으로 추가할지 묻습니다.");
      else if (String(d.item.rev) !== rev) {
        say((d.item.editor || "다른 사람") + "님이 이 요구사항을 저장했습니다. 지금 저장하면 충돌 확인 화면이 나옵니다. 입력한 내용은 지워지지 않습니다.");
      } else clearMsg();
    } else if (!item && d.sig !== sig) {
      say("다른 사람이 내용을 바꿨습니다.", "새로 고침");
    } else if (!item) {
      clearMsg();
    }
  }

  function poll() {
    timer = null;
    if (document.hidden) return;  // 보일 때 다시 시작
    var u = url + (item ? "?item=" + encodeURIComponent(item) : "");
    fetch(u, {credentials: "same-origin", headers: {"Accept": "application/json"}})
      .then(function (r) {
        if (r.status === 403 || r.status === 404) { say("이 초안을 볼 권한이 없어졌습니다."); throw new Error("gone"); }
        if (!r.ok) throw new Error(r.status);
        return r.json();
      })
      .then(function (d) { failures = 0; render(d); schedule(INTERVAL); })
      .catch(function (e) {
        if (e && e.message === "gone") return;  // 더는 확인하지 않는다
        failures += 1;
        schedule(Math.min(60000, INTERVAL * Math.pow(2, failures)));  // 서버가 바쁘면(DB 잠금 등) 점점 천천히
      });
  }
  function schedule(ms) { if (timer === null) timer = setTimeout(poll, ms); }

  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && timer === null) poll();
  });
  poll();
})();
