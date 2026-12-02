(function () {
  var root = document.documentElement;
  var button = document.getElementById("siteThemeBtn");
  if (!button) return;

  var sun = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
  var moon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5Z"/></svg>';

  function current() {
    return root.getAttribute("data-site-theme") === "dark" ? "dark" : "light";
  }

  function paint() {
    var theme = current();
    button.innerHTML = theme === "dark" ? sun : moon;
    button.setAttribute("aria-label", theme === "dark" ? "Cambiar a modo claro" : "Cambiar a modo oscuro");
    button.setAttribute("title", theme === "dark" ? "Cambiar a modo claro" : "Cambiar a modo oscuro");
  }

  function setTheme(theme) {
    root.setAttribute("data-site-theme", theme);
    try {
      localStorage.setItem("tema", theme);
    } catch (error) {}
    paint();
  }

  button.addEventListener("click", function () {
    setTheme(current() === "dark" ? "light" : "dark");
  });

  window.addEventListener("storage", function (event) {
    if (event.key === "tema" && (event.newValue === "light" || event.newValue === "dark")) {
      root.setAttribute("data-site-theme", event.newValue);
      paint();
    }
  });

  paint();
})();
