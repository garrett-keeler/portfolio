// Fill the page from /content/site.json and refresh the panel from /api/metrics.
// Text is inserted with textContent, so the JSON file cannot inject HTML.

var METRICS_EVERY_MS = 10000;
var DASH = "\u2014";

function asText(value) {
  if (value === null || value === undefined) return "";
  return String(value);
}

function isTodo(value) {
  return asText(value).trim().indexOf("TODO") === 0;
}

function listOf(value) {
  return Array.isArray(value) ? value : [];
}

function safeUrl(value) {
  var raw = asText(value).trim();
  // An empty string would otherwise become the current page URL.
  if (!raw) return null;
  try {
    var parsed = new URL(raw, window.location.origin);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.href;
    }
  } catch (err) {
    return null;
  }
  return null;
}

function clearNode(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function el(tag, className, text) {
  var node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

async function loadJson(url) {
  var response = await fetch(url, { cache: "no-store" });
  if (!response.ok) throw new Error("HTTP " + response.status);
  return response.json();
}

function renderLinks(links) {
  var listEl = document.getElementById("links");
  var safe = [];
  listOf(links).forEach(function (link) {
    if (!link) return;
    var href = safeUrl(link.url);
    var label = asText(link.label).trim();
    if (!href || !label) return;
    safe.push({ href: href, label: label });
  });
  if (!safe.length) return;
  clearNode(listEl);
  safe.forEach(function (link) {
    var a = el("a", null, link.label);
    a.href = link.href;
    if (link.href.indexOf(window.location.origin) !== 0) {
      a.target = "_blank";
      a.rel = "noopener noreferrer";
    }
    var li = document.createElement("li");
    li.appendChild(a);
    listEl.appendChild(li);
  });
}

function renderSkillGroup(parent, title, items) {
  var names = listOf(items).map(asText).filter(function (item) { return item.trim(); });
  if (!names.length) return;
  parent.appendChild(el("h3", null, title));
  var ul = el("ul", "skills");
  names.forEach(function (name) {
    ul.appendChild(el("li", null, name));
  });
  parent.appendChild(ul);
}

function renderCerts(items) {
  var ul = document.getElementById("certs");
  clearNode(ul);
  listOf(items).forEach(function (item) {
    if (!item || !item.name) return;
    var li = document.createElement("li");
    var name = el("span", "cert-name", asText(item.name));
    if (item.issuer) name.appendChild(el("span", "issuer", asText(item.issuer)));
    var status = el("span", "status", asText(item.status || ""));
    if (item.status === "Earned") status.className = "status earned";
    li.appendChild(name);
    li.appendChild(status);
    ul.appendChild(li);
  });
}

function renderEducation(edu) {
  var parent = document.getElementById("education");
  clearNode(parent);
  if (!edu || typeof edu !== "object") return;
  var school = asText(edu.school);
  var since = asText(edu.since);
  if (school || since) {
    var line = school;
    if (since) line = line ? line + ", since " + since : "Since " + since;
    parent.appendChild(el("p", null, line + "."));
  }
  if (edu.program) {
    var program = el("p", isTodo(edu.program) ? "todo" : null, asText(edu.program));
    parent.appendChild(program);
  }
  var completed = listOf(edu.completed).map(asText).filter(Boolean);
  var studying = listOf(edu.studying).map(asText).filter(Boolean);
  if (completed.length) parent.appendChild(el("p", null, "Completed: " + completed.join(", ") + "."));
  if (studying.length) parent.appendChild(el("p", null, "Studying: " + studying.join(", ") + "."));
}

function renderProjects(projects) {
  var parent = document.getElementById("projects");
  clearNode(parent);
  listOf(projects).forEach(function (project) {
    if (!project) return;
    var article = el("article", "project");
    article.appendChild(el("h3", null, asText(project.name || "Project")));
    var description = asText(project.description);
    if (description) {
      article.appendChild(el("p", isTodo(description) ? "todo" : null, description));
    }
    var href = safeUrl(project.url);
    if (href) {
      var a = el("a", null, "Source");
      a.href = href;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      article.appendChild(a);
    }
    parent.appendChild(article);
  });
}

function renderSite(data) {
  var name = asText(data.name).trim() || "Garrett Keeler";
  document.title = name;
  document.getElementById("name").textContent = name;
  document.getElementById("role").textContent = asText(data.role);
  var where = asText(data.location);
  if (data.region) where = where ? where + " \u00b7 " + asText(data.region) : asText(data.region);
  document.getElementById("where").textContent = where;
  document.getElementById("looking").textContent = asText(data.availability);
  var bio = document.getElementById("bio");
  bio.textContent = asText(data.bio);
  bio.className = isTodo(data.bio) ? "todo" : "";
  var skills = data.skills || {};
  var skillsRoot = document.getElementById("skills");
  clearNode(skillsRoot);
  renderSkillGroup(skillsRoot, "Using now", skills.using);
  renderSkillGroup(skillsRoot, "Studying", skills.learning);
  renderCerts(data.certifications);
  renderEducation(data.education);
  renderProjects(data.projects);
  renderLinks(data.links);
  var footer = name;
  if (data.location) footer += " \u00b7 " + asText(data.location);
  document.getElementById("footer-name").textContent = footer;
}

function formatUptime(seconds) {
  if (seconds === null || seconds === undefined || Number.isNaN(Number(seconds))) return DASH;
  var s = Math.max(0, Math.floor(Number(seconds)));
  var days = Math.floor(s / 86400);
  var hours = Math.floor((s % 86400) / 3600);
  var mins = Math.floor((s % 3600) / 60);
  if (days > 0) return days + "d " + hours + "h";
  if (hours > 0) return hours + "h " + mins + "m";
  return mins + "m";
}

function formatLoad(load) {
  if (!Array.isArray(load) || load.length < 3) return DASH;
  return load.map(function (n) { return Number(n).toFixed(2); }).join("  ");
}

function formatTemp(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return DASH;
  return Number(value).toFixed(1) + " \u00b0C";
}

function formatMemory(mem) {
  if (!mem || mem.used_bytes === null || mem.used_bytes === undefined || mem.total_bytes === null) return DASH;
  var used = Math.round(Number(mem.used_bytes) / 1048576);
  var total = Math.round(Number(mem.total_bytes) / 1048576);
  var text = used + " / " + total + " MiB";
  if (mem.used_percent !== null && mem.used_percent !== undefined) {
    text += " \u00b7 " + Number(mem.used_percent).toFixed(1) + "%";
  }
  return text;
}

function formatCount(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return DASH;
  return Math.round(Number(value)).toLocaleString("en-US");
}

function formatBlocked(count, percent) {
  var text = formatCount(count);
  if (text === DASH) return DASH;
  if (percent === null || percent === undefined || Number.isNaN(Number(percent))) return text;
  return text + " \u00b7 " + Number(percent).toFixed(1) + "%";
}

function formatTime(iso) {
  if (!iso) return DASH;
  var date = new Date(iso);
  if (Number.isNaN(date.getTime())) return DASH;
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function setStat(id, text, title) {
  var node = document.getElementById(id);
  node.textContent = text;
  if (title) node.title = title;
  else node.removeAttribute("title");
}

function renderMetrics(data) {
  var mode = data.mode || "unavailable";
  var panel = document.getElementById("panel");
  panel.setAttribute("data-mode", mode);
  var chip = document.getElementById("mode-chip");
  var labels = { live: "Live", demo: "Demo", unavailable: "Unavailable" };
  chip.textContent = labels[mode] || "Unavailable";
  chip.setAttribute("data-mode", mode);
  document.getElementById("mode-note").textContent = asText(data.message);

  setStat("stat-temp", formatTemp(data.cpu_temp_c));
  setStat("stat-uptime", formatUptime(data.uptime_seconds));
  setStat("stat-load", formatLoad(data.load_avg));
  var hint = "1 / 5 / 15 min";
  if (data.cpu_count) hint += " \u00b7 " + data.cpu_count + " cores";
  document.getElementById("load-hint").textContent = hint;

  if (data.cpu_percent === null || data.cpu_percent === undefined) {
    if (mode === "live" || mode === "demo") {
      setStat("stat-cpu", "\u2026", "CPU use needs two readings. It shows up on the next refresh.");
    } else {
      setStat("stat-cpu", DASH);
    }
  } else {
    setStat("stat-cpu", Number(data.cpu_percent).toFixed(1) + "%");
  }

  setStat("stat-mem", formatMemory(data.memory));

  var pihole = data.pihole || {};
  document.getElementById("pihole-note").textContent = asText(pihole.message);
  setStat("stat-queries", formatCount(pihole.queries_today));
  setStat("stat-blocked", formatBlocked(pihole.ads_blocked_today, pihole.ads_blocked_percent));

  var host = data.host_model || (data.is_raspberry_pi ? "Raspberry Pi" : "Not a Raspberry Pi");
  var cached = data.cache_seconds ? "cached " + data.cache_seconds + "s" : "cached";
  document.getElementById("panel-foot").textContent =
    host + "\nupdated " + formatTime(data.collected_at) + " \u00b7 " + cached;
}

function showMetricsDown() {
  var panel = document.getElementById("panel");
  panel.setAttribute("data-mode", "unavailable");
  var chip = document.getElementById("mode-chip");
  chip.textContent = "Unavailable";
  chip.setAttribute("data-mode", "unavailable");
  document.getElementById("mode-note").textContent = "Unavailable: the metrics service did not respond.";
  ["stat-temp", "stat-uptime", "stat-load", "stat-cpu", "stat-mem", "stat-queries", "stat-blocked"].forEach(function (id) {
    setStat(id, DASH);
  });
  document.getElementById("pihole-note").textContent = "Pi-hole is unavailable.";
  document.getElementById("panel-foot").textContent = "";
}

async function loadSite() {
  try {
    renderSite(await loadJson("/content/site.json"));
  } catch (err) {
    var bio = document.getElementById("bio");
    bio.textContent = "Could not load content/site.json. If you just edited it, check that the JSON is still valid.";
    bio.className = "";
  }
}

async function loadMetrics() {
  try {
    renderMetrics(await loadJson("/api/metrics"));
  } catch (err) {
    showMetricsDown();
  }
}

loadSite();
loadMetrics();
setInterval(loadMetrics, METRICS_EVERY_MS);
