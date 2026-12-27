/* Tiny head script: swap no-js to has-js before first paint (CSP external). */
(function () {
  "use strict";
  var root = document.documentElement;
  if (!root) return;
  root.className = root.className.replace("no-js", "has-js");
})();
