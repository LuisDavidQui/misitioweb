(function () {
  var root = document.querySelector("[data-curso-mosaic]");
  if (!root) return;

  var slides = Array.prototype.slice.call(root.querySelectorAll("[data-curso-thumb]"));
  if (!slides.length) return;

  var image = root.querySelector("[data-curso-img]");
  var caption = root.querySelector("[data-curso-caption]");
  var count = root.querySelector("[data-curso-count]");
  var pause = root.querySelector("[data-curso-pause]");
  var prev = root.querySelector("[data-curso-prev]");
  var next = root.querySelector("[data-curso-next]");
  var rail = root.querySelector(".curso-mosaic__rail");
  var index = 0;
  var timer = null;
  var userPaused = false;
  var isVisible = !("IntersectionObserver" in window);
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function total() {
    return slides.length;
  }

  function label(i) {
    return String(i + 1).padStart(2, "0") + " / " + String(total()).padStart(2, "0");
  }

  function render(i) {
    index = (i + total()) % total();
    var slide = slides[index];
    image.src = slide.getAttribute("data-src");
    image.alt = slide.getAttribute("data-alt") || "";
    if (caption) caption.textContent = slide.getAttribute("data-caption") || "";
    if (count) count.textContent = label(index);

    slides.forEach(function (thumb, n) {
      thumb.setAttribute("aria-pressed", n === index ? "true" : "false");
    });

    scrollRailToActive();
  }

  function scrollRailToActive() {
    if (!rail) return;
    var active = slides[index];
    if (!active) return;
    var railRect = rail.getBoundingClientRect();
    var activeRect = active.getBoundingClientRect();
    var target = rail.scrollLeft + (activeRect.left - railRect.left) - (rail.clientWidth - activeRect.width) / 2;
    rail.scrollTo({
      left: Math.max(0, target),
      behavior: reduceMotion ? "auto" : "smooth"
    });
  }

  function stop() {
    if (timer) {
      window.clearInterval(timer);
      timer = null;
    }
  }

  function start() {
    stop();
    if (userPaused || reduceMotion || document.hidden || !isVisible) return;
    timer = window.setInterval(function () {
      render(index + 1);
    }, 6500);
  }

  function setPauseLabel() {
    if (!pause) return;
    pause.setAttribute("aria-pressed", userPaused ? "true" : "false");
    pause.textContent = userPaused ? "Reanudar" : "Pausar";
  }

  slides.forEach(function (thumb, i) {
    thumb.addEventListener("click", function () {
      render(i);
      if (!userPaused) start();
    });
  });

  if (prev) prev.addEventListener("click", function () {
    render(index - 1);
    if (!userPaused) start();
  });

  if (next) next.addEventListener("click", function () {
    render(index + 1);
    if (!userPaused) start();
  });

  if (pause) {
    pause.addEventListener("click", function () {
      userPaused = !userPaused;
      setPauseLabel();
      if (userPaused) stop(); else start();
    });
  }

  root.addEventListener("mouseenter", stop);
  root.addEventListener("mouseleave", function () {
    if (!userPaused) start();
  });
  root.addEventListener("focusin", stop);
  root.addEventListener("focusout", function (event) {
    if (!root.contains(event.relatedTarget) && !userPaused) start();
  });

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) stop(); else if (!userPaused) start();
  });

  render(0);
  setPauseLabel();

  if ("IntersectionObserver" in window) {
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        isVisible = entry.isIntersecting;
        if (isVisible && !userPaused) start(); else stop();
      });
    }, { threshold: 0.15 });
    observer.observe(root);
  } else {
    start();
  }
})();
