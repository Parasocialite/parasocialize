/* vitality.js - link a Top 8 card to its node on the edition cover.
   The cover and the cards are drawn from the same eight entries, in the same
   rank order. Pointing at a card lights its node, and leaving lets it settle.
   No dependencies; a page with no cover or no cards is left alone, and
   everything still reads with scripting off. */
(function () {
  "use strict";
  var nodes = document.querySelectorAll(".viz-cover .viz-node[data-node]");
  if (!nodes.length) return;
  var byRank = {};
  nodes.forEach(function (n) { byRank[n.getAttribute("data-node")] = n; });
  var cards = document.querySelectorAll(
    ".t8card[data-rank], .t8-item[data-rank]");
  if (!cards.length) return;

  function light(rank, on) {
    var node = byRank[rank];
    if (!node) return;
    if (on) {
      node.style.filter =
        "brightness(2.1) drop-shadow(0 0 7px rgba(255,90,31,.55))";
    } else {
      node.style.filter = "";
    }
  }
  cards.forEach(function (el) {
    var rank = el.getAttribute("data-rank");
    var on = function () { light(rank, true); };
    var off = function () { light(rank, false); };
    el.addEventListener("mouseenter", on);
    el.addEventListener("mouseleave", off);
    el.addEventListener("focusin", on);
    el.addEventListener("focusout", off);
  });
})();
