const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const state = {
  manifest: null,
  season: null,
  logs: null,
  day: null,
  view: "board",
  date: null,
  query: "",
  team: "",
  sort: "pts",
  minimum: 5,
  playerId: "",
  openKey: "",
  showAll: false,
  chart: "",
  stars: 0,
  scrollChart: false,
  folded: {},
  liveDays: {},
  checking: false,
  shares: null,
  shareTab: "charts",
  shareStat: "pts",
  sharePlayerOn: {},
  playerIndex: null,
  lookups: null,
  record: null,
  anchorOpen: "",
  mapCode: "pts",
  anchorAll: {},
  boardShut: {},
  heroOpen: true,
  heroFolds: {},
  mapOpen: {},
  researchOpen: {},
  chatgpt: null,
};

const CHART_CODES = new Set(["pts", "reb", "ast", "fg3m", "fg3a", "pra", "stl", "blk", "dd", "first", "min"]);
const STAR_CODES = new Set(["pts", "reb", "ast", "fg3m", "pra", "stl", "blk"]);

const app = document.querySelector("#app");
const tools = document.querySelector("#tools");
const dates = document.querySelector("#dates");

document.querySelectorAll("#tabs button").forEach((button) => {
  button.addEventListener("click", () => visit(button.dataset.view));
});
document.querySelector("#theme").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("propcomp-theme", next);
  paintThemeButton();
  if (state.view === "player" && state.logs && state.season) paintPlayer();
  else if (state.view === "board" && state.day) paintBoard();
});
document.querySelector("#copy").addEventListener("click", () => copyLink());
document.querySelector("#refresh").addEventListener("click", () => refreshNow());
window.addEventListener("popstate", queueRestore);
window.addEventListener("hashchange", queueRestore);
paintThemeButton();

boot().catch((error) => {
  app.textContent = `The board could not load. ${error.message}`;
});

let restoring = false;
let restoreFrame = 0;

function queueRestore() {
  cancelAnimationFrame(restoreFrame);
  restoreFrame = requestAnimationFrame(() => {
    restore().catch((error) => {
      app.textContent = `The board could not load. ${error.message}`;
    });
  });
}

function paintThemeButton() {
  const button = document.querySelector("#theme");
  const dark = document.documentElement.dataset.theme !== "light";
  button.textContent = dark ? "Light" : "Dark";
  button.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
}

async function copyLink() {
  const button = document.querySelector("#copy");
  try {
    await navigator.clipboard.writeText(location.href);
    button.textContent = "Copied";
  } catch (error) {
    button.textContent = "Copy the address";
  }
  setTimeout(() => {
    button.textContent = "Copy link";
  }, 1200);
}

async function boot() {
  state.manifest = await fetchJson("data/manifest.json", true);
  readPlace();
  if (!state.date) {
    const today = state.manifest.today || "";
    const upcoming = state.manifest.dates.find((item) => item.date >= today && item.games);
    state.date = (upcoming || state.manifest.dates[state.manifest.dates.length - 1]).date;
  }
  history.replaceState({ propcomp: true }, "", place());
  state.checking = true;
  const refreshed = refreshOpenSlates();
  paintChrome();
  await setView(state.view);
  refreshed.catch(() => {});
  watchForPublish();
}

// The board is republished about every half hour. Look for a newer publish when the page
// comes back to the front and every few minutes while it stays open, then swap the data in place.
const PUBLISH_CHECK_MS = 3 * 60 * 1000;
const publishCheck = { busy: false, last: Date.now() };

function watchForPublish() {
  setInterval(() => checkPublish(), PUBLISH_CHECK_MS);
  document.addEventListener("visibilitychange", () => checkPublish());
  window.addEventListener("focus", () => checkPublish());
  window.addEventListener("online", () => checkPublish(true));
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) checkPublish(true);
  });
}

// Resolves true when a newer publish was loaded.
async function checkPublish(force) {
  if (publishCheck.busy || !state.manifest) return false;
  if (!force && (document.hidden || Date.now() - publishCheck.last < 60 * 1000)) return false;
  publishCheck.busy = true;
  try {
    const latest = await fetchJson("data/manifest.json", true);
    publishCheck.last = Date.now();
    if (latest.generated_at === state.manifest.generated_at) {
      paintMeta();
      return false;
    }
    await adoptPublish(latest);
    return true;
  } catch (error) {
    return false;
  } finally {
    publishCheck.busy = false;
  }
}

async function adoptPublish(manifest) {
  const [logs, season, record, shares, chatgpt] = await Promise.all([
    fetchJson("data/logs.json", true),
    fetchJson("data/season.json", true),
    fetchJson("data/anchor.json", true).catch(() => null),
    state.shares ? fetchJson("data/shares.json", true).catch(() => state.shares) : null,
    fetchJson("data/chatgpt_findings.json", true).catch(() => state.chatgpt),
  ]);
  state.manifest = manifest;
  state.logs = logs;
  state.season = season;
  state.record = record;
  state.shares = shares;
  state.chatgpt = chatgpt;
  state.lookups = null;
  state.playerIndex = null;
  state.liveDays = {};
  paintChrome();
  if (state.view === "season") paintSeason();
  if (state.view === "shares") paintShares();
  await refreshOpenSlates();
}

async function refreshNow() {
  const button = document.querySelector("#refresh");
  button.disabled = true;
  button.textContent = "Checking";
  const fresh = await checkPublish(true);
  if (!fresh) await refreshOpenSlates().catch(() => {});
  button.textContent = fresh ? "Updated" : "Up to date";
  setTimeout(() => {
    button.textContent = "Refresh";
    button.disabled = false;
  }, 1500);
}

function knownDate(date) {
  return state.manifest.dates.some((item) => item.date === date);
}

function readPlace() {
  const raw = location.hash.replace(/^#/, "");
  if (!raw) {
    state.view = "board";
    state.chart = "";
    return;
  }
  if (raw.startsWith("/")) {
    readPath(raw);
    return;
  }
  const params = new URLSearchParams(raw);
  const requested = params.get("d");
  if (knownDate(requested)) state.date = requested;
  const view = params.get("v");
  state.view = view === "season" || view === "player" || view === "shares" ? view : "board";
  state.playerId = params.get("p") || "";
  state.chart = CHART_CODES.has(params.get("c")) ? params.get("c") : "";
  readFilters(params);
  state.scrollChart = Boolean(state.chart);
}

function readPath(raw) {
  const [path, query = ""] = raw.split("?");
  const parts = path.split("/").filter(Boolean);
  const params = new URLSearchParams(query);
  const head = parts[0];
  state.chart = "";
  if (head === "season") {
    state.view = "season";
  } else if (head === "shares") {
    state.view = "shares";
    if (parts[1] === "links" || parts[1] === "opp" || parts[1] === "absorb" || parts[1] === "proj" || parts[1] === "findings" || parts[1] === "charts") {
      state.shareTab = parts[1];
    }
  } else if (head === "player") {
    state.view = "player";
    state.playerId = parts[1] || "";
    state.chart = CHART_CODES.has(parts[2]) ? parts[2] : "";
  } else {
    state.view = "board";
    if (knownDate(parts[1])) state.date = parts[1];
  }
  readFilters(params);
  state.scrollChart = Boolean(state.chart);
}

function readFilters(params) {
  state.query = params.get("q") || "";
  state.team = params.get("team") || "";
  const stars = Number(params.get("stars"));
  state.stars = stars === 1 || stars === 2 || stars === 3 ? stars : 0;
  if (params.get("sort")) state.sort = params.get("sort");
  if (params.get("min")) state.minimum = Number(params.get("min")) || state.minimum;
}

function place() {
  const params = new URLSearchParams();
  if (state.view !== "player") {
    if (state.query) params.set("q", state.query);
    if (state.team) params.set("team", state.team);
  }
  if (state.view === "board" && state.stars) params.set("stars", String(state.stars));
  if (state.view === "season") {
    if (state.sort && state.sort !== "pts") params.set("sort", state.sort);
    if (state.minimum !== 5) params.set("min", String(state.minimum));
  }
  let path = "/board";
  if (state.view === "season") path = "/season";
  else if (state.view === "shares") path = `/shares/${state.shareTab || "charts"}`;
  else if (state.view === "player") {
    path = state.playerId ? `/player/${state.playerId}` : "/player";
    if (state.playerId && state.chart) path += `/${state.chart}`;
  } else if (state.date) path = `/board/${state.date}`;
  const query = params.toString();
  return `#${path}${query ? `?${query}` : ""}`;
}

function remember(replace) {
  if (restoring) return;
  const next = place();
  if (next === location.hash) return;
  const data = { propcomp: true };
  if (replace) history.replaceState(data, "", next);
  else history.pushState(data, "", next);
}

async function restore() {
  if (!state.manifest) return;
  restoring = true;
  readPlace();
  paintChrome();
  await setView(state.view);
  restoring = false;
}

async function visit(view) {
  state.view = view;
  remember();
  await setView(view);
}

async function setView(view) {
  state.view = view;
  document.querySelectorAll("#tabs button").forEach((button) => {
    button.classList.toggle("on", button.dataset.view === view);
  });
  dates.hidden = view === "season" || view === "player" || view === "shares";
  centerDate();
  if (view === "board") await showBoard();
  if (view === "season") await showSeason();
  if (view === "player") await showPlayer();
  if (view === "shares") await showShares();
}

function paintChrome() {
  document.querySelector("#title").textContent = `${state.manifest.season} player props`;
  paintMeta();
  document.querySelector("#foot").textContent = `${state.manifest.source}. The two prices on a total are the two sides of the number. ESPN does not label which one is the over. Players who did not play are void. Past slates stay on this site. Opening the board checks today and the next two days, then fills any lines posted since the last publish. While it stays open it looks for a newer publish every few minutes and loads it in place.`;
  dates.replaceChildren();
  state.manifest.dates.forEach((item) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = shortDate(item.date);
    button.title = `${item.games} game${item.games === 1 ? "" : "s"}`;
    button.classList.toggle("on", item.date === state.date);
    if (item.scheduled) button.classList.add("soon");
    button.addEventListener("click", () => selectDate(item.date));
    dates.appendChild(button);
  });
  centerDate();
}

// Keeps the chosen date in the middle of the strip without moving the page.
function centerDate() {
  const current = dates.querySelector(".on");
  if (!current || dates.hidden) return;
  const offset = current.getBoundingClientRect().left - dates.getBoundingClientRect().left;
  dates.scrollLeft += offset - (dates.clientWidth - current.offsetWidth) / 2;
}

async function selectDate(date) {
  state.date = date;
  state.openKey = "";
  state.view = "board";
  remember();
  paintChrome();
  await setView("board");
}

async function showBoard() {
  tools.replaceChildren();
  tools.append(
    labeled("Player", input(state.query, "Search a player", (value) => {
      state.query = value;
      remember(true);
      paintBoard();
    })),
    labeled("Team", teamSelect()),
    labeled("Stars", select([["0", "Any"], ["1", "1+"], ["2", "2+"], ["3", "3+"]], String(state.stars || 0), (value) => {
      state.stars = Number(value);
      remember();
      paintBoard();
    }), "wide"),
    toggle("Show every line", state.showAll, (checked) => {
      state.showAll = checked;
      paintBoard();
    }),
  );
  app.textContent = "Loading this slate.";
  const date = state.date;
  const logsPromise = state.logs ? Promise.resolve(state.logs) : fetchJson("data/logs.json");
  const recordPromise = state.record ? Promise.resolve(state.record) : fetchJson("data/anchor.json").catch(() => null);
  const findingsPromise = state.chatgpt ? Promise.resolve(state.chatgpt) : fetchJson("data/chatgpt_findings.json").catch(() => null);
  const loaded = state.liveDays[date] || await fetchJson(`data/days/${date}.json`);
  const logs = await logsPromise;
  const record = await recordPromise;
  const findings = await findingsPromise;
  if (state.date !== date || state.view !== "board") return;
  state.logs = logs;
  state.record = record;
  state.chatgpt = findings;
  if (!state.liveDays[date]) state.liveDays[date] = loaded;
  state.day = state.liveDays[date];
  paintBoard();
}

function captureBoardChrome() {
  const y = window.scrollY;
  const shell = document.querySelector("details.hero-shell");
  if (shell) {
    state.heroOpen = shell.open;
    shell.querySelectorAll("details[data-fold]").forEach((node) => {
      state.heroFolds[node.dataset.fold] = node.open;
    });
  }
  document.querySelectorAll("details[data-map]").forEach((node) => {
    state.mapOpen[node.dataset.map] = node.open;
  });
  document.querySelectorAll("details[data-research]").forEach((node) => {
    state.researchOpen[node.dataset.research] = node.open;
  });
  const gates = document.querySelector("details.card-block:not(.chatgpt-block)");
  if (gates) state.heroFolds.gates = gates.open;
  const chatgpt = document.querySelector("details[data-fold='chatgpt']");
  if (chatgpt) state.heroFolds.chatgpt = chatgpt.open;
  return y;
}

function restoreBoardChrome(y) {
  const shell = document.querySelector("details.hero-shell");
  if (shell) {
    shell.open = state.heroOpen !== false;
    shell.querySelectorAll("details[data-fold]").forEach((node) => {
      if (state.heroFolds[node.dataset.fold] != null) node.open = state.heroFolds[node.dataset.fold];
    });
  }
  document.querySelectorAll("details[data-map]").forEach((node) => {
    node.open = Boolean(state.mapOpen[node.dataset.map]);
  });
  document.querySelectorAll("details[data-research]").forEach((node) => {
    node.open = Boolean(state.researchOpen[node.dataset.research]);
  });
  const gates = document.querySelector("details.card-block:not(.chatgpt-block)");
  if (gates && state.heroFolds.gates != null) gates.open = state.heroFolds.gates;
  const chatgpt = document.querySelector("details[data-fold='chatgpt']");
  if (chatgpt) chatgpt.open = Boolean(state.heroFolds.chatgpt);
  window.scrollTo(0, y);
}

function paintBoard() {
  const y = captureBoardChrome();
  const core = state.manifest.core;
  const coreCodes = new Set(core.map((market) => market.code));
  app.replaceChildren();
  const games = (state.day && state.day.games) || [];
  paintMeta();
  if (!games.length) {
    app.textContent = "No games on this slate.";
    restoreBoardChrome(y);
    return;
  }
  const folded = foldedSet();
  const bar = document.createElement("div");
  bar.className = "slate-bar";
  const heading = document.createElement("h2");
  heading.textContent = longDate(state.date);
  const count = document.createElement("p");
  count.className = "slate-count";
  count.textContent = `${games.length} game${games.length === 1 ? "" : "s"}`;
  const actions = document.createElement("div");
  actions.className = "slate-actions";
  actions.append(
    textButton("Collapse all", () => foldGames(games, true)),
    textButton("Expand all", () => foldGames(games, false)),
  );
  bar.append(heading, count, actions);
  app.append(bar);
  const anchorGames = (state.day && state.day.anchor && state.day.anchor.games) || {};
  const topBits = [];
  if (state.day && (state.day.anchor || state.day.challenge)) topBits.push(anchorHero(state.day, state.record));
  if (state.day && state.day.card) topBits.push(clearGatesPanel(state.day.card));
  if (state.chatgpt) topBits.push(chatgptPanel(state.chatgpt));
  if (topBits.length) app.append(heroShell(topBits));
  const gamesTitle = document.createElement("div");
  gamesTitle.className = "section-title";
  const gamesHeading = document.createElement("h2");
  gamesHeading.textContent = "Games";
  const gamesNote = document.createElement("p");
  gamesNote.textContent = "Script, who leads each team, and a coverage map of every ladder. Tap a name for the detail. On the full board green hit, red missed, a star cleared every gate.";
  gamesTitle.append(gamesHeading, gamesNote);
  app.append(gamesTitle);
  let visible = 0;
  games.forEach((game) => {
    const rows = game.rows.filter((row) => matches(row));
    if (!rows.length && (state.query || state.team || state.stars)) return;
    visible += 1;
    const open = !folded.has(game.id);
    const article = document.createElement("article");
    article.className = open ? "game" : "game shut";
    const toggleRow = document.createElement("button");
    toggleRow.type = "button";
    toggleRow.className = "game-toggle";
    toggleRow.setAttribute("aria-expanded", open ? "true" : "false");
    const title = document.createElement("h2");
    title.textContent = `${game.away} at ${game.home}`;
    const meta = document.createElement("p");
    meta.className = "meta";
    meta.textContent = gameMeta(game);
    const titles = document.createElement("span");
    titles.className = "game-titles";
    titles.append(title, meta);
    toggleRow.append(titles);
    toggleRow.addEventListener("click", () => {
      if (folded.has(game.id)) folded.delete(game.id);
      else folded.add(game.id);
      paintBoard();
    });
    const body = document.createElement("div");
    body.className = "game-body";
    body.hidden = !open;
    article.append(toggleRow, body);
    if (open && anchorGames[game.id]) body.append(anchorGame(game, anchorGames[game.id]));
    if (!gameHasLines(game)) {
      const empty = document.createElement("p");
      empty.textContent = lineStatus(game);
      body.append(empty);
      if (!game.rows.length) {
        app.append(article);
        return;
      }
    }
    const table = document.createElement("table");
    const head = document.createElement("tr");
    addCell(head, "th", "Player").classList.add("sticky");
    core.forEach((market) => addCell(head, "th", market.label));
    const thead = document.createElement("thead");
    thead.append(head);
    const tbody = document.createElement("tbody");
    const ordered = (rows.length ? rows : game.rows).slice().sort((left, right) => {
      if (game.status === "final" || game.status === "live") return 0;
      return orderKey(left, game) - orderKey(right, game) || left.name.localeCompare(right.name);
    });
    ordered.forEach((row) => {
      const tr = document.createElement("tr");
      if (row.avail === "out") tr.classList.add("out");
      if (row.avail === "risk") tr.classList.add("risk");
      const name = addCell(tr, "td", "");
      name.classList.add("name");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = `${row.team} ${row.name}`;
      button.addEventListener("click", () => openPlayer(row.id));
      if (game.status !== "final" && row.role === "starter") addTag(button, "START", "start");
      if (row.avail === "out") addTag(button, "OUT", "out", row.avail_note);
      if (row.avail === "risk") addTag(button, row.avail_label || "RISK", "risk", row.avail_note);
      name.append(button);
      const indexed = indexMain(row.props);
      core.forEach((market) => {
        const prop = indexed.get(market.code);
        fillCell(addCell(tr, "td", ""), prop, starReason(row, prop));
      });
      const extras = row.props.filter((prop) => prop.k === "milestone" || !coreCodes.has(prop.c));
      const key = `${game.id}:${row.id}`;
      if (extras.length) {
        tr.addEventListener("click", (event) => {
          if (event.target.closest("button")) return;
          state.openKey = state.openKey === key ? "" : key;
          if (!state.showAll) paintBoard();
        });
      }
      tbody.append(tr);
      if (extras.length && (state.showAll || state.openKey === key)) {
        const extraRow = document.createElement("tr");
        const cell = addCell(extraRow, "td", "");
        cell.colSpan = core.length + 1;
        cell.append(extraGrid(extras));
        tbody.append(extraRow);
      }
    });
    const wrap = document.createElement("div");
    wrap.className = "table-wrap";
    table.append(thead, tbody);
    wrap.append(table);
    const full = document.createElement("details");
    full.className = "board-toggle";
    full.open = !state.boardShut[game.id];
    const fullTitle = document.createElement("summary");
    fullTitle.textContent = "Full board: every player and line";
    full.append(fullTitle, wrap);
    full.addEventListener("toggle", () => {
      state.boardShut[game.id] = !full.open;
    });
    body.append(full);
    app.append(article);
  });
  if (!visible) {
    const empty = document.createElement("p");
    empty.textContent = "No players match that filter.";
    app.append(empty);
  }
  restoreBoardChrome(y);
}

async function showSeason() {
  tools.replaceChildren();
  if (!state.season) {
    app.textContent = "Loading the season map.";
    state.season = await fetchJson("data/season.json");
  }
  const markets = state.manifest.core.filter((market) => ["dd", "first"].indexOf(market.code) === -1);
  tools.append(
    labeled("Player", input(state.query, "Search a player", (value) => {
      state.query = value;
      remember(true);
      paintSeason();
    })),
    labeled("Team", teamSelect()),
    labeled("Sort", select(markets.map((market) => [market.code, market.label]), state.sort, (value) => {
      state.sort = value;
      remember();
      paintSeason();
    })),
    labeled("Min games", select([["1", "1"], ["3", "3"], ["5", "5"], ["8", "8"]], String(state.minimum), (value) => {
      state.minimum = Number(value);
      remember();
      paintSeason();
    })),
  );
  paintSeason();
}

function paintSeason() {
  paintMeta();
  const columns = state.manifest.core;
  const players = state.season.players.filter((player) => {
    if (state.team && player.team !== state.team) return false;
    if (state.query && !player.name.toLowerCase().includes(state.query.toLowerCase())) return false;
    return sampleSize(player, state.sort) >= state.minimum || state.query;
  });
  players.sort((left, right) => {
    const delta = rateOf(right, state.sort) - rateOf(left, state.sort);
    if (delta) return delta;
    return right.name < left.name ? 1 : -1;
  });
  app.replaceChildren();
  const league = document.createElement("section");
  league.className = "panel";
  const heading = document.createElement("h2");
  heading.textContent = "League hit rate on the main number";
  league.append(heading, leagueBars());
  const wrap = document.createElement("div");
  wrap.className = "table-wrap panel";
  const table = document.createElement("table");
  table.className = "heat";
  const head = document.createElement("tr");
  addCell(head, "th", "Player").classList.add("sticky");
  columns.forEach((market) => addCell(head, "th", market.label));
  const thead = document.createElement("thead");
  thead.append(head);
  const tbody = document.createElement("tbody");
  players.forEach((player) => {
    const tr = document.createElement("tr");
    const name = addCell(tr, "td", "");
    name.classList.add("name");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = `${player.team} ${player.name}`;
    button.addEventListener("click", () => openPlayer(player.id));
    name.append(button);
    columns.forEach((market) => {
      const cell = addCell(tr, "td", recordText(player.markets[market.code], market.code));
      const tone = heatTone(player.markets[market.code], market.code);
      if (tone) {
        cell.style.background = tone;
        cell.style.color = "#10141c";
      }
    });
    tbody.append(tr);
  });
  table.append(thead, tbody);
  wrap.append(table);
  app.append(league, wrap);
}

async function showPlayer() {
  tools.replaceChildren();
  if (!state.logs) {
    app.textContent = "Loading player logs.";
    state.logs = await fetchJson("data/logs.json", true);
  }
  if (!state.season) state.season = await fetchJson("data/season.json");
  const people = state.season.players.slice().sort((left, right) => left.name.localeCompare(right.name));
  tools.append(labeled("Player", playerSearch(people), "wide"));
  await loadLineDays();
  if (state.view !== "player") return;
  paintPlayer();
}

function playerSearch(people) {
  const wrap = document.createElement("div");
  wrap.className = "player-search";
  const field = document.createElement("input");
  field.type = "search";
  field.autocomplete = "off";
  field.spellcheck = false;
  field.placeholder = "Search a player";
  const current = people.find((player) => player.id === state.playerId);
  field.value = current ? `${current.team} ${current.name}` : "";
  const list = document.createElement("div");
  list.className = "player-search-list";
  list.hidden = true;

  const close = () => {
    list.hidden = true;
    list.replaceChildren();
  };

  const openMatches = (query) => {
    const needle = query.trim().toLowerCase();
    const matches = people
      .filter((player) => {
        if (!needle) return true;
        const label = `${player.team} ${player.name}`.toLowerCase();
        return label.includes(needle) || player.name.toLowerCase().includes(needle) || player.team.toLowerCase() === needle;
      })
      .slice(0, 12);
    list.replaceChildren();
    if (!matches.length) {
      const empty = document.createElement("p");
      empty.className = "player-search-empty";
      empty.textContent = "No players match.";
      list.append(empty);
      list.hidden = false;
      return;
    }
    matches.forEach((player, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "player-search-option";
      if (player.id === state.playerId) button.classList.add("on");
      if (index === 0) button.classList.add("active");
      button.textContent = `${player.team} ${player.name}`;
      button.addEventListener("mousedown", (event) => {
        event.preventDefault();
        pickPlayer(player);
      });
      list.append(button);
    });
    list.hidden = false;
  };

  const pickPlayer = (player) => {
    state.playerId = player.id;
    state.chart = "";
    field.value = `${player.team} ${player.name}`;
    close();
    remember();
    paintPlayer();
  };

  field.addEventListener("focus", () => {
    openMatches(field.value === (current ? `${current.team} ${current.name}` : "") ? "" : field.value);
    if (field.value && current && field.value === `${current.team} ${current.name}`) {
      field.select();
    }
  });
  field.addEventListener("input", () => openMatches(field.value));
  field.addEventListener("keydown", (event) => {
    const options = [...list.querySelectorAll(".player-search-option")];
    if (!options.length && event.key !== "Escape") return;
    const active = list.querySelector(".player-search-option.active");
    const index = options.indexOf(active);
    if (event.key === "ArrowDown") {
      event.preventDefault();
      const next = options[Math.min(options.length - 1, Math.max(0, index) + 1)] || options[0];
      options.forEach((item) => item.classList.remove("active"));
      if (next) next.classList.add("active");
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      const next = options[Math.max(0, index - 1)] || options[0];
      options.forEach((item) => item.classList.remove("active"));
      if (next) next.classList.add("active");
    } else if (event.key === "Enter") {
      event.preventDefault();
      const chosen = active || options[0];
      if (!chosen) return;
      const label = chosen.textContent;
      const player = people.find((item) => `${item.team} ${item.name}` === label);
      if (player) pickPlayer(player);
    } else if (event.key === "Escape") {
      close();
      field.blur();
    }
  });
  field.addEventListener("blur", () => {
    window.setTimeout(close, 120);
  });

  wrap.append(field, list);
  return wrap;
}

function paintPlayer() {
  app.replaceChildren();
  paintMeta();
  if (!state.playerId) {
    app.textContent = "Pick a player to see every main line against the result.";
    return;
  }
  const person = (state.season.players || []).find((player) => player.id === state.playerId);
  const log = state.logs[state.playerId] || {};
  const title = document.createElement("h2");
  title.textContent = person ? `${person.team} ${person.name}` : "Player";
  const charts = document.createElement("div");
  charts.className = "charts";
  app.append(title, charts);
  appendMinutesChart(charts, log.min || []);
  let threesAttemptsAdded = false;
  state.manifest.core.forEach((market) => {
    const series = log[market.code] || [];
    const upcoming = openLine(state.playerId, market.code, series);
    if (!series.length && !upcoming) {
      if (market.code === "fg3m" && !threesAttemptsAdded) {
        appendThreeAttemptsChart(charts, log.fg3a || []);
        threesAttemptsAdded = true;
      }
      return;
    }
    const card = document.createElement("section");
    card.className = "panel chart-card";
    card.id = `chart-${market.code}`;
    if (state.chart === market.code) card.classList.add("on");
    const heading = document.createElement("h3");
    const counts = person && person.markets[market.code];
    const trend = trailingAverage(series, market.code);
    const link = document.createElement("a");
    link.href = `#/player/${state.playerId}/${market.code}`;
    link.textContent = `${market.label} ${recordText(counts, market.code)}`.trim();
    heading.append(link);
    card.append(heading);
    if (trend || upcoming) {
      const note = document.createElement("p");
      note.className = "trend";
      const parts = [];
      if (trend) {
        parts.push(market.code === "dd" || market.code === "first"
          ? `Last ${trend.n}: ${trend.hits} hit`
          : `Last ${trend.n} average ${trend.avg.toFixed(1)}`);
      }
      if (upcoming) parts.push(`${shortDate(upcoming.date)}${oppText(upcoming.opp)} line ${formatNumber(upcoming.line)}`);
      note.textContent = parts.join(" · ");
      card.append(note);
    }
    const readout = document.createElement("p");
    readout.className = "hover-readout";
    readout.textContent = upcoming
      ? `${shortDate(upcoming.date)}${oppText(upcoming.opp)} line ${formatNumber(upcoming.line)} is the open point on the right.`
      : market.code === "fg3m"
        ? "Hover a point to see the value, opponent, and make rate."
        : "Hover a point to see the value and opponent.";
    if (market.code !== "dd" && market.code !== "first" && (series.length || upcoming)) {
      card.append(lineChart(series, trend ? trend.avg : null, readout, upcoming, {line: "line", actual: "actual"}, null, state.playerId, market.code));
    }
    card.append(readout, resultStrip(series, market.code, upcoming, state.playerId));
    charts.append(card);
    if (market.code === "fg3m" && !threesAttemptsAdded) {
      appendThreeAttemptsChart(charts, log.fg3a || []);
      threesAttemptsAdded = true;
    }
  });
  if (!threesAttemptsAdded) appendThreeAttemptsChart(charts, log.fg3a || []);
  if (!charts.querySelector(".panel")) {
    const empty = document.createElement("p");
    empty.textContent = "No graded main lines yet.";
    app.append(empty);
  }
  if (state.scrollChart && state.chart) {
    state.scrollChart = false;
    requestAnimationFrame(() => {
      const node = app.querySelector(".chart-card.on");
      if (node) node.scrollIntoView({ block: "start" });
    });
  }
}

function appendMinutesChart(charts, series) {
  if (!series.length) return;
  const card = document.createElement("section");
  card.className = "panel chart-card";
  card.id = "chart-min";
  if (state.chart === "min") card.classList.add("on");
  const heading = document.createElement("h3");
  const link = document.createElement("a");
  link.href = `#/player/${state.playerId}/min`;
  link.textContent = "Minutes";
  heading.append(link);
  card.append(heading);
  const trend = trailingAverage(series, "min");
  const lastTen = trailingWindow(series, 10);
  const hasExpected = series.some((row) => row[1] !== null && row[1] !== "" && Number.isFinite(Number(row[1])));
  const note = document.createElement("p");
  note.className = "trend";
  const parts = [];
  if (lastTen) parts.push(`Last 10 average ${lastTen.avg.toFixed(1)}, long dash`);
  if (trend) parts.push(`Last ${trend.n} average ${trend.avg.toFixed(1)}, short dash`);
  parts.push(hasExpected ? "Colored line is expected minutes" : "Each point is minutes played");
  note.textContent = parts.join(" · ");
  card.append(note);
  const readout = document.createElement("p");
  readout.className = "hover-readout";
  readout.textContent = "Hover a point to see the minutes and opponent.";
  card.append(
    lineChart(series, trend ? trend.avg : null, readout, null, {line: "expected", actual: "played"}, lastTen ? lastTen.avg : null, state.playerId, "min"),
    readout,
    resultStrip(series, "min", null, state.playerId),
  );
  charts.append(card);
}

function appendThreeAttemptsChart(charts, series) {
  if (!series.length) return;
  const card = document.createElement("section");
  card.className = "panel chart-card";
  card.id = "chart-fg3a";
  if (state.chart === "fg3a") card.classList.add("on");
  const heading = document.createElement("h3");
  const link = document.createElement("a");
  link.href = `#/player/${state.playerId}/fg3a`;
  link.textContent = "3PA";
  heading.append(link);
  card.append(heading);
  const trend = trailingAverage(series, "fg3a");
  const note = document.createElement("p");
  note.className = "trend";
  note.textContent = trend
    ? `Last ${trend.n} average ${trend.avg.toFixed(1)} · three-point attempts from the box score`
    : "Three-point attempts from the box score";
  card.append(note);
  const readout = document.createElement("p");
  readout.className = "hover-readout";
  readout.textContent = "Hover a point to see attempts, makes, and percentage.";
  card.append(
    lineChart(series, trend ? trend.avg : null, readout, null, {line: "line", actual: "attempts"}, null, state.playerId, "fg3a"),
    readout,
    resultStrip(series, "fg3a", null, state.playerId),
  );
  charts.append(card);
}

function threePointShot(playerId, date) {
  if (!playerId || !date || !state.logs) return null;
  const box = (state.logs[String(playerId)] || state.logs[playerId] || {}).box || [];
  for (let index = box.length - 1; index >= 0; index -= 1) {
    const row = box[index];
    if (String(row[0]) !== String(date)) continue;
    const made = Number(row[4]);
    const attempts = Number(row[8]);
    if (!Number.isFinite(made) || !Number.isFinite(attempts)) return null;
    return { made, attempts };
  }
  return null;
}

function threePointShotText(shot) {
  if (!shot) return "";
  if (!(shot.attempts > 0)) return `${formatNumber(shot.made)}/0`;
  const pct = Math.round((shot.made / shot.attempts) * 100);
  return `${formatNumber(shot.made)}/${formatNumber(shot.attempts)} (${pct}%)`;
}

function opponentFor(playerId, date) {
  if (!playerId || !date || !state.logs) return "";
  const log = state.logs[String(playerId)] || state.logs[playerId] || {};
  if (log.opp && log.opp[date]) return log.opp[date];
  const box = log.box || [];
  for (let index = box.length - 1; index >= 0; index -= 1) {
    if (String(box[index][0]) === String(date) && box[index][9]) return box[index][9];
  }
  return "";
}

function oppText(opp) {
  return opp ? ` vs ${opp}` : "";
}

function lineChart(series, average, readout, upcoming, names, extra, playerId, code) {
  const lineName = (names && names.line) || "line";
  const actualName = (names && names.actual) || "actual";
  const values = [];
  series.forEach((row) => {
    if (row[1] !== null && row[1] !== "" && Number.isFinite(Number(row[1]))) values.push(Number(row[1]));
    if (row[3] !== null && row[3] !== undefined && row[3] !== "" && Number.isFinite(Number(row[3]))) {
      values.push(Number(row[3]));
    }
  });
  if (Number.isFinite(average)) values.push(average);
  if (Number.isFinite(extra)) values.push(extra);
  if (upcoming) values.push(upcoming.line);
  const svg = svgEl("svg");
  svg.classList.add("chart");
  svg.setAttribute("viewBox", "0 0 640 168");
  const count = series.length + (upcoming ? 1 : 0);
  if (values.length < 2 || count < 1) return svg;
  const low = Math.min(...values);
  const high = Math.max(...values);
  const width = 640;
  const height = 168;
  const top = 12;
  const bottom = 36;
  const step = count === 1 ? 0 : (width - 24) / (count - 1);
  const yFor = (value) => {
    if (high === low) return (top + height - bottom) / 2;
    return height - bottom - ((value - low) / (high - low)) * (height - top - bottom);
  };
  const line = [];
  const actual = [];
  const dots = [];
  const labelEvery = count > 14 ? 2 : 1;
  series.forEach((row, index) => {
    const x = 12 + index * step;
    const opp = opponentFor(playerId, row[0]);
    const shotBit = (code === "fg3m" || code === "fg3a")
      ? threePointShotText(threePointShot(playerId, row[0]))
      : "";
    if (row[1] !== null && row[1] !== "") {
      const y = yFor(Number(row[1]));
      line.push(`${x},${y}`);
      const lineDetail = `${shortDate(row[0])}${oppText(opp)} ${lineName} ${formatNumber(row[1])}`
        + (shotBit ? `, ${shotBit}` : "");
      dots.push(dot(x, y, paintColor("--accent"), lineDetail, readout));
    }
    if (row[3] !== null && row[3] !== undefined && row[3] !== "") {
      const y = yFor(Number(row[3]));
      actual.push(`${x},${y}`);
      let detail = row[1] !== null && row[1] !== ""
        ? `${shortDate(row[0])}${oppText(opp)} ${actualName} ${formatNumber(row[3])}, ${lineName} ${formatNumber(row[1])}`
        : `${shortDate(row[0])}${oppText(opp)} ${actualName} ${formatNumber(row[3])}`;
      if (shotBit) detail += `, ${shotBit}`;
      dots.push(dot(x, y, paintColor("--ink"), detail, readout));
    }
    if ((index % labelEvery === 0 || index === series.length - 1) && opp) {
      const label = svgEl("text");
      label.setAttribute("x", String(x));
      label.setAttribute("y", String(height - 12));
      label.setAttribute("text-anchor", "middle");
      label.setAttribute("fill", paintColor("--muted"));
      label.setAttribute("font-size", "10");
      label.textContent = opp;
      svg.append(label);
    }
  });
  if (upcoming) {
    const x = 12 + series.length * step;
    const y = yFor(upcoming.line);
    line.push(`${x},${y}`);
    const ring = svgEl("circle");
    ring.setAttribute("cx", x);
    ring.setAttribute("cy", y);
    ring.setAttribute("r", "7");
    ring.setAttribute("fill", paintColor("--surface"));
    ring.setAttribute("stroke", paintColor("--accent"));
    ring.setAttribute("stroke-width", "2");
    const opp = upcoming.opp || opponentFor(playerId, upcoming.date) || "";
    const label = `${shortDate(upcoming.date)}${oppText(opp)} line ${formatNumber(upcoming.line)}, not played`;
    dots.push(ring);
    dots.push(dot(x, y, paintColor("--accent"), label, readout));
    if (opp) {
      const axis = svgEl("text");
      axis.setAttribute("x", String(x));
      axis.setAttribute("y", String(height - 12));
      axis.setAttribute("text-anchor", "middle");
      axis.setAttribute("fill", paintColor("--accent"));
      axis.setAttribute("font-size", "10");
      axis.textContent = opp;
      svg.append(axis);
    }
  }
  if (line.length) svg.append(poly(line.join(" "), paintColor("--accent"), "4 4"));
  if (actual.length) svg.append(poly(actual.join(" "), paintColor("--ink"), ""));
  if (Number.isFinite(extra)) {
    const guide = svgEl("line");
    const y = yFor(extra);
    guide.setAttribute("x1", "8");
    guide.setAttribute("x2", String(width - 8));
    guide.setAttribute("y1", y);
    guide.setAttribute("y2", y);
    guide.setAttribute("stroke", paintColor("--accent"));
    guide.setAttribute("stroke-dasharray", "8 4");
    svg.append(guide);
  }
  if (Number.isFinite(average)) {
    const guide = svgEl("line");
    const y = yFor(average);
    guide.setAttribute("x1", "8");
    guide.setAttribute("x2", String(width - 8));
    guide.setAttribute("y1", y);
    guide.setAttribute("y2", y);
    guide.setAttribute("stroke", paintColor("--muted"));
    guide.setAttribute("stroke-dasharray", "3 4");
    svg.append(guide);
  }
  dots.forEach((node) => svg.append(node));
  return svg;
}

function trailingWindow(series, count) {
  const sample = [];
  for (let index = series.length - 1; index >= 0 && sample.length < count; index -= 1) {
    const row = series[index];
    if (row[3] !== null && row[3] !== undefined && row[3] !== "" && Number.isFinite(Number(row[3]))) {
      sample.push(Number(row[3]));
    }
  }
  if (sample.length < count) return null;
  const total = sample.reduce((sum, value) => sum + value, 0);
  return { avg: total / sample.length, n: sample.length };
}

const BOX_INDEX = { pts: 1, reb: 2, ast: 3, fg3m: 4, stl: 5, blk: 6 };

function statSpan(playerId, code, slate) {
  const box = (state.logs && state.logs[playerId] && state.logs[playerId].box) || [];
  const prior = box.filter((row) => row[0] < slate);
  let sample = [];
  if (code === "pra") {
    sample = prior
      .filter((row) => [1, 2, 3].every((index) => Number.isFinite(Number(row[index]))))
      .slice(-10)
      .map((row) => Number(row[1]) + Number(row[2]) + Number(row[3]));
  } else if (BOX_INDEX[code] != null) {
    const index = BOX_INDEX[code];
    sample = prior
      .filter((row) => Number.isFinite(Number(row[index])))
      .slice(-10)
      .map((row) => Number(row[index]));
  }
  if (!sample.length) {
    const series = (state.logs && state.logs[playerId] && state.logs[playerId][code]) || [];
    sample = series
      .filter((row) => row[0] < slate && Number.isFinite(Number(row[3])))
      .slice(-10)
      .map((row) => Number(row[3]));
  }
  if (!sample.length) return null;
  return { low: Math.min(...sample), high: Math.max(...sample), n: sample.length };
}



const CARD_LIMIT = 15;

function findSlateGame(item) {
  const games = (state.day && state.day.games) || [];
  if (!item) return null;
  const raw = String(item.game || "");
  return games.find((entry) => {
    const at = `${entry.away} at ${entry.home}`;
    const atSign = `${entry.away} @ ${entry.home}`;
    return raw === at || raw === atSign
      || (item.team && (item.team === entry.away || item.team === entry.home) && (!raw || raw.includes(entry.away) || raw.includes(entry.home)));
  }) || null;
}

function recordFromChunk(chunk) {
  const match = String(chunk || "").match(/(\d+\s*-\s*\d+)/);
  return match ? match[1].replace(/\s+/g, "") : "";
}

function gameLabel(item) {
  const game = findSlateGame(item);
  let away = "";
  let home = "";
  let awayRec = "";
  let homeRec = "";
  let spread = "";
  let total = "";
  if (game) {
    away = game.away || "";
    home = game.home || "";
    awayRec = game.away_record || "";
    homeRec = game.home_record || "";
    spread = game.spread || item.spread || "";
    total = game.total === 0 || game.total ? game.total : item.total;
  } else {
    const parts = String(item && item.game || "").split(/\s+(?:at|@)\s+/i);
    away = (parts[0] || "").trim();
    home = (parts[1] || "").trim();
    const recParts = String(item && item.records || "").split(/\s*\/\s*/);
    awayRec = recordFromChunk(recParts[0]);
    homeRec = recordFromChunk(recParts[1]);
    spread = (item && item.spread) || "";
    total = item && item.total;
  }
  const left = awayRec ? `${away} (${awayRec})` : away;
  const right = homeRec ? `${home} (${homeRec})` : home;
  const bits = [];
  if (left || right) bits.push(`${left} @ ${right}`.replace(/^\s*@\s*|\s*@\s*$/g, "").trim());
  if (total === 0 || total) bits.push(formatNumber(total));
  if (spread) bits.push(spread);
  return bits.join(", ") || (item && item.game) || "";
}

function starGrade(item) {
  const games = (state.day && state.day.games) || [];
  for (const game of games) {
    const row = (game.rows || []).find((player) => player.id === item.id && (!item.team || player.team === item.team));
    if (!row) continue;
    const prop = (row.props || []).find((entry) => entry.k !== "milestone" && entry.c === item.code);
    if (!prop) return null;
    const mark = tone(prop.r);
    if (mark === "hit" || mark === "miss" || mark === "void" || mark === "push") {
      return { mark, act: prop.act, result: prop.r };
    }
    return null;
  }
  return null;
}

function starStatus(item) {
  const grade = item.grade || starGrade(item);
  if (grade) {
    const label = grade.mark === "hit" ? "HIT" : grade.mark === "miss" ? "MISS" : grade.mark.toUpperCase();
    const actual = grade.act == null ? "" : ` · ${formatNumber(grade.act)}`;
    const gate = item.ready ? "Clears every gate." : "";
    return `${label}${actual}${gate ? ` · ${gate}` : ""}`;
  }
  const tip = threeNote(item);
  if (item.ready) {
    return tip || "Clears every gate.";
  }
  const missed = Array.isArray(item.missed) && item.missed.length
    ? item.missed
    : missedGatesFallback(item);
  const missText = missed.length ? `Missed: ${missed.join("; ")}.` : (item.note || "Does not clear every gate.");
  return tip ? `${missText} ${tip}` : missText;
}

function missedGatesFallback(item) {
  const missed = [];
  const posted = item.posted;
  const cap = item.cap;
  if (item.code === "fg3m" && posted != null && posted >= 1.5) missed.push("threes ≥ 1.5 ban");
  if (item.code === "ast" && posted != null && posted >= 3.5) missed.push("assists ≥ 3.5 ban");
  if (posted == null) {
    missed.push(cap == null ? "waiting on line" : `waiting on line (cap ${formatNumber(cap)})`);
    return missed;
  }
  if (String(item.note || "").toLowerCase().includes("rose by a point")) {
    missed.push("rose from open");
  }
  if (cap != null && posted > cap) missed.push(`above cap ${formatNumber(cap)}`);
  if (item.rate != null && item.rate < 0.7) missed.push(`clear rate ${Math.round(item.rate * 100)}%`);
  if (item.median != null && !(item.median > posted)) missed.push(`median ${formatNumber(item.median)} ≤ line`);
  if (item.avg != null) {
    const cushion = item.avg - posted;
    if (!(cushion > 0)) missed.push("no cushion (avg ≤ line)");
    else if (!(cushion < 4.5)) missed.push(`cushion ${formatNumber(cushion)} ≥ 4.5`);
  }
  const matchup = String(item.matchup || item.note || "").toLowerCase();
  if (matchup.includes("blocked: under this number")) missed.push("H2H under line");
  else if (matchup.includes("role soaks") || matchup.includes("absorber")) missed.push("opponent role absorber");
  else if (matchup.includes("heavy underdog")) missed.push("heavy dog volume block");
  else if (matchup.includes("blocked")) missed.push("matchup block");
  return missed.length ? missed : ["posted does not clear every gate"];
}

function trailingAverage(series, code) {
  const sample = [];
  for (let index = series.length - 1; index >= 0 && sample.length < 5; index -= 1) {
    const row = series[index];
    if (code === "dd" || code === "first") sample.push(row[1] === "y" ? 1 : 0);
    else if (row[3] !== null && row[3] !== undefined && row[3] !== "") sample.push(Number(row[3]));
  }
  const finite = sample.filter((value) => Number.isFinite(value));
  if (finite.length < 3) return null;
  const total = finite.reduce((sum, value) => sum + value, 0);
  return { avg: total / finite.length, n: finite.length, hits: total };
}

function resultStrip(series, code, upcoming, playerId) {
  const strip = document.createElement("div");
  strip.className = "strip";
  series.forEach((row) => {
    const button = document.createElement("button");
    button.type = "button";
    const mark = code === "min" || code === "fg3a" ? null : (code === "dd" || code === "first" ? row[1] : row[4]);
    const opp = opponentFor(playerId, row[0]);
    const shotBit = (code === "fg3m" || code === "fg3a")
      ? threePointShotText(threePointShot(playerId, row[0]))
      : "";
    button.textContent = opp || "·";
    if (code === "min") {
      button.classList.add("min");
      button.title = `${row[0]}${oppText(opp)} played ${formatNumber(row[3])}`;
    } else if (code === "fg3a") {
      button.classList.add("min");
      button.title = `${row[0]}${oppText(opp)} ${formatNumber(row[3])} attempts`
        + (shotBit ? `, ${shotBit}` : "");
    } else if (!mark) {
      // Box-score fill for a night with no graded main line.
      button.classList.add("plain");
      button.title = code === "dd" || code === "first"
        ? `${row[0]}${oppText(opp)} no posted line`
        : `${row[0]}${oppText(opp)} actual ${row[3]}, no posted line`
          + (shotBit ? `, ${shotBit}` : "");
    } else {
      button.classList.add(mark === "o" || mark === "y" ? "hit" : "miss");
      button.title = code === "dd" || code === "first"
        ? `${row[0]}${oppText(opp)} ${mark}`
        : `${row[0]}${oppText(opp)} line ${row[1]} actual ${row[3]}`
          + (shotBit ? `, ${shotBit}` : "");
    }
    button.addEventListener("click", () => selectDate(row[0]));
    strip.append(button);
  });
  if (upcoming) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "open-line";
    const opp = upcoming.opp || opponentFor(playerId, upcoming.date) || "";
    button.textContent = opp || "·";
    button.title = `${upcoming.date}${oppText(opp)} line ${formatNumber(upcoming.line)}, not played`;
    button.addEventListener("click", () => selectDate(upcoming.date));
    strip.append(button);
  }
  return strip;
}

function lineDates() {
  const today = easternToday();
  const dates = [];
  if (state.date && knownDate(state.date)) dates.push(state.date);
  for (let offset = 0; offset < 3; offset += 1) {
    const date = addDays(today, offset);
    if (knownDate(date) && !dates.includes(date)) dates.push(date);
  }
  return dates;
}

async function loadLineDays() {
  await Promise.all(lineDates().map(async (date) => {
    if (state.liveDays[date]) return;
    try {
      state.liveDays[date] = await fetchJson(`data/days/${date}.json`);
    } catch (error) {
      return error;
    }
  }));
}

function openLine(playerId, code, series) {
  if (code === "dd" || code === "first") return null;
  const played = new Set((series || []).map((row) => row[0]));
  for (const date of lineDates()) {
    if (played.has(date)) continue;
    const day = state.liveDays[date];
    if (!day) continue;
    for (const game of day.games || []) {
      if (game.status === "final") continue;
      const row = (game.rows || []).find((item) => String(item.id) === String(playerId));
      if (!row) continue;
      const prop = (row.props || []).find((item) => item.c === code && item.k !== "milestone" && item.line !== "");
      const line = prop ? Number(prop.line) : NaN;
      if (!Number.isFinite(line)) continue;
      const opp = row.team === game.away ? game.home : row.team === game.home ? game.away : "";
      return { date, line, opp, matchup: `${game.away} at ${game.home}` };
    }
  }
  return null;
}

function leagueBars() {
  const wrap = document.createElement("div");
  wrap.className = "bars";
  state.manifest.core.forEach((market) => {
    const counts = (state.season.league && state.season.league[market.code]) || {};
    const row = document.createElement("div");
    row.className = "bar-row";
    const label = document.createElement("span");
    label.textContent = market.label;
    const track = document.createElement("span");
    track.className = "track";
    const fill = document.createElement("span");
    fill.className = "fill";
    const yesMode = market.code === "dd" || market.code === "first";
    const hits = yesMode ? counts.y || 0 : counts.o || 0;
    const misses = yesMode ? counts.n || 0 : counts.u || 0;
    const sample = hits + misses;
    const width = sample ? Math.round((100 * hits) / sample) : 0;
    fill.style.width = `${width}%`;
    track.append(fill);
    const record = document.createElement("span");
    record.textContent = sample ? `${width}%  ${hits}-${misses}` : "n/a";
    row.append(label, track, record);
    wrap.append(row);
  });
  return wrap;
}

function extraGrid(props) {
  const grid = document.createElement("div");
  grid.className = "extra";
  props.forEach((prop) => {
    const chip = document.createElement("div");
    chip.className = `chip ${tone(prop.r)}`;
    const title = document.createElement("b");
    title.textContent = `${prop.m} ${prop.line || ""}`.trim();
    const detail = document.createElement("div");
    const actual = prop.act == null ? "" : `actual ${prop.act} `;
    detail.textContent = `${actual}${word(prop.r)} ${priceText(prop)}`.trim();
    chip.append(title, detail);
    if (prop.open) {
      const small = document.createElement("small");
      small.textContent = `opened at ${prop.open}`;
      chip.append(small);
    }
    grid.append(chip);
  });
  return grid;
}

function fillCell(cell, prop, reason) {
  if (!prop) return cell;
  cell.classList.add("stat", tone(prop.r));
  const strong = document.createElement("strong");
  const em = document.createElement("em");
  if (prop.r === "void") {
    strong.textContent = "void";
    em.textContent = prop.line || "";
  } else if (prop.k === "yesno") {
    strong.textContent = prop.r === "pending" || prop.r === "ungraded" ? (prop.a || "yes") : prop.r;
    em.textContent = prop.r === "pending" || prop.r === "ungraded" ? "yes" : "";
  } else if (prop.act != null && prop.r !== "pending") {
    strong.textContent = String(prop.act);
    em.textContent = `${word(prop.r)} ${prop.line || ""}`.trim();
  } else {
    strong.textContent = prop.line || "";
    em.textContent = "";
  }
  const value = document.createElement("span");
  value.className = "num";
  value.textContent = strong.textContent;
  strong.textContent = "";
  strong.append(value);
  cell.append(strong, em);
  if (reason) cell.append(makeMark("star", "★", reason));
  if (reason && (prop.r === "over" || prop.r === "under" || prop.r === "yes" || prop.r === "no" || prop.r === "void" || prop.r === "push")) {
    cell.classList.add("clear-line");
    const verdict = document.createElement("b");
    verdict.className = `clear-verdict ${tone(prop.r)}`;
    verdict.textContent = prop.r === "over" || prop.r === "yes" ? "HIT" : prop.r === "under" || prop.r === "no" ? "MISS" : prop.r.toUpperCase();
    cell.append(verdict);
  }
  if (prop.open) {
    const small = document.createElement("small");
    small.textContent = `opened at ${prop.open}`;
    cell.append(small);
  }
  const because = [
    reason || "",
    prop.c === "fg3m" && lineNumber(prop) === 0.5 && reason
      ? "One make. The clear rate means he made at least one three. The 3.5 cushion does not bind on 0.5. This group cashed 19 of 29, so about one in three still miss."
      : "",
  ].filter(Boolean).join(" ");
  cell.title = `${prop.m} ${prop.line || ""} ${priceText(prop)} ${because}`.trim();
  return cell;
}

function indexMain(props) {
  const indexed = new Map();
  props.forEach((prop) => {
    if (prop.k === "milestone") return;
    if (!indexed.has(prop.c)) indexed.set(prop.c, prop);
  });
  return indexed;
}

function orderKey(row, game) {
  const side = row.team === game.away ? 0 : row.team === game.home ? 1 : 2;
  const role = { starter: 0, rotation: 1 }[row.role];
  const roleRank = role === undefined ? 2 : role;
  const rank = row.rank == null ? 90 : row.rank;
  if (row.avail === "out") return 3000 + side * 100 + roleRank * 10 + rank;
  return side * 1000 + roleRank * 100 + rank;
}

function makeMark(className, text, reason) {
  const star = document.createElement("span");
  star.className = className;
  star.textContent = text;
  star.addEventListener("pointerenter", () => showTip(star, reason));
  star.addEventListener("pointerleave", hideTip);
  star.addEventListener("click", (event) => event.stopPropagation());
  return star;
}

let tipNode;

function showTip(anchor, text) {
  if (!tipNode) {
    tipNode = document.createElement("div");
    tipNode.className = "tip";
    tipNode.hidden = true;
    document.body.append(tipNode);
  }
  tipNode.textContent = text;
  tipNode.hidden = false;
  const box = anchor.getBoundingClientRect();
  const width = Math.min(340, window.innerWidth - 16);
  let left = box.left;
  if (left + width > window.innerWidth - 8) left = window.innerWidth - width - 8;
  if (left < 8) left = 8;
  tipNode.style.width = `${width}px`;
  tipNode.style.left = `${left}px`;
  tipNode.style.top = `${box.bottom + 6}px`;
  const tipBox = tipNode.getBoundingClientRect();
  if (tipBox.bottom > window.innerHeight - 8) {
    tipNode.style.top = `${Math.max(8, box.top - tipBox.height - 6)}px`;
  }
}

function hideTip() {
  if (tipNode) tipNode.hidden = true;
}

function addTag(parent, text, kind, title) {
  const tag = document.createElement("span");
  tag.className = `tag ${kind}`;
  tag.textContent = text;
  if (title) tag.title = title;
  parent.append(tag);
}

function matches(row) {
  if (state.team && row.team !== state.team) return false;
  if (state.query && !row.name.toLowerCase().includes(state.query.toLowerCase())) return false;
  if (state.stars && rowStarCount(row) < state.stars) return false;
  return true;
}

function gameMeta(game) {
  const score = game.status === "final" || game.status === "live"
    ? `${game.away} ${game.away_score}, ${game.home} ${game.home_score} ${game.status}`
    : tipLabel(game.tip);
  const spread = game.spread || "";
  const total = game.total ? `total ${game.total}` : "";
  return [score, spread, total].filter(Boolean).join("  ·  ");
}

function teamSelect() {
  const options = [["", "All teams"]].concat(
    state.manifest.teams.map((team) => [team.abbr, team.abbr]),
  );
  return select(options, state.team, (value) => {
    state.team = value;
    remember();
    if (state.view === "board") paintBoard();
    if (state.view === "season") paintSeason();
    if (state.view === "shares") paintShares();
  });
}

function openPlayer(playerId) {
  state.playerId = playerId;
  state.chart = "";
  visit("player");
}

function sampleSize(player, code) {
  const counts = (player.markets && player.markets[code]) || {};
  if (code === "dd" || code === "first") return (counts.y || 0) + (counts.n || 0);
  return (counts.o || 0) + (counts.u || 0) + (counts.p || 0);
}

function rateOf(player, code) {
  const counts = (player.markets && player.markets[code]) || {};
  if (code === "dd" || code === "first") {
    const sample = (counts.y || 0) + (counts.n || 0);
    return sample ? counts.y / sample : -1;
  }
  const sample = (counts.o || 0) + (counts.u || 0);
  return sample ? counts.o / sample : -1;
}

function recordText(counts, code) {
  if (!counts) return "";
  if (code === "dd" || code === "first") {
    const sample = (counts.y || 0) + (counts.n || 0);
    return sample ? `${counts.y}-${counts.n}` : "";
  }
  const sample = (counts.o || 0) + (counts.u || 0) + (counts.p || 0);
  if (!sample) return "";
  return counts.p ? `${counts.o}-${counts.u}-${counts.p}` : `${counts.o}-${counts.u}`;
}

function heatTone(counts, code) {
  if (!counts) return "";
  const hits = code === "dd" || code === "first" ? counts.y || 0 : counts.o || 0;
  const misses = code === "dd" || code === "first" ? counts.n || 0 : counts.u || 0;
  const sample = hits + misses;
  if (sample < 3) return "";
  const rate = hits / sample;
  const red = [232, 92, 108];
  const green = [61, 196, 132];
  const mix = red.map((channel, index) => Math.round(channel + (green[index] - channel) * rate));
  return `rgb(${mix[0]}, ${mix[1]}, ${mix[2]})`;
}

function tone(result) {
  if (result === "over" || result === "yes") return "hit";
  if (result === "under" || result === "no") return "miss";
  if (result === "push") return "push";
  if (result === "void") return "void";
  return "wait";
}

function word(result) {
  return {
    over: "over",
    under: "under",
    push: "push",
    yes: "yes",
    no: "no",
    void: "void",
    pending: "open",
    ungraded: "open",
  }[result] || "";
}

function priceText(prop) {
  if (!prop) return "";
  return [prop.a, prop.b].filter(Boolean).join(" / ");
}

function tipLabel(iso) {
  if (!iso) return "time tba";
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  }).format(new Date(iso));
}

function paintMeta() {
  const counts = state.manifest.counts;
  let slate = "";
  if (state.view === "board" && state.day && state.day.games) {
    const total = state.day.games.length;
    slate = `${longDate(state.date)} · ${total} game${total === 1 ? "" : "s"} · `;
    document.title = `${longDate(state.date)} · ${total} games · Prop Comp`;
  } else if (state.view === "player" && state.playerId) {
    const person = state.season && (state.season.players || []).find((player) => player.id === state.playerId);
    const name = person ? person.name : "Player";
    const chart = state.chart ? ` · ${state.chart.toUpperCase()}` : "";
    document.title = `${name}${chart} · Prop Comp`;
  } else if (state.view === "season") {
    document.title = "Season · Prop Comp";
  } else if (state.view === "shares") {
    document.title = state.shareTab === "charts" ? "Share charts · Prop Comp" : "Shares · Prop Comp";
  } else {
    document.title = "Prop Comp";
  }
  const meta = document.querySelector("#meta");
  const ageMin = syncAgeMinutes(state.manifest.generated_at);
  const updated = ageMin == null ? stamp(state.manifest.generated_at) : ago(ageMin);
  const openToday = (state.manifest.dates || []).some(
    (item) => item.date === state.manifest.today && (item.scheduled || 0) > 0,
  );
  const stale = openToday && ageMin != null && ageMin >= 90;
  meta.textContent = `${slate}${counts.final} finals · ${counts.props} props · updated ${updated}`;
  if (stale) meta.textContent += " · lines may be stale";
  meta.title = `Published ${stamp(state.manifest.generated_at)}. The board syncs every hour, and every half hour from 10am to 8pm Pacific.`;
  meta.classList.toggle("stale", Boolean(stale));
}

function ago(minutes) {
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ${minutes % 60}m ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

function syncAgeMinutes(iso) {
  if (!iso) return null;
  const ms = Date.now() - Date.parse(iso);
  if (!Number.isFinite(ms) || ms < 0) return null;
  return Math.floor(ms / 60000);
}

function longDate(iso) {
  if (!iso) return "";
  const [year, month, day] = iso.split("-").map(Number);
  return new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(year, month - 1, day)));
}

function heroShell(nodes) {
  const shell = document.createElement("details");
  shell.className = "hero-shell";
  shell.open = state.heroOpen !== false;
  const summary = document.createElement("summary");
  summary.textContent = "Tonight’s card";
  shell.append(summary);
  nodes.forEach((node) => shell.append(node));
  return shell;
}

function foldedSet() {
  if (!state.folded[state.date]) state.folded[state.date] = new Set();
  return state.folded[state.date];
}

function foldGames(games, shut) {
  const folded = foldedSet();
  folded.clear();
  if (shut) games.forEach((game) => folded.add(game.id));
  paintBoard();
}

function textButton(label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.addEventListener("click", onClick);
  return button;
}

function paintColor(token) {
  return getComputedStyle(document.documentElement).getPropertyValue(token).trim();
}

function rowStarCount(row) {
  const indexed = indexMain(row.props || []);
  let count = 0;
  STAR_CODES.forEach((code) => {
    if (starReason(row, indexed.get(code))) count += 1;
  });
  return count;
}

function threeNote(item) {
  if (!item || item.posted == null) return "";
  if (item.code === "fg3m" && item.posted >= 1.5) return "Threes at 1.5 and up cashed 36 of 72. Leave this out of a parlay.";
  if (item.code === "fg3m" && item.posted <= 0.5 && item.ready) {
    return "One make. The clear rate means he made at least one three. The 3.5 cushion does not bind on 0.5. This group cashed 19 of 29, so about one in three still miss. Bet it as a single.";
  }
  if (item.code === "ast" && item.posted >= 3.5) return "Assists at 3.5 and higher cashed 15 of 33. This does not star.";
  if (item.code === "ast" && item.posted >= 2.5 && item.ready) return "Assist at 2.5. This can star. Leave it out of the parlay.";
  if (item.ready && item.avail === "risk" && (item.code === "reb" || item.code === "stl")) return "Day-to-day. Leave it off the parlay.";
  return "";
}

function postedStars(card) {
  return (card.stars || []).map((item) => {
    if (item.code === "ast" && item.posted >= 3.5) {
      return {
        ...item,
        ready: false,
        note: "Assists at 3.5 and higher cashed 15 of 33. Leave this off the star list.",
      };
    }
    return item;
  }).slice().sort((left, right) => {
    if (!!right.ready !== !!left.ready) return left.ready ? -1 : 1;
    return (Number(right.rate || 0) - Number(left.rate || 0))
      || (Number(right.weight || 0) - Number(left.weight || 0))
      || String(left.name || "").localeCompare(String(right.name || ""))
      || String(left.code || "").localeCompare(String(right.code || ""));
  });
}

function threesRoseFromOpen(item) {
  return item
    && item.code === "fg3m"
    && !item.ready
    && (item.missed || []).some((bit) => String(bit).includes("rose from open"));
}

function clearStarsForCard(card) {
  const stars = postedStars(card);
  const ready = stars.filter((item) => item.ready);
  const readyThrees = ready.filter((item) => item.code === "fg3m");
  const readyOther = ready.filter((item) => item.code !== "fg3m");
  const rose = stars
    .filter((item) => threesRoseFromOpen(item))
    .slice()
    .sort((left, right) => {
      // Prefer the 0.5 → 1.5 one-make rises, then by clear rate at the 0.5 cap.
      const leftOpen = String((left.missed || []).find((bit) => String(bit).includes("rose from open")) || "");
      const rightOpen = String((right.missed || []).find((bit) => String(bit).includes("rose from open")) || "");
      const leftHalf = leftOpen.includes("0.5 →") ? 1 : 0;
      const rightHalf = rightOpen.includes("0.5 →") ? 1 : 0;
      return (rightHalf - leftHalf)
        || (Number(right.rate || 0) - Number(left.rate || 0))
        || String(left.name || "").localeCompare(String(right.name || ""));
    });
  const reserve = Math.min(3, rose.length);
  const picked = [];
  const take = (items, limit) => {
    items.forEach((item) => {
      if (picked.length >= limit || picked.includes(item)) return;
      picked.push(item);
    });
  };
  take(readyThrees, CARD_LIMIT - reserve);
  take(readyOther, CARD_LIMIT - reserve);
  take(rose, CARD_LIMIT);
  take(ready, CARD_LIMIT);
  return picked;
}

function lineNumber(prop) {
  const value = Number(String((prop && prop.line) || "").replace("+", ""));
  return Number.isFinite(value) ? value : null;
}

function starReason(row, prop) {
  if (!row || row.avail === "out" || !prop || prop.k === "milestone") return "";
  if (prop.c === "fg3m" && lineNumber(prop) >= 1.5) return "";
  if (prop.c === "ast" && lineNumber(prop) >= 3.5) return "";
  const why = prop.why;
  if (!why || !why.length) return "";
  return Array.isArray(why) ? why.join(" ") : String(why);
}

function chatgptPanel(store) {
  const section = document.createElement("details");
  section.className = "panel card-block chatgpt-block";
  section.dataset.fold = "chatgpt";
  section.open = Boolean(state.heroFolds.chatgpt);
  const days = (store && store.days) || [];
  const latest = days[0];
  const summary = document.createElement("summary");
  const version = latest && latest.model_version ? ` · model ${latest.model_version}` : "";
  summary.textContent = latest
    ? `ChatGPT findings · ${latest.date}${version} · notes only`
    : "ChatGPT findings · notes only";
  section.append(summary);
  const note = document.createElement("p");
  note.className = "card-note";
  note.textContent = "Daily notes from the NBA Model Progressive Daily Learning chat. They sit beside the card. A finding changes a score or gate after the Report split-half test adopts it.";
  section.append(note);
  if (store && store.thread) {
    const link = document.createElement("p");
    link.className = "card-note";
    const anchor = document.createElement("a");
    anchor.href = store.thread;
    anchor.target = "_blank";
    anchor.rel = "noopener";
    anchor.textContent = store.thread_title || "Open the ChatGPT source of truth";
    link.append(anchor);
    section.append(link);
  }
  if (store && store.board && ((store.board.lines || []).length || store.board.decision)) {
    const board = document.createElement("p");
    board.className = "card-note";
    const lines = (store.board.lines || []).map((item) => `${item.name} ${item.threshold}`).join(" · ");
    board.textContent = `ChatGPT paper board${store.board.date ? ` ${store.board.date}` : ""}${store.board.decision ? `: ${store.board.decision}` : ""}${lines ? `. ${lines}` : ""}. Separate from Prop Comp Challenge Double and walk-forward grades.`;
    section.append(board);
  }
  if (!latest) {
    const empty = document.createElement("p");
    empty.className = "card-note";
    empty.textContent = "No ChatGPT findings have landed yet.";
    section.append(empty);
    return section;
  }
  if (latest.summary) {
    const lead = document.createElement("p");
    lead.className = "card-note";
    lead.textContent = latest.summary;
    section.append(lead);
  }
  const list = document.createElement("div");
  list.className = "chatgpt-findings";
  (latest.findings || []).forEach((item) => {
    const row = document.createElement("article");
    row.className = "chatgpt-finding";
    const title = document.createElement("strong");
    title.textContent = item.feature ? `${item.feature} · ${item.title}` : item.title;
    const detail = document.createElement("p");
    detail.textContent = item.detail || "";
    const status = document.createElement("span");
    status.className = "chatgpt-status";
    status.textContent = item.status || "proposed";
    row.append(title, status, detail);
    list.append(row);
  });
  section.append(list);
  if ((latest.results || []).length) {
    const results = document.createElement("p");
    results.className = "card-note";
    results.textContent = `Graded ChatGPT forecasts: ${latest.results.map((item) => `${item.name} ${item.market} ${item.threshold} → ${item.actual} ${item.hit ? "hit" : "miss"}`).join(" · ")}`;
    section.append(results);
  }
  if ((latest.forecasts || []).length) {
    const forecasts = document.createElement("p");
    forecasts.className = "card-note";
    forecasts.textContent = `Open ChatGPT research forecasts: ${latest.forecasts.map((item) => `${item.name} ${item.market} ${item.threshold}`).join(" · ")}`;
    section.append(forecasts);
  }
  return section;
}

function clearGatesPanel(card) {
  const section = document.createElement("details");
  section.className = "panel card-block";
  const summary = document.createElement("summary");
  const stars = clearStarsForCard(card).map((item) => {
    const grade = starGrade(item);
    return grade ? { ...item, grade } : item;
  });
  const allStars = postedStars(card);
  const readyCount = allStars.filter((item) => item.ready).length;
  const waitingCount = allStars.filter((item) =>
    !item.ready && (item.missed || []).some((bit) => String(bit).includes("waiting on line")),
  ).length;
  const graded = stars.filter((item) => item.ready && item.grade && (item.grade.mark === "hit" || item.grade.mark === "miss"));
  const hits = graded.filter((item) => item.grade.mark === "hit").length;
  summary.textContent = `Clear gates · ${readyCount} posted number${readyCount === 1 ? "" : "s"} clear every gate`;
  if (waitingCount) summary.textContent += ` · ${waitingCount} waiting on a line`;
  if (graded.length) summary.textContent += ` · ${hits}/${graded.length} hit`;
  section.append(summary);
  const note = document.createElement("p");
  note.className = "card-note";
  note.textContent = "The main-line screen behind the stars on the board. A star needs five prior games, an 80% clear rate, the last five median over the number, a cushion under 4.5, a number that has not risen by a point, and a clean opponent matchup. Threes at 1.5 and up and assists at 3.5 and up do not star.";
  section.append(note);
  section.append(cardTable(
    "Clear stars",
    stars,
    ["Player", "Game", "Market", "Cap", "Last 5", "Median", "Clear", "Low", "High", "Posted", "Matchup", "Status"],
    (item) => {
      const span = statSpan(item.id, item.code, state.date);
      return [
        `${item.team} ${item.name}`,
        gameLabel(item),
        item.label,
        formatNumber(item.cap),
        formatNumber(item.avg),
        formatNumber(item.median),
        `${Math.round(item.rate * 100)}%`,
        span ? formatNumber(span.low) : "",
        span ? formatNumber(span.high) : "",
        item.posted == null ? "waiting" : formatNumber(item.posted),
        item.matchup || "",
        starStatus(item),
      ];
    },
  ));
  return section;
}

function cardTable(heading, rows, headers, cells, titleFor) {
  const block = document.createElement("div");
  const title = document.createElement("h3");
  title.textContent = heading;
  block.append(title);
  const limited = (rows || []).slice(0, CARD_LIMIT);
  if (!limited.length) {
    const empty = document.createElement("p");
    empty.className = "card-note";
    empty.textContent = "None on this slate.";
    block.append(empty);
    return block;
  }
  if ((rows || []).length > CARD_LIMIT) {
    const clipped = document.createElement("p");
    clipped.className = "card-note";
    clipped.textContent = `Showing top ${CARD_LIMIT} of ${(rows || []).length}.`;
    block.append(clipped);
  }
  const wrap = document.createElement("div");
  wrap.className = "table-wrap";
  const table = document.createElement("table");
  const head = document.createElement("tr");
  headers.forEach((header) => addCell(head, "th", header));
  const thead = document.createElement("thead");
  thead.append(head);
  const tbody = document.createElement("tbody");
  limited.forEach((item) => {
    const tr = document.createElement("tr");
    if (item.ready) tr.classList.add("ready-row");
    if (item.grade && item.grade.mark === "hit") tr.classList.add("hit");
    if (item.grade && item.grade.mark === "miss") tr.classList.add("miss");
    const prose = new Set(["Why", "Lean", "Inputs", "Status", "Game", "Note", "Matchup"]);
    const values = cells(item);
    values.forEach((value, index) => {
      const cell = addCell(tr, "td", value == null ? "" : String(value));
      if (prose.has(headers[index])) cell.classList.add("wrap");
      if (titleFor && index === values.length - 1) cell.title = titleFor(item);
    });
    tbody.append(tr);
  });
  table.append(thead, tbody);
  wrap.append(table);
  block.append(wrap);
  return block;
}

function shortDate(iso) {
  const parts = iso.split("-");
  return `${MONTHS[Number(parts[1]) - 1]} ${Number(parts[2])}`;
}

function stamp(iso) {
  if (!iso) return "";
  const eastern = iso.endsWith("-05:00") || iso.endsWith("-04:00");
  return iso.replace("T", " ").replace(/[+-]\d\d:\d\d$/, "") + (eastern ? " ET" : "");
}

function labeled(text, control, extra) {
  const wrap = document.createElement("label");
  wrap.className = extra ? `field ${extra}` : "field";
  const caption = document.createElement("span");
  caption.textContent = text;
  wrap.append(caption, control);
  return wrap;
}

function input(value, placeholder, onInput) {
  const field = document.createElement("input");
  field.value = value;
  field.placeholder = placeholder;
  field.addEventListener("input", () => onInput(field.value));
  return field;
}

function select(options, value, onChange) {
  const field = document.createElement("select");
  options.forEach((option) => {
    const item = document.createElement("option");
    item.value = option[0];
    item.textContent = option[1];
    field.append(item);
  });
  field.value = value;
  field.addEventListener("change", () => onChange(field.value));
  return field;
}

function toggle(text, checked, onChange) {
  const wrap = document.createElement("label");
  wrap.className = "check";
  const field = document.createElement("input");
  field.type = "checkbox";
  field.checked = checked;
  field.addEventListener("change", () => onChange(field.checked));
  wrap.append(field, document.createTextNode(` ${text}`));
  return wrap;
}

function addCell(row, tag, text) {
  const cell = document.createElement(tag);
  if (text) cell.textContent = text;
  row.append(cell);
  return cell;
}

function dot(x, y, color, label, readout) {
  const node = svgEl("circle");
  node.setAttribute("cx", x);
  node.setAttribute("cy", y);
  node.setAttribute("r", "5");
  node.setAttribute("fill", color);
  const title = svgEl("title");
  title.textContent = label;
  node.append(title);
  node.addEventListener("pointerenter", () => {
    readout.textContent = label;
  });
  return node;
}

function poly(points, color, dash) {
  const node = svgEl("polyline");
  node.setAttribute("points", points);
  node.setAttribute("fill", "none");
  node.setAttribute("stroke", color);
  node.setAttribute("stroke-width", "2");
  if (dash) node.setAttribute("stroke-dasharray", dash);
  return node;
}

function svgEl(name) {
  return document.createElementNS("http://www.w3.org/2000/svg", name);
}

const SHARE_TABS = [
  ["charts", "Charts"],
  ["proj", "Tonight"],
  ["findings", "Findings"],
  ["links", "Teammate links"],
  ["opp", "Vs opponent"],
  ["absorb", "When out"],
];
const SHARE_STAT_OPTIONS = [
  ["pts", "Points"],
  ["reb", "Rebounds"],
  ["ast", "Assists"],
  ["pra", "PRA"],
];
const SHARE_PLAYER_COLORS = [
  "#3c82f6", "#3dbe86", "#e2b15a", "#e36b6b", "#a78bfa",
  "#22d3ee", "#f472b6", "#94a3b8", "#34d399", "#fbbf24",
];

async function showShares() {
  tools.replaceChildren();
  app.textContent = "Loading team share mixes.";
  try {
    state.shares = await fetchJson("data/shares.json", true);
  } catch (error) {
    app.replaceChildren();
    const note = document.createElement("p");
    note.className = "keyline";
    note.textContent = "Share tables are not published yet. The next board sync will add them.";
    app.append(note);
    return;
  }
  const chartMode = (state.shareTab || "charts") === "charts";
  const toolsRow = [
    labeled("Section", select(SHARE_TABS, state.shareTab || "charts", (value) => {
      state.shareTab = value;
      remember();
      showShares();
    })),
  ];
  if (chartMode) {
    toolsRow.push(labeled("Stat", select(SHARE_STAT_OPTIONS, state.shareStat === "all" ? "pts" : state.shareStat, (value) => {
      state.shareStat = value;
      paintShares();
    })));
  } else {
    toolsRow.push(labeled("Stat", select(
      [["all", "All"], ["pts", "Points"], ["reb", "Rebounds"], ["ast", "Assists"]],
      state.shareStat,
      (value) => {
        state.shareStat = value;
        paintShares();
      },
    )));
  }
  toolsRow.push(
    labeled("Team", teamSelect()),
    labeled("Player", input(state.query, "Search a player", (value) => {
      state.query = value;
      remember(true);
      paintShares();
    })),
  );
  tools.append(...toolsRow);
  paintShares();
}

function paintShares() {
  const board = state.shares;
  if (!board) return;
  paintMeta();
  app.replaceChildren();
  const intro = document.createElement("section");
  intro.className = "panel";
  intro.append(panelHeading("Team share of points, rebounds, assists"));
  const note = document.createElement("p");
  note.className = "card-note";
  const counts = board.counts || {};
  note.textContent = `Each number is a player's cut of his team's total that night, not the raw box alone. Backtested across ${counts.player_games || 0} player-games. ${counts.links || 0} teammate share links, ${counts.opponent_effects || 0} opponent shifts, ${counts.absence_effects || 0} absence absorptions, ${counts.projections || 0} upcoming projections. Updated ${stamp(board.generated_at)}.`;
  intro.append(note);
  const how = document.createElement("p");
  how.className = "card-note";
  how.textContent = "Projections start from season share, nudge for a significant opponent effect, add absorption when a teammate is tagged out, then renormalize so active players sum to 100% per stat. The mix should move with the opponent and who is available.";
  intro.append(how);
  app.append(intro);

  const tab = state.shareTab || "charts";
  if (tab === "findings") paintShareFindings(board);
  else if (tab === "links") paintShareLinks(board);
  else if (tab === "opp") paintShareOpp(board);
  else if (tab === "absorb") paintShareAbsorb(board);
  else if (tab === "proj") paintShareProj(board);
  else paintShareCharts(board);
}

function paintShareCharts(board) {
  const charts = board.charts || [];
  const stat = state.shareStat === "all" ? "pts" : (state.shareStat || "pts");
  const statLabel = (SHARE_STAT_OPTIONS.find((item) => item[0] === stat) || ["pts", "Points"])[1];
  const filtered = charts.filter((block) => !state.team || block.team === state.team);
  if (!filtered.length) {
    const empty = document.createElement("p");
    empty.className = "keyline";
    empty.textContent = state.team
      ? `No share chart for ${state.team} yet.`
      : "No team share charts are published yet.";
    app.append(empty);
    return;
  }

  const legend = document.createElement("section");
  legend.className = "panel";
  legend.append(panelHeading(`${statLabel} share by teammate`));
  const note = document.createElement("p");
  note.className = "card-note";
  note.textContent = "One chart per team. Each line is a teammate's cut of that counting stat. X is the opponent for each team game. Hover a point for the raw count next to the share. Toggle players on or off to compare proportions. Open rings are projected shares for upcoming games; projected raw counts use that team's season-average total. A new final adds the next point on the next refresh.";
  legend.append(note);
  app.append(legend);

  const query = (state.query || "").toLowerCase();
  filtered.forEach((block) => {
    let players = block.players || [];
    if (query) {
      players = players.filter((player) => player.name.toLowerCase().includes(query));
      if (!players.length) return;
    }
    if (!state.sharePlayerOn[block.team]) state.sharePlayerOn[block.team] = {};
    const onMap = state.sharePlayerOn[block.team];
    // Default: top 5 by mean points share stay on.
    players.forEach((player, index) => {
      if (onMap[player.id] == null) onMap[player.id] = index < 5;
    });

    const card = document.createElement("section");
    card.className = "panel share-chart-card";
    const heading = document.createElement("h2");
    heading.textContent = `${block.team} · ${statLabel}`;
    card.append(heading);

    const toggles = document.createElement("div");
    toggles.className = "share-toggles";
    players.forEach((player, index) => {
      const color = SHARE_PLAYER_COLORS[index % SHARE_PLAYER_COLORS.length];
      const label = document.createElement("label");
      label.className = "share-toggle";
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = onMap[player.id] !== false;
      box.addEventListener("change", () => {
        onMap[player.id] = box.checked;
        paintShares();
      });
      const swatch = document.createElement("span");
      swatch.className = "share-swatch";
      swatch.style.background = color;
      const text = document.createElement("span");
      text.textContent = player.name;
      label.append(box, swatch, text);
      toggles.append(label);
    });
    card.append(toggles);

    const active = players.filter((player) => onMap[player.id] !== false);
    const readout = document.createElement("p");
    readout.className = "hover-readout";
    readout.textContent = "Hover a point for the opponent and each player's share.";
    const meta = document.createElement("p");
    meta.className = "card-note";
    const finals = (block.games || []).filter((game) => game.kind !== "proj").length;
    const upcoming = (block.games || []).filter((game) => game.kind === "proj").length;
    meta.textContent = upcoming
      ? `${finals} finals · ${upcoming} projected · ${active.length} player line${active.length === 1 ? "" : "s"} on`
      : `${finals} finals · ${active.length} player line${active.length === 1 ? "" : "s"} on`;
    card.append(meta, teamShareChart(block, players, active, stat, statLabel, readout), readout);
    app.append(card);
  });
}

function teamShareChart(block, players, active, stat, statLabel, readout) {
  const games = block.games || [];
  const svg = svgEl("svg");
  svg.classList.add("chart", "share-chart");
  svg.setAttribute("viewBox", "0 0 720 240");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `${block.team} ${statLabel} share by player`);

  if (!games.length || !active.length) {
    const empty = svgEl("text");
    empty.setAttribute("x", "24");
    empty.setAttribute("y", "120");
    empty.setAttribute("fill", paintColor("--muted"));
    empty.textContent = active.length ? "No games yet for this team." : "Turn on at least one player.";
    svg.append(empty);
    return svg;
  }

  const values = [];
  active.forEach((player) => {
    ((player.series && player.series[stat]) || []).forEach((value) => {
      if (value != null && Number.isFinite(Number(value))) values.push(Number(value));
    });
  });
  const low = 0;
  const high = Math.max(0.08, ...(values.length ? values : [0.08]));
  const width = 720;
  const height = 240;
  const left = 44;
  const right = 16;
  const top = 18;
  const bottom = 48;
  const count = games.length;
  const step = count === 1 ? 0 : (width - left - right) / (count - 1);
  const yFor = (value) => {
    if (high === low) return (top + height - bottom) / 2;
    return height - bottom - ((value - low) / (high - low)) * (height - top - bottom);
  };
  const xFor = (index) => left + index * step;

  [0, 0.1, 0.2, 0.3, 0.4, 0.5].filter((mark) => mark <= high + 0.0001).forEach((mark) => {
    const y = yFor(mark);
    const guide = svgEl("line");
    guide.setAttribute("x1", String(left));
    guide.setAttribute("x2", String(width - right));
    guide.setAttribute("y1", String(y));
    guide.setAttribute("y2", String(y));
    guide.setAttribute("stroke", paintColor("--line"));
    guide.setAttribute("stroke-width", "1");
    svg.append(guide);
    const label = svgEl("text");
    label.setAttribute("x", String(left - 8));
    label.setAttribute("y", String(y + 4));
    label.setAttribute("text-anchor", "end");
    label.setAttribute("fill", paintColor("--muted"));
    label.setAttribute("font-size", "11");
    label.textContent = `${Math.round(mark * 100)}%`;
    svg.append(label);
  });

  const labelEvery = count > 16 ? 2 : 1;
  games.forEach((game, index) => {
    if (index % labelEvery !== 0 && index !== count - 1) return;
    const label = svgEl("text");
    label.setAttribute("x", String(xFor(index)));
    label.setAttribute("y", String(height - 16));
    label.setAttribute("text-anchor", "middle");
    label.setAttribute("fill", game.kind === "proj" ? paintColor("--accent") : paintColor("--muted"));
    label.setAttribute("font-size", "11");
    label.textContent = game.opp || shortDate(game.date);
    svg.append(label);
  });

  active.forEach((player) => {
    const index = players.findIndex((item) => item.id === player.id);
    const color = SHARE_PLAYER_COLORS[(index < 0 ? 0 : index) % SHARE_PLAYER_COLORS.length];
    const series = (player.series && player.series[stat]) || [];
    const rawSeries = (player.raw && player.raw[stat]) || [];
    const actualPts = [];
    const projPts = [];
    series.forEach((value, gameIndex) => {
      if (value == null || !Number.isFinite(Number(value))) return;
      const point = {
        x: xFor(gameIndex),
        y: yFor(Number(value)),
        value: Number(value),
        raw: rawSeries[gameIndex],
        game: games[gameIndex],
      };
      if (games[gameIndex] && games[gameIndex].kind === "proj") projPts.push(point);
      else actualPts.push(point);
    });

    const segments = [];
    let current = [];
    series.forEach((value, gameIndex) => {
      if (value == null || !Number.isFinite(Number(value))) {
        if (current.length) segments.push(current);
        current = [];
        return;
      }
      current.push({
        x: xFor(gameIndex),
        y: yFor(Number(value)),
        projected: games[gameIndex] && games[gameIndex].kind === "proj",
      });
    });
    if (current.length) segments.push(current);

    segments.forEach((segment) => {
      const solid = [];
      const dashed = [];
      segment.forEach((point, index) => {
        if (point.projected) {
          if (!dashed.length && solid.length) dashed.push(solid[solid.length - 1]);
          dashed.push(point);
        } else {
          solid.push(point);
        }
      });
      if (solid.length > 1) {
        svg.append(poly(solid.map((item) => `${item.x},${item.y}`).join(" "), color, ""));
      } else if (solid.length === 1 && dashed.length) {
        // bridge handled via dashed start
      }
      if (dashed.length > 1) {
        svg.append(poly(dashed.map((item) => `${item.x},${item.y}`).join(" "), color, "5 4"));
      }
    });

    actualPts.forEach((item) => {
      const detail = `${block.team} ${shortDate(item.game.date)} vs ${item.game.opp}: ${player.name} ${statLabel} ${shareWithRaw(item.value, item.raw)}`;
      svg.append(dot(item.x, item.y, color, detail, readout));
    });
    projPts.forEach((item) => {
      const ring = svgEl("circle");
      ring.setAttribute("cx", item.x);
      ring.setAttribute("cy", item.y);
      ring.setAttribute("r", "7");
      ring.setAttribute("fill", paintColor("--surface"));
      ring.setAttribute("stroke", color);
      ring.setAttribute("stroke-width", "2");
      const detail = `${block.team} ${shortDate(item.game.date)} vs ${item.game.opp} projected: ${player.name} ${statLabel} ${shareWithRaw(item.value, item.raw)}`;
      const title = svgEl("title");
      title.textContent = detail;
      ring.append(title);
      ring.addEventListener("pointerenter", () => {
        readout.textContent = detail;
      });
      svg.append(ring);
      svg.append(dot(item.x, item.y, color, detail, readout));
    });
  });
  return svg;
}

function shareWithRaw(share, raw) {
  const pct = pctShare(share);
  if (raw == null || raw === "" || !Number.isFinite(Number(raw))) return pct;
  const number = Number(raw);
  const count = Number.isInteger(number) ? String(number) : number.toFixed(1);
  return `${count} (${pct})`;
}

function paintShareFindings(board) {
  const section = document.createElement("section");
  section.className = "panel";
  section.append(panelHeading("Strong patterns across the league"));
  const findings = board.findings || [];
  if (!findings.length) {
    const empty = document.createElement("p");
    empty.className = "card-note";
    empty.textContent = "No strong patterns cleared the significance gates yet.";
    section.append(empty);
  } else {
    findings.forEach((item) => {
      const card = document.createElement("article");
      card.className = "share-finding";
      const title = document.createElement("h3");
      title.textContent = `${item.title} (${item.count})`;
      const detail = document.createElement("p");
      detail.className = "card-note";
      detail.textContent = item.detail;
      card.append(title, detail);
      section.append(card);
    });
  }
  app.append(section);
}

function paintShareLinks(board) {
  const wrap = document.createElement("div");
  wrap.className = "table-wrap panel";
  wrap.append(panelHeading("Teammate share correlations"));
  const table = document.createElement("table");
  const head = document.createElement("tr");
  ["Team", "Player A", "Player B", "Stat", "Games", "r", "Read"].forEach((label) => {
    addCell(head, "th", label).classList.add("cell-text");
  });
  const thead = document.createElement("thead");
  thead.append(head);
  const tbody = document.createElement("tbody");
  const rows = (board.links || []).filter((item) => shareMatches(item.team, `${item.a} ${item.b}`, item.stat));
  rows.forEach((item) => {
    const row = document.createElement("tr");
    addCell(row, "td", item.team).classList.add("cell-text");
    addCell(row, "td", item.a).classList.add("name");
    addCell(row, "td", item.b).classList.add("name");
    addCell(row, "td", item.stat_label || item.stat).classList.add("cell-text");
    addCell(row, "td", String(item.games)).classList.add("cell-text");
    const corr = addCell(row, "td", Number(item.r).toFixed(2));
    corr.classList.add(item.r < 0 ? "share-inverse" : "share-together");
    addCell(row, "td", item.read).classList.add("cell-text", "share-read");
    tbody.append(row);
  });
  if (!rows.length) {
    const row = document.createElement("tr");
    const cell = addCell(row, "td", "No links match this filter.");
    cell.colSpan = 7;
    cell.classList.add("cell-text");
    tbody.append(row);
  }
  table.append(thead, tbody);
  wrap.append(table);
  app.append(wrap);
}

function paintShareOpp(board) {
  const wrap = document.createElement("div");
  wrap.className = "table-wrap panel";
  wrap.append(panelHeading("Share vs a specific opponent"));
  const table = document.createElement("table");
  const head = document.createElement("tr");
  ["Player", "Team", "Opp", "Stat", "Games", "Vs", "Else", "Δ", "z", "Read"].forEach((label) => {
    addCell(head, "th", label).classList.add("cell-text");
  });
  const thead = document.createElement("thead");
  thead.append(head);
  const tbody = document.createElement("tbody");
  const rows = (board.opponent || []).filter((item) => shareMatches(item.team, item.player, item.stat));
  rows.forEach((item) => {
    const row = document.createElement("tr");
    addCell(row, "td", item.player).classList.add("name");
    addCell(row, "td", item.team).classList.add("cell-text");
    addCell(row, "td", item.opponent).classList.add("cell-text");
    addCell(row, "td", item.stat_label || item.stat).classList.add("cell-text");
    addCell(row, "td", String(item.games)).classList.add("cell-text");
    addCell(row, "td", pctShare(item.share_vs)).classList.add("cell-text");
    addCell(row, "td", pctShare(item.share_else)).classList.add("cell-text");
    const delta = addCell(row, "td", signedPct(item.delta));
    delta.classList.add(item.delta >= 0 ? "share-together" : "share-inverse");
    addCell(row, "td", Number(item.z).toFixed(2)).classList.add("cell-text");
    addCell(row, "td", item.read).classList.add("cell-text", "share-read");
    tbody.append(row);
  });
  if (!rows.length) {
    const row = document.createElement("tr");
    const cell = addCell(row, "td", "No opponent effects match this filter.");
    cell.colSpan = 10;
    cell.classList.add("cell-text");
    tbody.append(row);
  }
  table.append(thead, tbody);
  wrap.append(table);
  app.append(wrap);
}

function paintShareAbsorb(board) {
  const wrap = document.createElement("div");
  wrap.className = "table-wrap panel";
  wrap.append(panelHeading("Who takes share when a teammate sits"));
  const table = document.createElement("table");
  const head = document.createElement("tr");
  ["Team", "Out", "Gainer", "Stat", "Out n", "In n", "Δ", "z", "Read"].forEach((label) => {
    addCell(head, "th", label).classList.add("cell-text");
  });
  const thead = document.createElement("thead");
  thead.append(head);
  const tbody = document.createElement("tbody");
  const rows = (board.absorb || []).filter((item) => shareMatches(item.team, `${item.out} ${item.gainer}`, item.stat));
  rows.forEach((item) => {
    const row = document.createElement("tr");
    addCell(row, "td", item.team).classList.add("cell-text");
    addCell(row, "td", item.out).classList.add("name");
    addCell(row, "td", item.gainer).classList.add("name");
    addCell(row, "td", item.stat_label || item.stat).classList.add("cell-text");
    addCell(row, "td", String(item.games_out)).classList.add("cell-text");
    addCell(row, "td", String(item.games_in)).classList.add("cell-text");
    const delta = addCell(row, "td", signedPct(item.delta));
    delta.classList.add(item.delta >= 0 ? "share-together" : "share-inverse");
    addCell(row, "td", Number(item.z).toFixed(2)).classList.add("cell-text");
    addCell(row, "td", item.read).classList.add("cell-text", "share-read");
    tbody.append(row);
  });
  if (!rows.length) {
    const row = document.createElement("tr");
    const cell = addCell(row, "td", "No absence effects match this filter.");
    cell.colSpan = 9;
    cell.classList.add("cell-text");
    tbody.append(row);
  }
  table.append(thead, tbody);
  wrap.append(table);
  app.append(wrap);
}

function paintShareProj(board) {
  const projections = board.projections || {};
  const dates = Object.keys(projections).sort();
  if (!dates.length) {
    const empty = document.createElement("p");
    empty.className = "keyline";
    empty.textContent = "No upcoming games to project yet.";
    app.append(empty);
    return;
  }
  dates.forEach((date) => {
    let rows = projections[date] || [];
    rows = rows.filter((item) => shareMatches(item.team, item.player, null));
    if (state.shareStat !== "all") {
      rows = rows.slice().sort((a, b) => (b[state.shareStat] || 0) - (a[state.shareStat] || 0));
    }
    const section = document.createElement("section");
    section.className = "panel";
    section.append(panelHeading(`${longDate(date)} projected mix`));
    if (!rows.length) {
      const note = document.createElement("p");
      note.className = "card-note";
      note.textContent = "No projected players match this filter.";
      section.append(note);
      app.append(section);
      return;
    }
    const table = document.createElement("table");
    const head = document.createElement("tr");
    ["Game", "Team", "Player", "Avail", "PTS", "REB", "AST", "Drivers"].forEach((label) => {
      addCell(head, "th", label).classList.add("cell-text");
    });
    const thead = document.createElement("thead");
    thead.append(head);
    const tbody = document.createElement("tbody");
    rows.forEach((item) => {
      const row = document.createElement("tr");
      addCell(row, "td", item.game).classList.add("cell-text");
      addCell(row, "td", item.team).classList.add("cell-text");
      addCell(row, "td", item.player).classList.add("name");
      const avail = addCell(row, "td", item.avail || "");
      avail.classList.add("cell-text");
      if (item.avail === "risk") avail.classList.add("share-risk");
      addCell(row, "td", pctShare(item.pts)).classList.add("cell-text");
      addCell(row, "td", pctShare(item.reb)).classList.add("cell-text");
      addCell(row, "td", pctShare(item.ast)).classList.add("cell-text");
      addCell(row, "td", item.drivers || "").classList.add("cell-text", "share-read");
      tbody.append(row);
    });
    table.append(thead, tbody);
    const wrap = document.createElement("div");
    wrap.className = "table-wrap";
    wrap.append(table);
    section.append(wrap);
    app.append(section);
  });
}

function shareMatches(team, name, stat) {
  if (state.team && team !== state.team) return false;
  if (state.query && !(name || "").toLowerCase().includes(state.query.toLowerCase())) return false;
  if (stat && state.shareStat !== "all" && stat !== state.shareStat) return false;
  return true;
}

function pctShare(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "";
  return `${(number * 100).toFixed(1)}%`;
}

function signedPct(value) {
  const number = Number(value) * 100;
  if (!Number.isFinite(number)) return "";
  const sign = number > 0 ? "+" : "";
  return `${sign}${number.toFixed(1)}%`;
}

function panelHeading(text) {
  const heading = document.createElement("h2");
  heading.textContent = text;
  return heading;
}

// Fresh reads skip every cache. Other reads are keyed to the publish, so a new publish is never served stale.
async function fetchJson(path, fresh) {
  const publish = state.manifest ? encodeURIComponent(state.manifest.generated_at) : "";
  const href = `${path}${path.includes("?") ? "&" : "?"}${fresh ? `t=${Date.now()}` : `v=${publish}`}`;
  const response = await fetch(href, fresh ? { cache: "no-store" } : undefined);
  if (!response.ok) throw new Error(`${path} returned ${response.status}`);
  return response.json();
}

const OU_CODES = {
  "Total Points": "pts",
  "Total Rebounds": "reb",
  "Total Assists": "ast",
  "Total 3-Point Field Goals": "fg3m",
  "Total Steals": "stl",
  "Total Blocks": "blk",
  "Total Turnovers": "tov",
  "Total Points and Rebounds": "pr",
  "Total Points and Assists": "pa",
  "Total Assists and Rebounds": "ra",
  "Total Points, Rebounds, and Assists": "pra",
  "Total Steals and Blocks": "sb",
};

const MILESTONE_CODES = {
  "Points Milestones": "pts_ms",
  "Rebounds Milestones": "reb_ms",
  "Assists Milestones": "ast_ms",
  "3-Point Field Goals Milestones": "fg3m_ms",
  "Steals Milestones": "stl_ms",
  "Blocks Milestones": "blk_ms",
  "Turnovers Milestones": "tov_ms",
  "Points + Rebounds Milestones": "pr_ms",
  "Points + Assists Milestones": "pa_ms",
  "Rebounds + Assists Milestones": "ra_ms",
  "Points + Assists + Rebounds Milestones": "pra_ms",
  "Steals + Blocks Milestones": "sb_ms",
};

const YES_CODES = {
  "First Basket": "first",
  "1st Team FG Scorer": "teamfg",
  "1st Team FG Scorer Exact": "teamfg",
  "1st 3PT FG Scorer": "first3",
  "To Record a Double Double": "dd",
  "To Record a Triple Double": "td",
};

const QUARTER_WORDS = { "1st": 1, "2nd": 2, "3rd": 3, "4th": 4 };
const QUARTER_TOTAL_WORD = { First: 1, Second: 2, Third: 3, Fourth: 4 };
const QUARTER_STAT = {
  Points: "pts",
  Rebounds: "reb",
  Assists: "ast",
  Steals: "stl",
  Blocks: "blk",
  "3-Point Field Goals": "fg3m",
  Turnovers: "tov",
};
const FIELD_CODES = {
  pts: "pts",
  reb: "reb",
  ast: "ast",
  fg3m: "fg3m",
  stl: "stl",
  blk: "blk",
  tov: "tov",
  "pts,reb": "pr",
  "pts,ast": "pa",
  "ast,reb": "ra",
  "reb,ast": "ra",
  "pts,reb,ast": "pra",
  "stl,blk": "sb",
};
const QUARTER_RE = /^(Points|Rebounds|Assists|Steals|Blocks|3-Point Field Goals|Turnovers)(?: \+ (Rebounds|Assists|Blocks))?(?: \+ (Rebounds|Assists))? Milestones - (1st|2nd|3rd|4th) Quarter$/;
const QUARTER_TOTAL_RE = /^Total (First|Second|Third|Fourth) Quarter (Points|Rebounds|Assists|Steals|Blocks|3-Point Field Goals|Turnovers)$/;

function easternToday() {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const bag = {};
  parts.forEach((part) => {
    bag[part.type] = part.value;
  });
  return `${bag.year}-${bag.month}-${bag.day}`;
}

function addDays(iso, days) {
  const [year, month, day] = iso.split("-").map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

function slateIsOpen(date) {
  const today = easternToday();
  return date >= today && date <= addDays(today, 2);
}

function gameHasLines(game) {
  return (game.rows || []).some((row) => (row.props || []).length);
}

function dayNeedsLines(day) {
  return ((day && day.games) || []).some((game) => game.status !== "final" && !gameHasLines(game));
}

function lineStatus(game) {
  if (state.checking && slateIsOpen(state.date)) return "Checking whether lines are posted.";
  if (game && game.note === "lines could not be checked") return "Lines could not be checked. Reload to try again.";
  return "Lines are not posted yet.";
}

function datesToRefresh() {
  const today = easternToday();
  const wanted = new Set();
  for (let offset = 0; offset < 3; offset += 1) wanted.add(addDays(today, offset));
  if (state.date) wanted.add(state.date);
  return [...wanted].filter((date) => knownDate(date)).sort();
}

// Recheck today and the next two days after first paint. Use a fresh copy of the published slate, and fill from ESPN when that file still has no lines.
async function refreshOpenSlates() {
  state.checking = true;
  try {
    const dates = datesToRefresh();
    const first = dates.includes(state.date) ? state.date : dates[0];
    const rest = dates.filter((date) => date !== first);
    if (first) await refreshSlate(first);
    await Promise.all(rest.map(async (date) => {
      try {
        await refreshSlate(date);
      } catch (error) {
        return error;
      }
    }));
  } finally {
    const wasChecking = state.checking;
    state.checking = false;
    if (wasChecking && state.view === "board" && state.day && dayNeedsLines(state.day)) paintBoard();
  }
}

async function refreshSlate(date) {
  const remote = await fetchJson(`data/days/${date}.json`, true);
  if (!dayNeedsLines(remote)) {
    adoptDay(date, remote);
    return;
  }
  const filled = await populateDay(remote);
  if (filled) adoptDay(date, remote);
}

function adoptDay(date, day) {
  state.liveDays[date] = day;
  if (state.view === "board" && state.date === date) {
    state.day = day;
    paintBoard();
  }
  if (state.view === "player" && state.logs && state.season) paintPlayer();
}

async function populateDay(day) {
  const pending = (day.games || []).filter((game) => game.status !== "final" && !gameHasLines(game));
  if (!pending.length) return false;
  await ensureLookups();
  const filled = await mapPool(pending, 4, (game) => loadGameLines(game));
  return filled.some(Boolean);
}

async function mapPool(items, limit, worker) {
  const results = new Array(items.length);
  let cursor = 0;
  async function run() {
    while (cursor < items.length) {
      const index = cursor;
      cursor += 1;
      results[index] = await worker(items[index]);
    }
  }
  const workers = Math.min(limit, items.length);
  await Promise.all(Array.from({ length: workers }, () => run()));
  return results;
}

async function loadGameLines(game) {
  try {
    const items = await fetchPropBets(game.id);
    if (!items || !items.length) return false;
    let odds = null;
    try {
      odds = await fetchOdds(game.id);
    } catch (error) {
      odds = null;
    }
    mergeGame(game, items, odds);
    return true;
  } catch (error) {
    game.note = "lines could not be checked";
    return false;
  }
}

async function fetchPropBets(eventId) {
  const rows = [];
  let page = 1;
  let pageCount = 1;
  while (page <= pageCount) {
    const payload = await fetchExternal(propUrl(eventId, page));
    if (!payload) return page === 1 ? null : rows;
    if (page === 1) pageCount = Math.min(Number(payload.pageCount || 1), 6);
    rows.push(...(payload.items || []));
    page += 1;
  }
  return rows;
}

function propUrl(eventId, page) {
  return `https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/events/${eventId}/competitions/${eventId}/odds/100/propBets?limit=500&page=${page}`;
}

async function fetchOdds(eventId) {
  const payload = await fetchExternal(
    `https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/events/${eventId}/competitions/${eventId}/odds/100`,
  );
  if (!payload) return null;
  const body = payload.items ? payload.items[0] : payload;
  if (!body) return null;
  const total = Number(body.overUnder);
  return {
    spread: body.details || "",
    total: Number.isFinite(total) ? total : null,
  };
}

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchExternal(url) {
  let lastError = null;
  for (let attempt = 0; attempt < 3; attempt += 1) {
    let response;
    try {
      response = await fetch(url, { cache: "no-store" });
    } catch (error) {
      lastError = error;
      if (attempt === 2) throw error;
      await wait(350 * (attempt + 1));
      continue;
    }
    if (response.ok) return response.json();
    lastError = new Error(`${url} returned ${response.status}`);
    if (response.status === 404 && attempt === 2) return null;
    if (response.status !== 404 && response.status !== 429 && response.status < 500) throw lastError;
    await wait(350 * (attempt + 1));
  }
  throw lastError;
}

async function ensureLookups() {
  if (!state.lookups) {
    state.lookups = (async () => {
      const jobs = [];
      if (!state.season) {
        jobs.push(fetchJson("data/season.json").then((data) => {
          state.season = data;
        }));
      }
      if (!state.logs) {
        jobs.push(fetchJson("data/logs.json").then((data) => {
          state.logs = data;
        }));
      }
      await Promise.all(jobs);
      state.playerIndex = new Map((state.season.players || []).map((player) => [String(player.id), player]));
    })();
  }
  try {
    await state.lookups;
  } catch (error) {
    state.lookups = null;
  }
}

function mergeGame(game, items, odds) {
  const grouped = new Map();
  collapseProps(items).forEach((prop) => {
    const list = grouped.get(prop.player_id) || [];
    list.push(prop);
    grouped.set(prop.player_id, list);
  });
  const rows = (game.rows || []).map((row) => {
    const props = grouped.get(String(row.id));
    if (!props) return row;
    return { ...row, props: packProps(props, row) };
  });
  const seen = new Set(rows.map((row) => String(row.id)));
  grouped.forEach((props, playerId) => {
    if (seen.has(playerId)) return;
    rows.push(newRow(playerId, props));
  });
  rows.sort((left, right) => orderKey(left, game) - orderKey(right, game) || left.name.localeCompare(right.name));
  game.rows = rows;
  game.note = "";
  if (odds && odds.spread) game.spread = odds.spread;
  if (odds && odds.total != null) game.total = odds.total;
}

function packProps(props) {
  return sortProps(props.map(compactProp));
}

function sortProps(props) {
  return props.sort((left, right) => {
    if (left.k !== right.k) return left.k < right.k ? -1 : 1;
    if (left.m !== right.m) return left.m < right.m ? -1 : 1;
    return (left.line || "").localeCompare(right.line || "");
  });
}

function newRow(playerId, props) {
  const person = (state.playerIndex && state.playerIndex.get(String(playerId))) || {};
  const row = {
    id: String(playerId),
    name: person.name || `Player ${playerId}`,
    team: person.team || "",
    pos: person.pos || "",
    min: "",
    starter: false,
    role: "",
    rank: 90,
    avail: "",
    avail_label: "",
    avail_note: "",
    stat: null,
    props: [],
  };
  row.props = packProps(props);
  return row;
}

function compactProp(prop) {
  const packed = {
    m: prop.market,
    c: prop.code,
    k: prop.kind,
    line: prop.line || "",
    r: "pending",
  };
  if (prop.line_open && prop.line_open !== prop.line) packed.open = prop.line_open;
  if (prop.price_a) packed.a = prop.price_a;
  if (prop.price_b) packed.b = prop.price_b;
  return packed;
}

function collapseProps(rows) {
  const grouped = new Map();
  rows.forEach((row) => {
    const playerId = athleteId(row);
    if (!playerId) return;
    const market = (row.type && row.type.name) || "Unknown";
    const kind = kindFor(market);
    const current = (row.current && row.current.target) || {};
    const opened = (row.open && row.open.target) || {};
    const odds = row.odds || {};
    const line = current.displayValue || (odds.total && odds.total.value) || "";
    const lineOpen = opened.displayValue || (odds.total && odds.total.open) || "";
    const american = odds.american || {};
    const lineKey = kind === "milestone" ? line : "";
    const key = `${playerId}|${market}|${lineKey}`;
    let entry = grouped.get(key);
    if (!entry) {
      entry = {
        player_id: playerId,
        market,
        kind,
        code: codeFor(market),
        line: line || "",
        line_open: lineOpen || "",
        prices: [],
      };
      grouped.set(key, entry);
    }
    if (line) entry.line = line;
    if (lineOpen && !entry.line_open) entry.line_open = lineOpen;
    entry.prices.push([american.value, american.open]);
  });
  const collapsed = [];
  grouped.forEach((entry) => {
    const prices = entry.prices.slice().sort((left, right) => americanValue(left[0]) - americanValue(right[0]));
    const first = prices[0] || [null, null];
    const second = prices[1] || [null, null];
    collapsed.push({
      player_id: entry.player_id,
      market: entry.market,
      code: entry.code,
      kind: entry.kind,
      line: entry.line || "",
      line_num: parseLine(entry.line),
      line_open: entry.line_open || "",
      price_a: first[0],
      price_b: second[0],
    });
  });
  return collapsed;
}

function athleteId(row) {
  const athlete = row.athlete || {};
  if (athlete.id) return String(athlete.id);
  const ref = athlete.$ref || "";
  const marker = "/athletes/";
  const at = ref.indexOf(marker);
  if (at < 0) return "";
  return ref.slice(at + marker.length).split("?")[0];
}

function kindFor(market) {
  if (OU_CODES[market] || quarterTotalSpec(market)) return "ou";
  if (MILESTONE_CODES[market] || market.includes("Milestones")) return "milestone";
  if (YES_CODES[market]) return "yesno";
  return "other";
}

function codeFor(market) {
  if (OU_CODES[market]) return OU_CODES[market];
  if (MILESTONE_CODES[market]) return MILESTONE_CODES[market];
  if (YES_CODES[market]) return YES_CODES[market];
  const quarter = quarterSpec(market) || quarterTotalSpec(market);
  if (quarter) return `${quarter.stat}_q${quarter.period}`;
  const slug = market.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
  return (slug || "other").slice(0, 40);
}

function quarterTotalSpec(market) {
  const match = QUARTER_TOTAL_RE.exec(market);
  if (!match) return null;
  return { stat: QUARTER_STAT[match[2]], period: QUARTER_TOTAL_WORD[match[1]] };
}

function quarterSpec(market) {
  const match = QUARTER_RE.exec(market);
  if (!match) return null;
  const names = [match[1], match[2], match[3]].filter(Boolean);
  return { stat: codeForFields(names), period: QUARTER_WORDS[match[4]] };
}

function codeForFields(names) {
  const key = names.map((name) => QUARTER_STAT[name]).join(",");
  return FIELD_CODES[key] || key.replace(/,/g, "_");
}

function parseLine(display) {
  if (!display) return null;
  const value = Number(String(display).replace("+", "").trim());
  return Number.isFinite(value) ? value : null;
}

function americanValue(price) {
  if (!price) return 0;
  const value = Number(String(price).replace("+", ""));
  return Number.isFinite(value) ? value : 0;
}

function formatNumber(value) {
  const text = Number(value).toFixed(1);
  return text.endsWith(".0") ? text.slice(0, -2) : text;
}
