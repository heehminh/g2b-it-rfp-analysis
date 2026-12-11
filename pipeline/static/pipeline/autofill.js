/* 초안 작성 화면: 필수값을 넣으면 나머지 칸을 타자 치듯 채움
 * - 비어 있거나, 자동으로 채운 뒤 사람이 고치지 않은 칸만 채운다 (직접 쓴 내용은 덮어쓰지 않음)
 * - 자동으로 채운 칸 이름은 hidden input(auto_fields)에 담아 보내고, 서버가 저장할 때 최종 입력값으로 다시 계산
 * - 비슷한 요구사항의 세부내용 항목을 체크 목록으로 보여 주고, 체크하면 세부내용에 넣고 끄면 뺀다
 * - Esc 또는 '바로 채우기'로 즉시 완료, 동작 줄이기 설정(prefers-reduced-motion)이면 애니메이션 없이 채움
 */
(function () {
  "use strict";

  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var TICK = 20, MAX_MS = 1800;  // 칸 하나에 최대 약 1.8초
  var PAUSE_MS = 1000;           // 이름을 쓰다 멈추면 채우기 시작

  // ------------------------------------------------------------ 타자 효과 (칸 하나씩 차례로)
  function Typer(onStart, onIdle) {
    this.queue = []; this.cur = null; this.timer = null;
    this.onStart = onStart; this.onIdle = onIdle;
  }
  Typer.prototype.add = function (el, text) {
    // 같은 칸이 이미 대기 중이면 새 값으로 교체
    this.queue = this.queue.filter(function (j) { return j.el !== el; });
    if (this.cur && this.cur.el === el) { this.cur.text = text; return; }
    this.queue.push({el: el, text: text});
    if (!this.cur) { this.onStart(); this.next(); }
  };
  Typer.prototype.next = function () {
    var self = this, job = this.queue.shift() || null;
    this.cur = job;
    if (!job) { this.onIdle(); return; }
    if (reduce || !job.text) { this.finish(); return; }
    var per = Math.max(1, Math.ceil(job.text.length / Math.floor(MAX_MS / TICK))), i = 0;
    job.el.value = "";
    job.el.classList.add("typing");
    this.timer = setInterval(function () {
      i = Math.min(job.text.length, i + per);
      job.el.value = job.text.slice(0, i);
      if (job.el.tagName === "TEXTAREA") job.el.scrollTop = job.el.scrollHeight;
      if (i >= job.text.length) self.finish();
    }, TICK);
  };
  Typer.prototype.finish = function () {
    var job = this.cur;
    if (!job) return;
    clearInterval(this.timer); this.timer = null;
    job.el.value = job.text;
    job.el.classList.remove("typing");
    this.cur = null;
    this.next();
  };
  Typer.prototype.flush = function () {  // 남은 칸까지 모두 즉시 채움
    var guard = 50;
    while (this.cur && guard--) this.finish();
  };
  Typer.prototype.has = function (el) {
    return (this.cur && this.cur.el === el) || this.queue.some(function (j) { return j.el === el; });
  };
  Typer.prototype.busy = function () { return !!this.cur; };

  function $(id) { return document.getElementById(id); }

  // 세부내용 출처 기록 (저장할 때 서버로): AI 문장을 넣었으면 'ai' 가 우선이라 덮어쓰지 않음
  function markAssist(kind) {
    var a = $("assist");
    if (a && a.value !== "ai") a.value = kind;
  }

  function node(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  // 세부내용 글에서 항목 묶음 하나를 뺌 (앞뒤 줄바꿈 하나 포함)
  function removeBlock(v, block) {
    var i = v.indexOf(block);
    if (i < 0) return v;
    var j = i + block.length;
    if (v.charAt(j) === "\n") j++;
    else if (i > 0 && v.charAt(i - 1) === "\n") i--;
    return v.slice(0, i) + v.slice(j);
  }

  // ------------------------------------------------------------ 요구사항 입력 화면
  var form = document.querySelector("form[data-autofill-url]");
  if (form) setupItemForm(form);

  function setupItemForm(form) {
    var url = form.dataset.autofillUrl;
    var csrf = form.querySelector("[name=csrfmiddlewaretoken]").value;
    var hidden = $("auto_fields"), bar = $("autofill-bar"), status = $("autofill-status");
    var skipBtn = $("autofill-skip"), againBtn = $("autofill-again"), src = $("autofill-source");
    var INPUTS = ["category", "name", "actions", "integrations", "constraints"];
    var FILL = ["definition", "output", "detail"];
    var el = {
      category: $("id_category"), name: $("id_name"), actions: $("id_actions"),
      integrations: $("id_integrations"), constraints: $("id_constraints"),
      definition: $("id_definition"), output: $("id_output"), detail: $("id_detail")
    };
    var auto = {}, seq = 0, lastKey = "", lastConverted = "", checks = [], doneMsg = "", pauseTimer = null;

    var typer = new Typer(function () {
      bar.hidden = false; skipBtn.hidden = false;
      status.textContent = "입력 중… (Esc: 바로 채우기)";
    }, function () {
      skipBtn.hidden = true;
      status.textContent = doneMsg;
      syncChecks(el.detail.value);
    });

    function sync() { hidden.value = Object.keys(auto).join(","); }
    function fillable(f) { return auto[f] || !el[f].value.trim(); }
    function markAuto(f, on) {
      if (on) { auto[f] = true; el[f].classList.add("autofilled"); }
      else { delete auto[f]; el[f].classList.remove("autofilled"); }
      sync();
    }
    function ready() { return el.name.value.trim() !== ""; }
    function inputKey() { return INPUTS.map(function (k) { return el[k].value.trim(); }).join("\u0001"); }

    function request(force, initial) {
      clearTimeout(pauseTimer);
      if (!ready()) return;
      var key = inputKey();
      if (!force && key === lastKey) return;  // 같은 입력으로 또 묻지 않음
      lastKey = key;
      var my = ++seq, body = new FormData();
      body.append("csrfmiddlewaretoken", csrf);
      INPUTS.forEach(function (k) { body.append(k, el[k].value); });
      bar.hidden = false; skipBtn.hidden = true; againBtn.hidden = false;
      status.textContent = "자동 완성 중…";
      fetch(url, {method: "POST", body: body, credentials: "same-origin", headers: {"X-CSRFToken": csrf}})
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) { if (my === seq) apply(d, initial); })
        .catch(function () {
          if (my !== seq) return;
          lastKey = "";
          status.textContent = "자동 완성을 하지 못했습니다. 직접 입력해 주세요.";
        });
    }

    function apply(d, initial) {
      typer.flush();  // 이전 결과를 치는 중이면 먼저 끝냄
      var filled = false, detailText = el.detail.value, note = null;
      ["definition", "output"].forEach(function (f) {
        if (!fillable(f)) return;
        var v = d[f] || "";
        if (!v) { if (auto[f]) { el[f].value = ""; markAuto(f, false); } return; }
        markAuto(f, true); filled = true;
        if (el[f].value !== v) typer.add(el[f], v);
      });

      var conv = d.converted || "", s = d.source || {};
      if (fillable("detail")) {
        if (d.detail) {
          markAuto("detail", true); filled = true; detailText = d.detail;
          if (el.detail.value !== d.detail) typer.add(el.detail, d.detail);
          if (s.kind === "similar") {
            note = ["세부내용은 " + s.req_id + " " + s.name + (s.part ? " 안의 관련 항목" : "") + " (" + s.title + ")에서 가져왔습니다. " +
                    "다른 사업의 문장이니 확인 후 고치세요.", "warn"];
          } else if (s.kind === "std") {
            note = ["세부내용은 표준 요구사항 사전에서 " + s.field + " 분야 " + s.n_orgs + "개 기관 제안요청서에 공통인 항목만 넣었습니다" +
                    (s.reviewed ? " (검토 완료)." : " (" + (s.status || "자동 생성") + ", 확인 후 고치세요).") + " 아래 '선택 항목'에서 더 넣을 수 있습니다.", s.reviewed ? "" : "warn"];
          } else if (s.kind === "converted") {
            note = ["'하고 싶은 것'을 문체 기준 말투로 바꿔 채웠습니다.", ""];
          }
        } else if (auto.detail) {  // 새 결과가 비었으면 이전 자동 값은 지움
          el.detail.value = ""; markAuto("detail", false); detailText = "";
        }
      } else if (conv && conv !== lastConverted && !initial) {
        // 직접 쓰거나 체크해 넣은 세부내용: 이전 변환 문장을 바꾸거나, 처음이면 맨 앞에 넣음
        // (화면을 열 때는 넣지 않음: 저장된 세부내용을 사람이 고쳤을 수 있으므로)
        var v = el.detail.value;
        if (lastConverted && v.indexOf(lastConverted) >= 0) v = v.replace(lastConverted, conv);
        else if (v.indexOf(conv) < 0) v = conv + "\n" + v;
        el.detail.value = v; detailText = v; filled = true;
        note = ["'하고 싶은 것'을 바꾼 문장을 세부내용 맨 앞에 넣었습니다. 나머지는 그대로 두었습니다.", ""];
      }
      if (conv) lastConverted = conv;

      render(d, note, detailText);
      var cands = (d.candidates || []).length;
      doneMsg = filled ? "자동으로 채웠습니다. 노란 칸은 내용을 확인하고 고쳐 주세요."
                       : "직접 입력한 칸은 그대로 두었습니다." + (cands ? " 아래 목록에서 체크하면 세부내용에 넣습니다." : "");
      if (!typer.busy()) { skipBtn.hidden = true; status.textContent = doneMsg; }
    }

    // 안내 문구 + 비슷한 요구사항의 세부내용 체크 목록
    function render(d, note, detailText) {
      src.textContent = ""; checks = [];
      if (note) src.appendChild(node("div", note[1], note[0]));
      if (d.untouched && d.untouched.length) {
        src.appendChild(node("div", "warn", "규칙에 맞지 않아 그대로 둔 구절: " + d.untouched.join(" / ")));
      }
      var cands = d.candidates || [];
      if (!cands.length) {
        // 매핑(비슷한 요구사항)이 기본, 못 찾으면 AI 보조로 안내 — AI 버튼이 없으면(꺼짐) 규칙 변환만 안내
        src.appendChild(node("div", "muted", "비슷한 요구사항 없음 — '하고 싶은 것'을 적으면 세부내용을 만들어 드립니다." +
          ($("ai-polish") ? " 문장이 어색하면 'AI로 다듬기'를 눌러 보세요 (넣은 AI 문장은 초안 화면에 '확인 필요'로 표시됩니다)." : "")));
        return;
      }
      src.appendChild(node("div", "cand-head", "표준 요구사항 사전·비슷한 요구사항의 세부내용 — 체크하면 세부내용에 넣고, 끄면 뺍니다"));
      cands.forEach(function (c, ci) {
        var box = node("details", "cand");
        if (ci === 0 || c.kind === "std") box.open = true;
        var std = c.kind === "std", kind = c.assist || "similar";
        var sum = node("summary", null, std ? c.name + " — " + c.req_id : c.req_id + " " + c.name + (c.part ? " 안의 관련 항목" : ""));
        sum.appendChild(node("span", "muted", " · " + c.title + (c.org ? " (" + c.org + ")" : "") +
                                              (std ? "" : " · 유사도 " + Math.round(c.score * 100) + "%")));
        box.appendChild(sum);
        var mine = [];
        c.items.forEach(function (block) {
          var lab = node("label", "cand-item"), cb = node("input");
          cb.type = "checkbox";
          cb.addEventListener("change", function () { toggle(block, cb.checked); if (cb.checked) markAssist(kind); });
          lab.appendChild(cb); lab.appendChild(node("span", "pre", block));
          box.appendChild(lab);
          checks.push({cb: cb, block: block}); mine.push(block);
        });
        var all = node("button", "light small", "이 요구사항 항목 모두 넣기");
        all.type = "button";
        all.addEventListener("click", function () { mine.forEach(function (b) { toggle(b, true); }); markAssist(kind); });
        box.appendChild(all);
        src.appendChild(box);
      });
      syncChecks(detailText);
    }

    function syncChecks(text) {
      checks.forEach(function (c) { c.cb.checked = text.indexOf(c.block) >= 0; });
    }

    function toggle(block, on) {
      typer.flush();
      var v = el.detail.value;
      if (on && v.indexOf(block) < 0) v = (v.trim() ? v.replace(/\s+$/, "") + "\n" : "") + block;
      if (!on) v = removeBlock(v, block);
      el.detail.value = v;
      markAuto("detail", false);  // 체크로 고른 내용은 사람이 정한 값 (저장할 때 다시 계산하지 않음)
      syncChecks(v);
    }

    // 이름: 쓰다가 1초 멈추거나 Enter, 또는 칸을 벗어나면 채움 / 나머지: 칸을 벗어나면
    el.name.addEventListener("input", function () {
      clearTimeout(pauseTimer);
      pauseTimer = setTimeout(function () { request(false); }, PAUSE_MS);
    });
    el.name.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); request(false); }  // 저장하지 않고 채우기
    });
    INPUTS.forEach(function (k) { el[k].addEventListener("change", function () { request(false); }); });

    // 사람이 고친 칸은 자동 표시를 지움
    FILL.forEach(function (f) {
      el[f].addEventListener("input", function () {
        markAuto(f, false);
        if (f === "detail") syncChecks(el.detail.value);
      });
    });

    // 치는 중인(또는 대기 중인) 칸을 누르면 바로 채움
    form.addEventListener("focusin", function (e) { if (typer.has(e.target)) typer.flush(); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && typer.busy()) { e.preventDefault(); typer.flush(); }
    });
    skipBtn.addEventListener("click", function () { typer.flush(); });
    againBtn.addEventListener("click", function () {
      if (!ready()) { el.name.focus(); return; }
      var manual = FILL.filter(function (f) { return !fillable(f); });
      if (manual.length && confirm("직접 고친 칸도 자동 완성 내용으로 다시 채울까요?")) {
        manual.forEach(function (f) { markAuto(f, true); });
      }
      request(true);
    });

    form.addEventListener("submit", function () {
      typer.flush();
      // 아직 비어 있는 칸은 서버가 저장할 때 채움
      if (ready()) FILL.forEach(function (f) { if (!el[f].value.trim()) auto[f] = true; });
      sync();
    });

    if (ready()) {
      request(false, true);  // 이미 저장한 요구사항: 빈 칸만 채우고 세부내용 후보를 보여 줌
    } else {
      bar.hidden = false; skipBtn.hidden = true; againBtn.hidden = true;
      status.textContent = "필수값(분류, 이름)을 넣으면 정의·산출정보·세부내용을 자동으로 채웁니다.";
    }
  }

  // ------------------------------------------------------------ 초안 정보 화면: 사업명 → 대상 시스템
  var draftForm = document.querySelector("form[data-draft-form]");
  if (draftForm) {
    var title = $("id_title"), system = $("id_system"), sysAuto = false;
    var SYS = /([가-힣A-Za-z0-9]*(?:시스템|플랫폼|포털|그룹웨어|ERP|홈페이지|앱))/;
    var typer2 = new Typer(function () {}, function () {});
    if (title && system) {
      title.addEventListener("change", function () {
        if (system.value.trim() && !sysAuto) return;
        var m = title.value.match(SYS);
        if (!m) return;
        sysAuto = true;
        system.classList.add("autofilled");
        typer2.add(system, m[1]);
      });
      system.addEventListener("input", function () { sysAuto = false; system.classList.remove("autofilled"); });
      system.addEventListener("focus", function () { typer2.flush(); });
      draftForm.addEventListener("submit", function () { typer2.flush(); });
    }
  }
})();
