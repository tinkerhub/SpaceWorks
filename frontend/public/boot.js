// Pre-paint theme (Space Works Design System docs/theming.md section 2): runs synchronously in <head>, before
// first paint, so a saved Dark choice never flashes Light. A file rather than an inline script, so a strict
// Content-Security-Policy needs no 'unsafe-inline'. components/ThemeToggle.tsx keeps both in step afterwards.
// The service worker caches scripts cache-first: bump its CACHE_NAME if this file ever changes.
(function () {
  try {
    var p = localStorage.getItem("makerspace.theme");
    var dark = p === "dark" || (p === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
    if (dark) document.documentElement.classList.add("dark");
    var m = document.querySelector('meta[name="theme-color"]');
    if (m && dark) m.setAttribute("content", "#000000");
  } catch (e) {}
})();
