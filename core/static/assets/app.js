document.querySelectorAll(".counter").forEach(function (element) {
  const target = Number(element.dataset.value || 0);
  const duration = 900;
  const start = performance.now();
  function step(now) {
    const progress = Math.min((now - start) / duration, 1);
    element.textContent = String(Math.round(target * progress));
    if (progress < 1) requestAnimationFrame(step);
  }
  requestAnimationFrame(step);
});

document.querySelectorAll(".legend-toggle").forEach(function (button) {
  button.addEventListener("click", function () {
    const card = button.closest(".chart-card");
    const chart = card ? card.querySelector(".combo-chart, .heatmap-grid") : null;
    if (!chart) return;
    const active = button.getAttribute("aria-pressed") !== "true";
    button.setAttribute("aria-pressed", String(active));
    chart.classList.toggle("hide-" + button.dataset.series, !active);
  });
});

const chartTooltip = document.createElement("div");
chartTooltip.className = "chart-tooltip";
document.body.appendChild(chartTooltip);

document.querySelectorAll(".chart-card, .deck-chart").forEach(function (card) {
  card.querySelectorAll("[title]").forEach(function (element) {
    element.dataset.tip = element.getAttribute("title");
    element.removeAttribute("title");
  });
});

document.addEventListener("pointermove", function (event) {
  const target = event.target.closest ? event.target.closest("[data-tip]") : null;
  if (!target) {
    chartTooltip.classList.remove("is-visible");
    return;
  }
  chartTooltip.textContent = target.dataset.tip;
  const left = Math.min(event.clientX + 14, window.innerWidth - 280);
  const top = Math.max(10, event.clientY - 48);
  chartTooltip.style.left = Math.max(10, left) + "px";
  chartTooltip.style.top = top + "px";
  chartTooltip.classList.add("is-visible");
});

document.querySelectorAll(".factor-bar").forEach(function (bar) {
  bar.addEventListener("click", function () {
    document.querySelectorAll(".factor-bar").forEach(function (item) {
      item.classList.remove("is-selected");
    });
    bar.classList.add("is-selected");
  });
});

window.addEventListener("scroll", function () {
  chartTooltip.classList.remove("is-visible");
});
