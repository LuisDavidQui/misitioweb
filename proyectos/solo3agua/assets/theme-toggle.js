(function () {
  "use strict";

  var root = document.documentElement;
  var button = document.createElement("button");

  button.type = "button";
  button.className = "solo-theme-toggle";

  function icon(theme) {
    if (theme === "dark") {
      return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"></path></svg>';
    }
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8Z"></path></svg>';
  }

  function apply(theme) {
    root.setAttribute("data-theme", theme);
    var dark = theme === "dark";
    button.innerHTML = icon(theme);
    button.setAttribute("aria-pressed", dark ? "true" : "false");
    button.setAttribute("aria-label", dark ? "Activar tema claro" : "Activar tema oscuro");
    button.setAttribute("title", dark ? "Tema claro" : "Tema oscuro");
  }

  button.addEventListener("click", function () {
    var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    apply(next);
    try {
      localStorage.setItem("tema", next);
    } catch (e) {}
  });

  window.addEventListener("storage", function (event) {
    if (event.key === "tema" && (event.newValue === "dark" || event.newValue === "light")) {
      apply(event.newValue);
    }
  });

  function mount() {
    document.body.appendChild(button);
    apply(root.getAttribute("data-theme") === "dark" ? "dark" : "light");
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})();
