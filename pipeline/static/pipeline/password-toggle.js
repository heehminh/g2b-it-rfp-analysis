/* 비밀번호 칸마다 '눈' 버튼을 붙여, 지금까지 친 글자를 보거나 다시 가린다.
 * 모든 input[type=password] 에 자동으로 붙는다. 서버로 보내는 값은 그대로이고, 보기만 바꾼다. */
(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";

  function icon(off) {  // 같은 굵기의 선으로 그린 눈 / 빗금 친 눈
    var svg = document.createElementNS(NS, "svg");
    ["width", "height"].forEach(function (a) { svg.setAttribute(a, "20"); });
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.8");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    var paths = ["M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"];
    var shape = document.createElementNS(NS, "path");
    shape.setAttribute("d", paths[0]);
    svg.appendChild(shape);
    var pupil = document.createElementNS(NS, "circle");
    pupil.setAttribute("cx", "12"); pupil.setAttribute("cy", "12"); pupil.setAttribute("r", "3");
    svg.appendChild(pupil);
    if (off) {
      var slash = document.createElementNS(NS, "path");
      slash.setAttribute("d", "M4 4l16 16");
      svg.appendChild(slash);
    }
    return svg;
  }

  function enhance(input) {
    if (input.dataset.pwToggle) return;
    input.dataset.pwToggle = "1";
    var wrap = document.createElement("span");
    wrap.className = "pw-wrap";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);

    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "pw-toggle";
    btn.setAttribute("aria-label", "비밀번호 보기");
    btn.setAttribute("aria-pressed", "false");
    btn.appendChild(icon(false));
    btn.addEventListener("click", function () {
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.setAttribute("aria-pressed", show ? "true" : "false");
      btn.replaceChild(icon(show), btn.firstChild);
    });
    wrap.appendChild(btn);
  }

  Array.prototype.forEach.call(document.querySelectorAll("input[type=password]"), enhance);
})();
