/* data-busy 가 붙은 폼: 파일을 골라 보내면 응답이 올 때까지 '올리는 중' 표시와 지난 시간을 보여 주고 단추를 막는다.
   (큰 PDF 는 글 꺼내기·요구사항 찾기에 20~30초 걸려 화면이 멈춘 것처럼 보임. 파일이 없으면 아무것도 안 함) */
(function () {
  "use strict";
  Array.prototype.forEach.call(document.querySelectorAll("form[data-busy]"), function (form) {
    var note = null, timer = null;
    function reset() {
      if (timer) clearInterval(timer);
      if (note) note.remove();
      note = timer = null;
      form.querySelectorAll("button").forEach(function (b) { b.disabled = false; });
      form.removeAttribute("aria-busy");
    }
    form.addEventListener("submit", function (e) {
      if (e.defaultPrevented || note) return;
      var files = Array.prototype.some.call(form.querySelectorAll("input[type=file]"),
                                            function (i) { return i.files && i.files.length; });
      if (!files) return;
      note = document.createElement("p");
      note.className = "busy-note";
      note.setAttribute("role", "status");
      note.innerHTML = '<span class="spin" aria-hidden="true"></span> <b>파일을 올리는 중입니다</b> ' +
        '<span class="muted">글을 꺼내고 요구사항을 찾습니다. 큰 PDF 는 30초쯤 걸리니 창을 닫지 말고 기다려 주세요. ' +
        '<span data-sec aria-hidden="true"></span></span>';
      var at = (e.submitter && e.submitter.parentNode) || form;
      at.parentNode.insertBefore(note, at.nextSibling);
      var start = Date.now(), sec = note.querySelector("[data-sec]");
      timer = setInterval(function () { sec.textContent = Math.round((Date.now() - start) / 1000) + "초"; }, 1000);
      form.setAttribute("aria-busy", "true");
      // 바로 막으면 누른 단추의 name·value 가 빠져 전송됨 → 보낸 뒤에 막음 (두 번 누르기 방지)
      setTimeout(function () { form.querySelectorAll("button").forEach(function (b) { b.disabled = true; }); }, 0);
    });
    window.addEventListener("pageshow", function (e) { if (e.persisted) reset(); });   // 뒤로 가기로 돌아온 화면
  });
})();
