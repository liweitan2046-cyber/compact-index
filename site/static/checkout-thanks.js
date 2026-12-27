/* Show the neutral delivery-help box when checkout returned with a non-empty
   checkout_id query value. Never reads or transmits the value anywhere else. */
(function () {
  "use strict";
  try {
    var ciCheckoutId = new URLSearchParams(location.search).get("checkout_id");
    if (ciCheckoutId && ciCheckoutId.trim()) {
      document.getElementById("checkout-thanks").hidden = false;
    }
  } catch (e) {}
})();
