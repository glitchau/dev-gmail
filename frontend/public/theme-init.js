// Runs before the app: apply the saved theme (default dark) so the page never flashes.
(function () {
  var pref = "dark";
  try {
    pref = localStorage.getItem("theme") || "dark";
  } catch (e) {
    /* storage blocked: keep the default */
  }
  var dark =
    pref === "dark" || (pref === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
})();
