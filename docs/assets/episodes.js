(function () {
  "use strict";

  var jsonUrl = window.__EPISODES_JSON_URL__;
  var feedUrl = window.__PODCAST_FEED_URL__ || "";

  function escapeHtml(s) {
    if (s == null) return "";
    var d = document.createElement("div");
    d.textContent = String(s);
    return d.innerHTML;
  }

  function formatDuration(seconds) {
    if (seconds == null || typeof seconds !== "number") return "";
    var mins = Math.floor(seconds / 60);
    var secs = seconds % 60;
    if (secs > 0) return mins + " min " + secs + " s";
    return mins + " min";
  }

  function parsePubDate(ep) {
    var p = ep.pub_date;
    if (!p || typeof p !== "string") return 0;
    var t = Date.parse(p);
    return isNaN(t) ? 0 : t;
  }

  function formatEpisodeDate(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    return d.toLocaleDateString("pt-PT", {
      day: "numeric",
      month: "long",
      year: "numeric",
    });
  }

  function renderArticles(articles) {
    if (!articles || !articles.length) return "";
    var h =
      '<section class="articles-section" aria-label="Notícias deste episódio">' +
      '<details class="articles-details">' +
      '<summary class="articles-summary">Ver notícias (' +
      articles.length +
      ")</summary>" +
      '<ul class="articles-list">';
    var prevCat = "";
    for (var i = 0; i < articles.length; i++) {
      var art = articles[i] || {};
      var cat = (art.category || "").trim();
      if (cat && cat !== prevCat) {
        h += '<li class="category-heading">' + escapeHtml(cat) + "</li>";
        prevCat = cat;
      }
      var title = escapeHtml(art.title || "");
      var url = (art.url || "").trim();
      if (url) {
        h +=
          '<li><a href="' +
          escapeHtml(url) +
          '" rel="noopener noreferrer">' +
          title +
          "</a></li>";
      } else {
        h += "<li>" + title + "</li>";
      }
    }
    h += "</ul></details></section>";
    return h;
  }

  function renderEpisode(ep) {
    var title = escapeHtml(ep.title || "");
    var url = (ep.url || "").trim();
    var titleHtml = url
      ? '<a href="' + escapeHtml(url) + '">' + title + "</a>"
      : title;
    var pub = ep.pub_date || "";
    var dateStr = formatEpisodeDate(pub);
    var metaParts = [];
    if (pub) {
      metaParts.push(
        '<span class="episode-date" data-date="' +
          escapeHtml(pub) +
          '">' +
          escapeHtml(dateStr) +
          "</span>"
      );
    }
    var dur = formatDuration(ep.duration_seconds);
    if (dur) metaParts.push("<span>" + escapeHtml(dur) + "</span>");
    var desc = (ep.description || "").trim();
    var descHtml = desc ? '<p class="episode-desc">' + escapeHtml(desc) + "</p>" : "";
    var metaHtml =
      metaParts.length > 0
        ? '<p class="episode-meta">' + metaParts.join("") + "</p>"
        : "";
    return (
      '<article class="episode">' +
      "<h2>" +
      titleHtml +
      "</h2>" +
      metaHtml +
      descHtml +
      renderArticles(ep.articles) +
      "</article>"
    );
  }

  var root = document.getElementById("episodes-root");
  var loading = document.getElementById("episodes-loading");
  var errEl = document.getElementById("episodes-error");

  if (!jsonUrl || !root) return;

  function showError(msg) {
    if (loading) loading.style.display = "none";
    if (errEl) {
      errEl.style.display = "block";
      errEl.innerHTML =
        escapeHtml(msg) +
        (feedUrl
          ? ' <a href="' +
            escapeHtml(feedUrl) +
            '">Subscrever (RSS)</a>'
          : "");
    }
    root.innerHTML = "";
  }

  fetch(jsonUrl)
    .then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    })
    .then(function (data) {
      if (!Array.isArray(data)) throw new Error("Resposta inválida");
      if (loading) loading.style.display = "none";
      if (errEl) errEl.style.display = "none";
      if (data.length === 0) {
        root.innerHTML = "<p>Nenhum episódio disponível.</p>";
        return;
      }
      data.sort(function (a, b) {
        return parsePubDate(b) - parsePubDate(a);
      });
      root.innerHTML = data.map(renderEpisode).join("");
      root.querySelectorAll(".episode-date[data-date]").forEach(function (el) {
        var raw = el.getAttribute("data-date");
        if (!raw) return;
        var d = new Date(raw);
        if (!isNaN(d.getTime())) {
          el.textContent = d.toLocaleDateString("pt-PT", {
            day: "numeric",
            month: "long",
            year: "numeric",
          });
        }
      });
    })
    .catch(function () {
      showError("Não foi possível carregar a lista de episódios.");
    });
})();
