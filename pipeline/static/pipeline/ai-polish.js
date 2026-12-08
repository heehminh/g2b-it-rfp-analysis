/* 초안 작성 화면: 'AI로 다듬기'
 * - '하고 싶은 것'·'제약 조건'을 서버(ai_polish)에 보내 줄마다 제안요청서 문장을 받음 (저장하지 않음)
 * - 받은 문장은 표로 보여 주고, '넣기'를 누른 것만 세부내용 끝에 글머리를 붙여 덧붙임
 * - 넣은 뒤에는 사람이 고친 칸으로 처리 (input 이벤트 → 자동 채우기가 덮어쓰지 않음)
 * - 로컬 AI 라 느리므로 기다린 시간을 보여 주고, 도는 동안 버튼을 막음
 */
(function () {
  "use strict";
  var box = document.getElementById("ai-polish");
  if (!box) return;
  var run = document.getElementById("ai-polish-run"),
      status = document.getElementById("ai-polish-status"),
      out = document.getElementById("ai-polish-out"),
      detail = document.getElementById("id_detail"),
      form = box.closest("form");

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function insert(line, bullet) {
    var text = (bullet ? bullet + " " : "") + line;
    detail.value = (detail.value.trim() ? detail.value.replace(/\s+$/, "") + "\n" : "") + text;
    detail.dispatchEvent(new Event("input", {bubbles: true}));
  }

  function useButton(label, onClick) {
    var b = el("button", "light small", label);
    b.type = "button";
    b.addEventListener("click", function () { onClick(b); });
    return b;
  }

  function render(data) {
    out.textContent = "";
    var table = el("table", "convert"), head = el("tr");
    ["쓴 말", "AI가 쓴 문장", ""].forEach(function (h) { head.appendChild(el("th", null, h)); });
    table.appendChild(head);
    var buttons = [];
    data.rows.forEach(function (r) {
      var tr = el("tr"), cell = el("td");
      tr.appendChild(el("td", null, r.original));
      cell.appendChild(el("span", null, r.sentence || "(문장을 만들지 못함)"));
      if (r.fallback) cell.appendChild(el("span", "muted ai-src", "AI 문장이 기준 말투에 맞지 않아 규칙 기반 문장으로 바꿨습니다."));
      else if (!r.ok) cell.appendChild(el("span", "warn ai-src", "끝맺음이 기준 문서와 다릅니다. 확인 후 고쳐 주세요."));
      if (r.example) cell.appendChild(el("span", "muted ai-src",
        "참고한 실제 문장: " + r.example.sentence + " (" + (r.example.org ? r.example.org + " · " : "") + r.example.title + ")"));
      tr.appendChild(cell);
      var act = el("td");
      if (r.sentence) {
        var b = useButton("넣기", function (btn) { insert(r.sentence, data.bullet); btn.textContent = "넣음"; btn.disabled = true; });
        buttons.push([b, r.sentence]);
        act.appendChild(b);
      }
      tr.appendChild(act);
      table.appendChild(tr);
    });
    out.appendChild(table);
    if (buttons.length > 1) {
      out.appendChild(useButton("모두 세부내용에 넣기", function (all) {
        buttons.forEach(function (p) {
          if (!p[0].disabled) { insert(p[1], data.bullet); p[0].textContent = "넣음"; p[0].disabled = true; }
        });
        all.disabled = true;
      }));
    }
  }

  run.addEventListener("click", function () {
    var fd = new FormData();
    fd.append("csrfmiddlewaretoken", form.querySelector("[name=csrfmiddlewaretoken]").value);
    ["actions", "constraints"].forEach(function (n) {
      var f = document.getElementById("id_" + n);
      fd.append(n, f ? f.value : "");
    });
    var t0 = Date.now();
    run.disabled = true;
    out.textContent = "";
    status.textContent = "로컬 AI가 쓰는 중입니다…";
    var timer = setInterval(function () {
      status.textContent = "로컬 AI가 쓰는 중입니다… " + Math.round((Date.now() - t0) / 1000) + "초";
    }, 1000);
    fetch(box.dataset.url, {method: "POST", body: fd, credentials: "same-origin"})
      .then(function (resp) {
        return resp.json().catch(function () { return {error: "서버 응답을 읽지 못했습니다 (" + resp.status + ")."}; });
      })
      .then(function (data) {
        if (data.error) { status.textContent = data.error; return; }
        render(data);
        var sec = Math.round((Date.now() - t0) / 1000);
        status.textContent = data.rows.length + "줄을 " + sec + "초 동안 썼습니다 (" + data.model + ", 말투: " + data.style + ")." +
          (data.skipped ? " 한 번에 " + data.rows.length + "줄까지만 다듬어 " + data.skipped + "줄은 건너뛰었습니다." : "") +
          " 넣을 문장의 '넣기'를 누르세요.";
      })
      .catch(function () { status.textContent = "서버에 연결하지 못했습니다. 잠시 후 다시 시도하세요."; })
      .finally(function () { clearInterval(timer); run.disabled = false; });
  });
})();
