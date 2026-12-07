/* data-counter 가 붙은 입력칸 오른쪽 안에 '글자수/최대' (예: 3/6)를 보여 준다. */
(function () {
  "use strict";
  Array.prototype.forEach.call(document.querySelectorAll("input[data-counter][maxlength]"), function (input) {
    var max = input.getAttribute("maxlength");
    var wrap = document.createElement("span");
    wrap.className = "count-wrap";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    var out = document.createElement("span");
    out.className = "char-count";
    out.setAttribute("aria-hidden", "true");  // 칸 자체에 최대 길이가 있어 화면낭독기에는 중복
    wrap.appendChild(out);
    function show() {
      var n = input.value.length;
      out.textContent = n + "/" + max;
      out.classList.toggle("full", String(n) === max);
    }
    input.addEventListener("input", show);
    show();
  });
})();
