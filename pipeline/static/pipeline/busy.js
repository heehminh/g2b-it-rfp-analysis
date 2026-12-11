/* 오래 걸리는 동작을 하는 동안 '…하는 중' 표시와 지난 시간을 보여 준다.
   - a[data-download]: 화면을 떠나지 않고 파일을 받아 내려받기 (Word·PDF·Excel 만들기에 수십 초 걸림).
     data-download 값이 있으면 그 문구를 보여 줌. 서버가 파일 대신 화면을 돌려주면(만들 수 없을 때 이유) 그 화면으로 감.
   - a[data-busy] / form[data-busy] / button[data-busy]: 누르면 다음 화면이 올 때까지 표시.
     값이 문구, 값이 없는 form[data-busy] 는 파일을 고른 경우에만 '올리는 중' (제안요청서 올리기). */
(function () {
  "use strict";
  var UPLOAD = "파일을 올리는 중입니다|글을 꺼내고 요구사항을 찾습니다. 큰 PDF 는 30초쯤 걸리니 창을 닫지 말고 기다려 주세요.";

  function showNote(after, text) {   // text: "굵은 글|설명"
    var parts = String(text).split("|");
    var note = document.createElement("p");
    note.className = "busy-note";
    note.setAttribute("role", "status");
    note.innerHTML = '<span class="spin" aria-hidden="true"></span> <b></b> <span class="muted"><span data-msg></span> <span data-sec aria-hidden="true"></span></span>';
    note.querySelector("b").textContent = parts[0];
    note.querySelector("[data-msg]").textContent = parts[1] || "잠시 기다려 주세요.";
    after.parentNode.insertBefore(note, after.nextSibling);
    var start = Date.now(), sec = note.querySelector("[data-sec]");
    var timer = setInterval(function () { sec.textContent = Math.round((Date.now() - start) / 1000) + "초"; }, 1000);
    return {
      el: note,
      done: function (msg, bad) {
        clearInterval(timer);
        if (!msg) { note.remove(); return; }
        note.classList.add(bad ? "busy-bad" : "busy-ok");
        note.innerHTML = "";
        note.textContent = msg;
        setTimeout(function () { note.remove(); }, bad ? 8000 : 4000);
      }
    };
  }
  // 버튼 줄(.btn-row 등) 아래에 표시: 줄 안에 끼우면 버튼 배치가 흔들림
  function anchorOf(el) {
    return el.closest(".btn-row, .page-actions, .wiz-find, p, li") || (el.form && el.form.offsetHeight < 200 ? el.form : el);
  }

  function fileName(resp) {
    var cd = resp.headers.get("Content-Disposition") || "";
    var m = /filename\*=UTF-8''([^;]+)/i.exec(cd);
    if (m) { try { return decodeURIComponent(m[1]); } catch (e) {} }
    m = /filename="?([^";]+)"?/i.exec(cd);
    return m ? m[1] : "download";
  }

  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[data-download], a[data-busy]");
    if (!a || e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    if (a.hasAttribute("data-busy")) {   // 다음 화면으로 가는 링크: 화면이 바뀔 때까지 표시
      if (!a._busy) a._busy = showNote(anchorOf(a), a.getAttribute("data-busy") || "여는 중입니다");
      return;
    }
    if (!window.fetch || !window.Blob) return;   // 옛 브라우저: 그냥 링크로
    e.preventDefault();
    if (a.getAttribute("aria-disabled") === "true") return;   // 이미 만드는 중
    var label = a.getAttribute("data-download") || ((a.textContent || "파일").trim() + " 만드는 중입니다");
    var busy = showNote(anchorOf(a), label + "|다 되면 바로 내려받습니다. 이 화면은 그대로 써도 됩니다.");
    a.setAttribute("aria-disabled", "true");
    a.classList.add("is-busy");
    fetch(a.href, {credentials: "same-origin"}).then(function (resp) {
      var type = resp.headers.get("Content-Type") || "";
      if (resp.ok && type.indexOf("text/html") === 0) {   // 파일 대신 화면(못 만든 이유)이 옴
        window.location.href = resp.url;
        return null;
      }
      if (!resp.ok) throw new Error("서버 오류 " + resp.status);
      var name = fileName(resp);
      return resp.blob().then(function (blob) {
        var url = URL.createObjectURL(blob), tmp = document.createElement("a");
        tmp.href = url; tmp.download = name; tmp.style.display = "none";
        document.body.appendChild(tmp); tmp.click(); tmp.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
        busy.done("'" + name + "' 을(를) 내려받았습니다. '다운로드' 폴더를 확인하세요.");
      });
    }).catch(function (err) {
      busy.done("파일을 만들지 못했습니다 (" + err.message + "). 잠시 뒤 다시 눌러 주세요.", true);
    }).then(function () {
      a.removeAttribute("aria-disabled");
      a.classList.remove("is-busy");
    });
  });

  document.addEventListener("submit", function (e) {
    var form = e.target, btn = e.submitter;
    if (e.defaultPrevented || form._busy) return;
    var msg = btn && btn.getAttribute("data-busy");
    if (msg === null || msg === undefined) {
      if (btn && btn.hasAttribute("data-no-busy")) return;
      msg = form.getAttribute("data-busy");
      if (msg === null) return;
      if (!msg) {   // 값 없는 form[data-busy]: 파일을 골랐을 때만
        var files = Array.prototype.some.call(form.querySelectorAll("input[type=file]"),
                                              function (i) { return i.files && i.files.length; });
        if (!files) return;
        msg = UPLOAD;
      }
    }
    form._busy = showNote(btn ? anchorOf(btn) : form, msg || "처리하는 중입니다");
    form.setAttribute("aria-busy", "true");
    // 바로 막으면 누른 단추의 name·value 가 빠져 전송됨 → 보낸 뒤에 막음 (두 번 누르기 방지)
    setTimeout(function () { form.querySelectorAll("button").forEach(function (b) { b.disabled = true; }); }, 0);
  });

  // 뒤로 가기로 돌아온 화면: 표시를 지우고 단추를 다시 쓸 수 있게
  window.addEventListener("pageshow", function (e) {
    if (!e.persisted) return;
    document.querySelectorAll(".busy-note").forEach(function (n) { n.remove(); });
    document.querySelectorAll("form[aria-busy]").forEach(function (f) {
      f._busy = null; f.removeAttribute("aria-busy");
      f.querySelectorAll("button").forEach(function (b) { b.disabled = false; });
    });
    document.querySelectorAll("a[data-busy]").forEach(function (a) { a._busy = null; });
  });
})();
