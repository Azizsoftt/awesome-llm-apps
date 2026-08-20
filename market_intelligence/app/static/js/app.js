/* ==========================================================================
 * Market Intelligence Engine - script d'interface
 *
 * Trois responsabilites :
 *   1. dessiner les graphiques Chart.js a partir des donnees deja calculees
 *      cote serveur et deposees dans les attributs `data-chart` ;
 *   2. afficher la carte Leaflet des annonces ;
 *   3. appeler l'endpoint d'analyse IA et afficher le resultat.
 *
 * Aucune donnee sensible ne transite ici : la cle API reste cote serveur.
 * ========================================================================== */

(function () {
  "use strict";

  var CURRENCY = "DH";

  var PALETTE = {
    primary: "#1b5eb8",
    primarySoft: "rgba(27, 94, 184, .18)",
    success: "#198754",
    warning: "#ffc107",
    danger: "#dc3545",
    grid: "rgba(17, 24, 39, .08)"
  };

  /* -- Utilitaires ------------------------------------------------------- */

  function readChartData(elementId) {
    var element = document.getElementById(elementId);
    if (!element) { return null; }
    var raw = element.getAttribute("data-chart");
    if (!raw) { return null; }
    try {
      return { element: element, data: JSON.parse(raw) };
    } catch (error) {
      console.warn("Donnees de graphique illisibles pour", elementId, error);
      return null;
    }
  }

  function formatMoney(value) {
    if (value === null || value === undefined || isNaN(value)) { return "-"; }
    return Math.round(value).toLocaleString("fr-FR") + " " + CURRENCY;
  }

  function escapeHtml(value) {
    // Les libelles proviennent de sources externes : ils ne sont jamais
    // injectes tels quels dans le DOM.
    return String(value === null || value === undefined ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function baseOptions(extra) {
    var options = {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { display: false } },
        y: { beginAtZero: true, grid: { color: PALETTE.grid } }
      }
    };
    return Object.assign(options, extra || {});
  }

  /* -- Graphiques -------------------------------------------------------- */

  function renderPriceDistribution() {
    var payload = readChartData("priceDistributionChart");
    if (!payload || !Array.isArray(payload.data) || payload.data.length === 0) { return; }

    new Chart(payload.element, {
      type: "bar",
      data: {
        labels: payload.data.map(function (bucket) { return bucket.label; }),
        datasets: [{
          label: "Annonces",
          data: payload.data.map(function (bucket) { return bucket.count; }),
          backgroundColor: PALETTE.primarySoft,
          borderColor: PALETTE.primary,
          borderWidth: 1,
          borderRadius: 4
        }]
      },
      options: baseOptions({
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: function (context) { return context.parsed.y + " annonce(s)"; }
            }
          }
        }
      })
    });
  }

  function renderPriceByCity() {
    var payload = readChartData("priceByCityChart");
    if (!payload || !payload.data) { return; }

    var cities = Object.keys(payload.data);
    if (cities.length === 0) { return; }

    new Chart(payload.element, {
      type: "bar",
      data: {
        labels: cities,
        datasets: [
          {
            label: "Prix moyen",
            data: cities.map(function (city) { return payload.data[city].average_price; }),
            backgroundColor: PALETTE.primarySoft,
            borderColor: PALETTE.primary,
            borderWidth: 1,
            borderRadius: 4
          },
          {
            label: "Prix median",
            data: cities.map(function (city) { return payload.data[city].median_price; }),
            backgroundColor: "rgba(25, 135, 84, .2)",
            borderColor: PALETTE.success,
            borderWidth: 1,
            borderRadius: 4
          }
        ]
      },
      options: baseOptions({
        plugins: {
          legend: { display: true, position: "bottom" },
          tooltip: {
            callbacks: {
              label: function (context) {
                return context.dataset.label + " : " + formatMoney(context.parsed.y);
              }
            }
          }
        }
      })
    });
  }

  function renderPriceHistory() {
    var payload = readChartData("priceHistoryChart");
    if (!payload || !Array.isArray(payload.data) || payload.data.length === 0) { return; }

    new Chart(payload.element, {
      type: "line",
      data: {
        labels: payload.data.map(function (point) { return point.date; }),
        datasets: [{
          label: "Prix moyen",
          data: payload.data.map(function (point) { return point.average_price; }),
          borderColor: PALETTE.primary,
          backgroundColor: PALETTE.primarySoft,
          fill: true,
          tension: .3,
          pointRadius: 2
        }]
      },
      options: baseOptions({
        scales: {
          x: { grid: { display: false } },
          y: { beginAtZero: false, grid: { color: PALETTE.grid } }
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: function (context) { return formatMoney(context.parsed.y); }
            }
          }
        }
      })
    });
  }

  function renderListingHistory() {
    var payload = readChartData("listingHistoryChart");
    if (!payload || !Array.isArray(payload.data) || payload.data.length === 0) { return; }

    new Chart(payload.element, {
      type: "line",
      data: {
        labels: payload.data.map(function (point) { return String(point.recorded_at).slice(0, 10); }),
        datasets: [{
          label: "Prix",
          data: payload.data.map(function (point) { return point.price; }),
          borderColor: PALETTE.success,
          backgroundColor: "rgba(25, 135, 84, .15)",
          fill: true,
          stepped: true,
          pointRadius: 3
        }]
      },
      options: baseOptions({
        scales: {
          x: { grid: { display: false } },
          y: { beginAtZero: false, grid: { color: PALETTE.grid } }
        }
      })
    });
  }

  function renderCompetition() {
    var payload = readChartData("competitionChart");
    if (!payload || !payload.data) { return; }

    var labels = {
      volume: "Volume",
      sellers: "Vendeurs",
      repetition: "Repetition",
      dispersion: "Prix alignes"
    };
    var keys = Object.keys(payload.data);
    if (keys.length === 0) { return; }

    new Chart(payload.element, {
      type: "radar",
      data: {
        labels: keys.map(function (key) { return labels[key] || key; }),
        datasets: [{
          label: "Concurrence",
          data: keys.map(function (key) { return payload.data[key]; }),
          backgroundColor: PALETTE.primarySoft,
          borderColor: PALETTE.primary,
          pointBackgroundColor: PALETTE.primary,
          borderWidth: 2
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { r: { suggestedMin: 0, suggestedMax: 100, ticks: { stepSize: 25 } } }
      }
    });
  }

  /* -- Carte Leaflet ----------------------------------------------------- */

  function markerClass(score) {
    if (score >= 90) { return "mi-marker-success"; }
    if (score >= 75) { return "mi-marker-primary"; }
    if (score >= 60) { return "mi-marker-info"; }
    if (score >= 40) { return "mi-marker-warning"; }
    return "mi-marker-danger";
  }

  function renderMap() {
    var container = document.getElementById("map");
    if (!container || typeof L === "undefined") { return; }

    var markers = [];
    try {
      markers = JSON.parse(container.getAttribute("data-markers") || "[]");
    } catch (error) {
      console.warn("Marqueurs illisibles", error);
      return;
    }
    if (markers.length === 0) { return; }

    var map = L.map(container).setView([markers[0].latitude, markers[0].longitude], 11);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18,
      attribution: "&copy; contributeurs OpenStreetMap"
    }).addTo(map);

    var bounds = [];
    markers.forEach(function (item) {
      if (item.latitude === null || item.longitude === null) { return; }
      var score = item.opportunity_score || 0;
      var icon = L.divIcon({
        className: "",
        html: '<span class="mi-marker ' + markerClass(score) + '"></span>',
        iconSize: [16, 16]
      });

      var popup =
        '<div class="mi-popup">' +
        '<strong>' + escapeHtml(item.title) + "</strong>" +
        '<dl class="row small mb-1 mt-2">' +
        '<dt class="col-6">Prix</dt><dd class="col-6 text-end">' + formatMoney(item.price) + "</dd>" +
        '<dt class="col-6">Ville</dt><dd class="col-6 text-end">' + escapeHtml(item.location || "-") + "</dd>" +
        '<dt class="col-6">Vendeur</dt><dd class="col-6 text-end">' + escapeHtml(item.seller_name || "-") + "</dd>" +
        '<dt class="col-6">Opportunite</dt><dd class="col-6 text-end">' + Math.round(score) + "/100</dd>" +
        "</dl>" +
        (item.id ? '<a class="btn btn-sm btn-outline-primary" href="/listing/' + encodeURIComponent(item.id) + '">Voir le detail</a>' : "") +
        "</div>";

      L.marker([item.latitude, item.longitude], { icon: icon }).addTo(map).bindPopup(popup);
      bounds.push([item.latitude, item.longitude]);
    });

    if (bounds.length > 1) {
      map.fitBounds(bounds, { padding: [30, 30] });
    }
  }

  /* -- Analyse IA -------------------------------------------------------- */

  function badgeFor(recommendation) {
    if (recommendation === "BUY") { return "success"; }
    if (recommendation === "AVOID") { return "danger"; }
    return "warning";
  }

  function listBlock(title, items) {
    if (!Array.isArray(items) || items.length === 0) { return ""; }
    var entries = items.map(function (item) {
      return "<li>" + escapeHtml(item) + "</li>";
    }).join("");
    return '<div class="mi-ai-block"><h3 class="h6">' + escapeHtml(title) +
      '</h3><ul class="mi-ai-list">' + entries + "</ul></div>";
  }

  function renderAiResult(container, payload) {
    var analysis = payload.analysis || {};
    var unavailable = analysis.ai_available === false;

    var header =
      '<div class="d-flex flex-wrap gap-2 align-items-center mb-3">' +
      '<span class="badge text-bg-' + badgeFor(analysis.recommendation) + '">' +
      escapeHtml(analysis.recommendation || "WATCH") + "</span>" +
      '<span class="badge text-bg-light border">Risque : ' + escapeHtml(analysis.risk_level || "-") + "</span>" +
      '<span class="badge text-bg-light border">Opportunite : ' + Math.round(analysis.opportunity_score || 0) + "/100</span>" +
      (analysis.competition ?
        '<span class="badge text-bg-light border">Concurrence : ' +
        escapeHtml(analysis.competition.level || "-") + "</span>" : "") +
      (payload.cached || analysis.cached ? '<span class="badge text-bg-secondary">cache</span>' : "") +
      "</div>";

    var warning = unavailable
      ? '<div class="alert alert-secondary py-2 small"><strong>AI Analysis unavailable</strong> &mdash; ' +
        "resultats issus du moteur statistique uniquement.</div>"
      : "";

    var summary = '<p class="small">' + escapeHtml(analysis.market_summary || "") + "</p>";

    var figures =
      '<div class="row g-2 small mb-3">' +
      '<div class="col-6 col-md-3"><div class="border rounded p-2">' +
      '<div class="mi-kpi-label">Achat conseille</div><div class="fw-semibold">' +
      formatMoney(analysis.recommended_buy_price) + "</div></div></div>" +
      '<div class="col-6 col-md-3"><div class="border rounded p-2">' +
      '<div class="mi-kpi-label">Revente</div><div class="fw-semibold">' +
      formatMoney(analysis.recommended_sell_price) + "</div></div></div>" +
      '<div class="col-6 col-md-3"><div class="border rounded p-2">' +
      '<div class="mi-kpi-label">Benefice</div><div class="fw-semibold">' +
      formatMoney(analysis.estimated_profit) + "</div></div></div>" +
      '<div class="col-6 col-md-3"><div class="border rounded p-2">' +
      '<div class="mi-kpi-label">ROI</div><div class="fw-semibold">' +
      (analysis.roi || 0) + " %</div></div></div>" +
      "</div>";

    container.innerHTML =
      header + warning + summary + figures +
      listBlock("Analyse", analysis.reasoning) +
      listBlock("Risques", analysis.risks) +
      listBlock("Conseils", analysis.advice);
  }

  function bindAiButtons() {
    var buttons = document.querySelectorAll(".js-ai-analysis");
    if (buttons.length === 0) { return; }

    Array.prototype.forEach.call(buttons, function (button) {
      button.addEventListener("click", function () {
        var container = document.getElementById("aiResult");
        if (!container) { return; }

        var analysisId = parseInt(button.getAttribute("data-analysis-id"), 10);
        if (!analysisId) { return; }

        button.disabled = true;
        var original = button.innerHTML;
        button.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Analyse...';
        container.innerHTML = '<p class="small text-body-secondary">Analyse en cours...</p>';

        var body = { analysis_id: analysisId, force_refresh: false };
        // Les couts saisis lors de la recherche sont transmis pour que l'IA
        // commente exactement la rentabilite affichee a l'ecran.
        [
          ["purchaseCost", "purchase_cost"],
          ["transportCost", "transport_cost"],
          ["repairCost", "repair_cost"],
          ["otherCosts", "other_costs"]
        ].forEach(function (pair) {
          var value = parseFloat(button.dataset[pair[0]]);
          if (!isNaN(value)) { body[pair[1]] = value; }
        });

        fetch("/api/analysis/ai", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Accept": "application/json" },
          body: JSON.stringify(body)
        })
          .then(function (response) {
            if (!response.ok) { throw new Error("HTTP " + response.status); }
            return response.json();
          })
          .then(function (payload) { renderAiResult(container, payload); })
          .catch(function (error) {
            container.innerHTML =
              '<div class="alert alert-warning py-2 small mb-0"><strong>AI Analysis unavailable</strong> &mdash; ' +
              escapeHtml(error.message) + "</div>";
          })
          .then(function () {
            button.disabled = false;
            button.innerHTML = original;
          });
      });
    });
  }

  /* -- Validation du formulaire ------------------------------------------ */

  function bindSearchForm() {
    var form = document.getElementById("searchForm");
    if (!form) { return; }

    form.addEventListener("submit", function (event) {
      var min = parseFloat(document.getElementById("min_price").value);
      var max = parseFloat(document.getElementById("max_price").value);
      if (!isNaN(min) && !isNaN(max) && min > max) {
        event.preventDefault();
        window.alert("Le prix minimum ne peut pas depasser le prix maximum.");
      }
    });
  }

  /* -- Initialisation ---------------------------------------------------- */

  document.addEventListener("DOMContentLoaded", function () {
    if (typeof Chart !== "undefined") {
      Chart.defaults.font.family =
        'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';
      renderPriceDistribution();
      renderPriceByCity();
      renderPriceHistory();
      renderListingHistory();
      renderCompetition();
    }
    renderMap();
    bindAiButtons();
    bindSearchForm();
  });
})();
