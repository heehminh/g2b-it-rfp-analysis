/* AI 에게 묻기 (/ask/): 질문을 보내고 답을 한 줄 JSON(NDJSON)으로 받아 바로 보여 줌.
   {"meta"} 근거·모델 → {"text"} 답 조각… / {"draft"} 초안 문장 → {"check"} 근거에 없는 숫자 → {"done"} 걸린 시간. 실패 {"error"} */
(function () {
  var form = document.getElementById("ask-form");
  if (!form) return;
  var q = document.getElementById("ask-q"), go = document.getElementById("ask-go"),
      status = document.getElementById("ask-status"), out = document.getElementById("ask-out"),
      note = document.getElementById("ask-note"), answer = document.getElementById("ask-answer"),
      check = document.getElementById("ask-check"), src = document.getElementById("ask-src");

  function mode() { return form.querySelector("[name=mode]:checked").value; }

  function syncExamples() {
    form.querySelectorAll(".ask-ex").forEach(function (b) { b.hidden = b.dataset.mode !== mode(); });
    q.placeholder = mode() === "draft" ? "예: 폰으로 결재 알림 가게" : "예: RAG 가 뭐야? 제안요청서에 어떻게 쓰여?";
  }
  form.querySelectorAll("[name=mode]").forEach(function (r) { r.addEventListener("change", syncExamples); });
  form.querySelectorAll(".ask-ex button").forEach(function (b) {
    b.addEventListener("click", function () { q.value = b.textContent; q.focus(); });
  });
  q.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); form.requestSubmit(); }
  });

  function el(tag, text, attrs) {
    var n = document.createElement(tag);
    if (text != null) n.textContent = text;
    for (var k in (attrs || {})) n.setAttribute(k, attrs[k]);
    return n;
  }
  function link(item, meta) {
    var li = el("li"), a = el("a", item.title, {href: item.link, target: "_blank", rel: "noopener noreferrer"});
    li.appendChild(a);
    if (meta) li.appendChild(el("span", " " + meta, {"class": "muted"}));
    return li;
  }
  function list(title, items) {
    if (!items || !items.length) return;
    src.appendChild(el("h3", title));
    var ul = el("ul");
    items.forEach(function (li) { ul.appendChild(li); });
    src.appendChild(ul);
  }

  function showSources(s) {
    src.textContent = "";
    if (!s) return;
    src.hidden = false;
    src.appendChild(el("h3", "근거 — 업계 동향 용어 '" + s.term + "'"));
    if (s.definition) src.appendChild(el("p", s.definition + (s.def_by === "ai" ? " (로컬 AI 초안 설명)" : "")));
    var p = el("p", null, {"class": "muted"});
    p.appendChild(document.createTextNode("우리가 모은 제안요청서 중 이 말이 나온 사업 " + s.rfp_n + "건 · "));
    p.appendChild(el("a", "용어 화면에서 더 보기", {href: "/trends/term?word=" + encodeURIComponent(s.term)}));
    src.appendChild(p);
    list("이 말이 나온 사업", (s.rfp_projects || []).map(function (r) {
      var li = el("li"); li.appendChild(el("a", r.name, {href: "/projects/" + r.id + "/"})); return li;
    }));
    list("최근 기사", (s.articles || []).map(function (a) { return link(a, [a.press, a.day].filter(Boolean).join(" · ")); }));
    list("유관기관 보고서", (s.reports || []).map(function (r) { return link(r, [r.publisher, r.day].filter(Boolean).join(" · ")); }));
  }

  function showDraft(d) {
    answer.textContent = d.sentence || "(문장을 만들지 못했습니다)";
    var bits = [];
    if (d.fallback) bits.push("AI 문장이 기준에 맞지 않아 규칙으로 바꾼 문장입니다.");
    if (d.sentence && !d.ending_ok) bits.push("끝맺음이 문체 기준과 다릅니다. 고쳐 쓰세요.");
    if (bits.length) { check.hidden = false; check.textContent = bits.join(" "); }
    src.textContent = "";
    if (d.examples && d.examples.length) {
      src.hidden = false;
      list("참고한 실제 제안요청서 문장", d.examples.map(function (e) {
        var li = el("li", e.sentence); li.appendChild(el("span", " — " + [e.org, e.title].filter(Boolean).join(" · "), {"class": "muted"})); return li;
      }));
    }
  }

  function handle(ev) {
    if (ev.meta) {
      var m = ev.meta;
      if (m.mode === "draft") note.textContent = "초안 문장 · " + m.model + " · 비슷한 실제 요구사항을 찾아 문장을 쓰는 중…";
      else if (m.grounded) note.textContent = "'" + m.term + "' 자료를 근거로 답합니다 · " + m.model;
      else note.textContent = "질문에서 우리 DB 의 업계 동향 용어를 찾지 못해, AI 의 일반 지식으로만 답합니다. 틀릴 수 있습니다 · " + m.model;
      showSources(m.sources);
      status.textContent = "답을 쓰는 중…";
    } else if (ev.text) {
      answer.textContent += ev.text;
    } else if (ev.draft) {
      showDraft(ev.draft);
    } else if (ev.check) {
      check.hidden = false;
      check.textContent = "아래 문장의 숫자는 근거 자료에 없습니다. 확인하세요: " + ev.check.unsupported.join(" / ");
    } else if (ev.done) {
      status.textContent = "끝 · " + ev.done.total_seconds + "초";
    } else if (ev.error) {
      status.textContent = "";
      check.hidden = false;
      check.textContent = ev.error;
    }
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!q.value.trim()) { q.focus(); return; }
    var fd = new FormData(form);
    go.disabled = true;
    out.hidden = false;
    answer.textContent = ""; note.textContent = ""; check.hidden = true; check.textContent = "";
    src.hidden = true; src.textContent = "";
    answer.classList.add("waiting");
    status.textContent = "근거 자료를 찾는 중…";
    fetch(form.action, {method: "POST", body: fd, credentials: "same-origin"}).then(function (resp) {
      var ct = resp.headers.get("Content-Type") || "";
      if (ct.indexOf("ndjson") < 0) {
        return resp.json().then(function (j) { handle({error: j.error || ("오류 " + resp.status)}); },
                                function () { handle({error: "오류 " + resp.status}); });
      }
      var reader = resp.body.getReader(), dec = new TextDecoder(), buf = "";
      function pump() {
        return reader.read().then(function (r) {
          buf += dec.decode(r.value || new Uint8Array(), {stream: !r.done});
          var lines = buf.split("\n");
          buf = r.done ? "" : lines.pop();
          lines.forEach(function (ln) { if (ln.trim()) handle(JSON.parse(ln)); });
          if (!r.done) return pump();
        });
      }
      return pump();
    }).catch(function (err) {
      handle({error: "연결이 끊겼습니다: " + err});
    }).then(function () {
      go.disabled = false;
      answer.classList.remove("waiting");
    });
  });
  syncExamples();
})();
