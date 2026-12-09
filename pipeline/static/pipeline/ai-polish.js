/* 초안 작성 화면: 'AI로 다듬기'
 * - '하고 싶은 것'·'제약 조건'을 서버(ai_polish)에 보내면, 서버가 여러 줄을 AI 한 번 호출로 쓰면서
 *   한 줄이 끝날 때마다 JSON 한 줄씩 보냄 ({"meta"} → {"row"}… → {"done"}, 실패는 {"error"})
 * - 표는 먼저 '쓰는 중'으로 그려 두고, 받은 줄부터 채움 (전체가 끝나기를 기다리지 않음)
 * - '넣기'를 누른 것만 세부내용 끝에 글머리를 붙여 덧붙임 (저장하지 않음)
 * - 넣은 뒤에는 사람이 고친 칸으로 처리 (input 이벤트 → 자동 채우기가 덮어쓰지 않음)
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

  // 단계 0 = 항목('◦ …'), 1 = 하위 항목('  - …') — 입력한 구조 그대로
  function insert(line, level) {
    var text = level ? "  " + (meta.sub_bullet || "-") + " " + line : (meta.bullet ? meta.bullet + " " : "") + line;
    detail.value = (detail.value.trim() ? detail.value.replace(/\s+$/, "") + "\n" : "") + text;
    detail.dispatchEvent(new Event("input", {bubbles: true}));
    var assist = document.getElementById("assist");  // 저장할 때 'AI 보조'로 기록 → 초안 화면에 확인 표시
    if (assist) assist.value = "ai";
  }

  function useButton(label, onClick) {
    var b = el("button", "light small", label);
    b.type = "button";
    b.addEventListener("click", function () { onClick(b); });
    return b;
  }

  // ------------------------------------------------------------ 표: 줄마다 자리를 먼저 만들고 받은 순서대로 채움
  var meta = null, cells = [], ready = [], allBtn = null;

  function startTable(m) {
    meta = m; cells = []; ready = []; out.textContent = "";
    var table = el("table", "convert"), head = el("tr");
    ["쓴 말", "AI가 쓴 문장", ""].forEach(function (h) { head.appendChild(el("th", null, h)); });
    table.appendChild(head);
    m.originals.forEach(function (o, i) {
      var tr = el("tr"), text = el("td"), act = el("td"), sub = (m.levels || [])[i];
      tr.appendChild(el("td", sub ? "ai-sub" : null, (sub ? "└ " : "") + o));
      text.appendChild(el("span", "muted", "쓰는 중…"));
      tr.appendChild(text); tr.appendChild(act);
      table.appendChild(tr);
      cells.push({text: text, act: act});
    });
    out.appendChild(table);
  }

  function fillRow(r) {
    var c = cells[r.i - 1];
    if (!c) return;
    c.text.textContent = "";
    c.text.appendChild(el("span", null, r.sentence || "(문장을 만들지 못함)"));
    if (r.fallback) c.text.appendChild(el("span", "muted ai-src", r.reason === "tone"
      ? "AI 문장의 끝맺음이 기준 말투와 달라 규칙 기반 문장으로 바꿨습니다."
      : "AI 문장이 입력 내용을 빠뜨리거나 문법이 어긋나 규칙 기반 문장으로 바꿨습니다."));
    else if (!r.ok) c.text.appendChild(el("span", "warn ai-src", "끝맺음이 기준 문서와 다릅니다. 확인 후 고쳐 주세요."));
    if (r.example) c.text.appendChild(el("span", "muted ai-src",
      "참고한 실제 문장: " + r.example.sentence + " (" + (r.example.org ? r.example.org + " · " : "") + r.example.title + ")"));
    if (r.sentence) {
      var lv = (meta.levels || [])[r.i - 1] || 0;
      var b = useButton("넣기", function (btn) { insert(r.sentence, lv); btn.textContent = "넣음"; btn.disabled = true; });
      ready.push([b, r.sentence, r.i, lv]);
      c.act.appendChild(b);
    }
  }

  function finishTable() {
    cells.forEach(function (c) {  // 끝까지 오지 않은 줄
      if (c.text.textContent === "쓰는 중…") c.text.textContent = "(받지 못함)";
    });
    if (ready.length > 1) {
      allBtn = useButton("모두 세부내용에 넣기", function (all) {
        ready.sort(function (a, b) { return a[2] - b[2]; }).forEach(function (p) {  // 입력 순서대로
          if (!p[0].disabled) { insert(p[1], p[3]); p[0].textContent = "넣음"; p[0].disabled = true; }
        });
        all.disabled = true;
      });
      out.appendChild(allBtn);
    }
  }

  // ------------------------------------------------------------ 요청과 스트림 읽기
  run.addEventListener("click", function () {
    var fd = new FormData();
    fd.append("csrfmiddlewaretoken", form.querySelector("[name=csrfmiddlewaretoken]").value);
    ["actions", "constraints"].forEach(function (n) {
      var f = document.getElementById("id_" + n);
      fd.append(n, f ? f.value : "");
    });
    var t0 = Date.now(), got = 0, failed = false;
    function secs() { return Math.round((Date.now() - t0) / 1000); }
    run.disabled = true;
    out.textContent = "";
    status.textContent = "로컬 AI가 쓰는 중입니다…";
    var timer = setInterval(function () {
      status.textContent = "로컬 AI가 쓰는 중입니다… " + (meta ? got + "/" + meta.n + "줄 · " : "") + secs() + "초";
    }, 1000);

    function handle(msg) {
      if (msg.meta) startTable(msg.meta);
      else if (msg.row) { fillRow(msg.row); got += 1; }
      else if (msg.error) { failed = true; status.textContent = msg.error; }
      else if (msg.done) {
        finishTable();
        status.textContent = meta.n + "줄을 " + secs() + "초 동안 썼습니다 (" + meta.model + ", 말투: " + meta.style + ")." +
          (meta.skipped ? " 한 번에 " + meta.n + "줄까지만 다듬어 " + meta.skipped + "줄은 건너뛰었습니다." : "") +
          " 넣을 문장의 '넣기'를 누르세요.";
      }
    }

    fetch(box.dataset.url, {method: "POST", body: fd, credentials: "same-origin"})
      .then(function (resp) {
        var type = resp.headers.get("Content-Type") || "";
        if (type.indexOf("ndjson") < 0) {  // 시작 전에 막힌 경우: JSON 한 덩어리
          return resp.json().catch(function () { return {error: "서버 응답을 읽지 못했습니다 (" + resp.status + ")."}; })
            .then(function (d) { failed = true; status.textContent = d.error || "실패했습니다."; });
        }
        var reader = resp.body.getReader(), dec = new TextDecoder(), buf = "";
        function pump() {
          return reader.read().then(function (r) {
            if (r.value) buf += dec.decode(r.value, {stream: true});
            var parts = buf.split("\n");
            buf = parts.pop();
            parts.forEach(function (line) { if (line.trim()) handle(JSON.parse(line)); });
            if (r.done) { if (buf.trim()) handle(JSON.parse(buf)); return; }
            return pump();
          });
        }
        return pump();
      })
      .catch(function () { failed = true; status.textContent = "서버에 연결하지 못했습니다. 잠시 후 다시 시도하세요."; })
      .finally(function () {
        clearInterval(timer);
        run.disabled = false;
        if (failed && meta && cells.length) finishTable();
      });
  });
})();
