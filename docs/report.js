"use strict";

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}

const pct = (value, digits = 1) => (value == null ? "n/a" : `${(value * 100).toFixed(digits)}%`);
const fmt = (value) => (value == null ? "-" : Number.isInteger(value) ? String(value) : value.toFixed(1));

function prettyDate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}

function stat(label, value, sub, tone) {
  const box = el("div", `rp-stat ${tone || ""}`);
  box.append(el("small", "", label), el("b", "", value), el("span", "", sub || ""));
  return box;
}

function section(title, lead) {
  const wrap = el("section", "rp-section");
  wrap.append(el("h2", "", title));
  if (lead) wrap.append(el("p", "rp-lead", lead));
  return wrap;
}

function headline(data) {
  const t = data.tiers;
  const wrap = section(
    "Where accuracy stands",
    "The target is an 80% hit rate. It is judged on the tier that can honestly reach it: the locked safe rung. At the posted line the book is efficient, so nothing clears 80% there."
  );
  const grid = el("div", "rp-stats");
  const locked = t.locked_all;
  grid.append(stat("Locked safe (goal 80%)", pct(locked.rate), `${locked.hit} of ${locked.n} · ${data.target_met ? "goal met" : "below goal"}`, data.target_met ? "good" : "bad"));
  grid.append(stat("Locked, first half", pct(t.locked_first.rate), `${t.locked_first.hit} of ${t.locked_first.n}`, "good"));
  grid.append(stat("Locked, second half", pct(t.locked_second.rate), `${t.locked_second.hit} of ${t.locked_second.n}`, "good"));
  grid.append(stat("Shine pick at the line", pct(t.shine_main && t.shine_main.rate), t.shine_main ? `${t.shine_main.hit} of ${t.shine_main.n} · not near 80%` : "", "bad"));
  grid.append(stat("Shine pick, safer rung", pct(t.shine_safer && t.shine_safer.rate), t.shine_safer ? `${t.shine_safer.hit} of ${t.shine_safer.n}` : ""));
  grid.append(stat("Any role-player over at the line", pct(t.line_base.rate), `${t.line_base.n.toLocaleString()} legs · the honest baseline`));
  wrap.append(grid);

  const fwd = t.locked_forward;
  const fp = t.forward_picks;
  const note = el("p", "rp-note");
  note.textContent = fwd.n || fp.n
    ? `Forward ledger since ${prettyDate(data.forward_start)} (rules fixed before these picks): locked safe ${fwd.hit} of ${fwd.n}; Shine picks at the line ${fp.hit} of ${fp.n}, their safer rung ${fp.safer_hit} of ${fp.n}.`
    : `Forward ledger starts ${prettyDate(data.forward_start)}. Everything above was chosen with this season's data, so it is in-sample. Picks from that date on are the real out-of-sample test and will be counted here.`;
  wrap.append(note);
  const price = el("p", "rp-note");
  price.textContent = `Accuracy is not profit: locked rungs are priced short, so their return at book prices is about ${pct(locked.roi, 1)} per leg. Treat the tier as a high-hit-rate leg for parlays, not as an edge.`;
  wrap.append(price);
  return wrap;
}

function legTable(rows, locked) {
  const table = el("div", "rp-table");
  const head = el("div", "rp-row rp-head");
  ["Player", "Market", "Line", "Final", locked ? "Safe rung" : "Safer rung", "Room"].forEach((text) => head.append(el("span", "", text)));
  table.append(head);
  rows.forEach((row) => {
    const hit = locked ? row.safe_hit : row.hit;
    const line = el("div", `rp-row ${hit ? "hit" : "miss"}`);
    line.append(
      el("span", "name", `${row.name} (${row.team})`),
      el("span", "", row.code),
      el("span", "", locked ? `o${fmt(row.line)}` : `o${fmt(row.line)}`),
      el("span", "", fmt(row.act)),
      el("span", "", row.safe != null ? `${fmt(row.safe)}+ ${row.safe_hit ? "hit" : "miss"}` : "-"),
      el("span", "", row.safe_room != null ? `${row.safe_room} SD` : "-")
    );
    table.append(line);
  });
  return table;
}

function diagnosisBlock(item) {
  const box = el("div", "rp-diag");
  const diag = item.diagnosis;
  box.append(el("p", "rp-diag-title", `${item.name}, ${item.code} o${fmt(item.line)}: finished ${fmt(item.act)} (${diag.z >= 0 ? "+" : ""}${diag.z} SD vs his mean)`));
  const list = el("ul", "");
  diag.causes.forEach((cause) => list.append(el("li", "", cause)));
  box.append(list);
  box.append(el("p", "rp-verdict", `Could we have known? ${diag.verdict}`));
  if (item.plus && item.plus.length) box.append(el("p", "rp-tags", `What the card saw: ${item.plus.join(", ")}${item.minus && item.minus.length ? ` · against: ${item.minus.join(", ")}` : ""} (edge ${item.setup >= 0 ? "+" : ""}${item.setup}).`));
  return box;
}

function nightCard(night, open) {
  const fold = el("details", "rp-night");
  fold.open = !!open;
  const locked = night.locked.length ? `locked safe ${night.locked_hits}/${night.locked.length}` : "no locked list";
  const picks = night.picks.length ? `Shine ${night.pick_hits}/${night.picks.length} at the line, ${night.pick_safe_hits}/${night.picks.length} safer` : "no Shine picks";
  fold.append(el("summary", "", `${prettyDate(night.date)} · ${picks} · ${locked}`));
  const body = el("div", "rp-night-body");
  const games = el("p", "rp-games", night.games.map((g) => `${g.away} ${g.away_score ?? "-"} @ ${g.home} ${g.home_score ?? "-"}${g.spread ? ` (${g.spread})` : ""}`).join("  ·  "));
  body.append(games);
  if (night.picks.length) {
    body.append(el("h3", "", "Shine picks"));
    body.append(legTable(night.picks, false));
  }
  if (night.locked.length) {
    body.append(el("h3", "", "Locked safe"));
    body.append(legTable(night.locked, true));
  }
  if (night.misses.length) {
    body.append(el("h3", "", "Why we missed"));
    night.misses.forEach((miss) => {
      const wrap = el("div", "rp-miss");
      wrap.append(el("span", "rp-tier", miss.tier));
      wrap.append(diagnosisBlock(miss));
      body.append(wrap);
    });
  } else if (night.picks.length || night.locked.length) {
    body.append(el("p", "rp-note", "No misses on this card."));
  }
  fold.append(body);
  return fold;
}

function lessonCard(lesson, spotlights) {
  const card = el("article", "rp-lesson");
  card.append(el("p", "rp-date", prettyDate(lesson.date)));
  card.append(el("h3", "", lesson.title));
  const rows = [["What went wrong", lesson.missed], ["Why", lesson.why]];
  rows.forEach(([label, text]) => {
    if (!text) return;
    const block = el("div", "rp-kv");
    block.append(el("small", "", label), el("p", "", text));
    card.append(block);
  });
  const key = lesson.player ? `${lesson.date}:${lesson.player}:${lesson.code}` : null;
  if (key && spotlights[key]) {
    const spot = spotlights[key];
    const block = el("div", "rp-kv");
    block.append(el("small", "", "Automatic diagnosis"));
    block.append(diagnosisBlock(spot));
    card.append(block);
  }
  const added = el("div", "rp-kv");
  added.append(el("small", "", "What we added"));
  if (lesson.added && lesson.added.length) {
    const list = el("ul", "");
    lesson.added.forEach((text) => list.append(el("li", "", text)));
    added.append(list);
  } else {
    added.append(el("p", "", "Nothing. There was no pregame signal to learn from."));
  }
  card.append(added);
  if (lesson.evidence) {
    const block = el("div", "rp-kv");
    block.append(el("small", "", "Evidence"), el("p", "", lesson.evidence));
    card.append(block);
  }
  return card;
}

function ruleTable(data) {
  const wrap = section(
    "What the backtest says about each rule",
    `Overs at the posted line for role players, split at ${prettyDate(data.split)} so a rule must hold in both halves. Base rate is about 50%. Hit rate here is the share of overs that cleared.`
  );
  const table = el("div", "rp-table rp-rules");
  const head = el("div", "rp-row rp-head");
  ["Rule", "First half", "Second half", "Verdict", "What we did"].forEach((text) => head.append(el("span", "", text)));
  table.append(head);
  data.rules.forEach((rule) => {
    const tone = rule.verdict.startsWith("holds") ? "hit" : "";
    const row = el("div", `rp-row ${tone}`);
    row.append(
      el("span", "name", `${rule.rule} (n=${rule.n})`),
      el("span", "", `${pct(rule.first, 0)} (${rule.n1})`),
      el("span", "", `${pct(rule.second, 0)} (${rule.n2})`),
      el("span", "", rule.verdict),
      el("span", "act", rule.action)
    );
    table.append(row);
  });
  wrap.append(table);
  return wrap;
}

function setupSection(data) {
  const wrap = section(
    "Does the edge score predict overs at the line?",
    "Partly. It is useful for avoiding bad spots. It does not reliably find winners: the top of the scale did not hold up in the second half."
  );
  const table = el("div", "rp-table");
  const head = el("div", "rp-row rp-head");
  ["Edge score", "First half", "Second half"].forEach((text) => head.append(el("span", "", text)));
  table.append(head);
  data.setup.rows.forEach((row) => {
    const line = el("div", "rp-row");
    line.append(el("span", "name", row.bucket), el("span", "", `${pct(row.first, 0)} (${row.n1})`), el("span", "", `${pct(row.second, 0)} (${row.n2})`));
    table.append(line);
  });
  const top = el("div", "rp-row");
  top.append(el("span", "name", "Best five each night"), el("span", "", `${pct(data.setup.top5_first, 0)} (${data.setup.top5_first_n})`), el("span", "", `${pct(data.setup.top5_second, 0)} (${data.setup.top5_second_n})`));
  table.append(top);
  wrap.append(table);
  wrap.append(el("p", "rp-note", "The rule weights were set using this same season, so the first half looks better than the second. Treat the forward ledger as the true test."));
  return wrap;
}

function safeSection(data) {
  const wrap = section(
    "Why the locked safe tier works",
    "A safer rung is only as safe as the room under the line, measured in his own standard deviations. Room is what Murray's 25-PRA rung lacked (0.89 SD)."
  );
  const ladder = el("div", "rp-table");
  const head = el("div", "rp-row rp-head");
  ["Room under the line", "Legs", "Safer rung hit rate"].forEach((text) => head.append(el("span", "", text)));
  ladder.append(head);
  data.safe_grid.room_ladder.forEach((row) => {
    const line = el("div", "rp-row");
    line.append(el("span", "name", row.room), el("span", "", String(row.n)), el("span", "", pct(row.rate)));
    ladder.append(line);
  });
  wrap.append(ladder);
  wrap.append(el("h3", "", "Gate settings tried"));
  const grid = el("div", "rp-table rp-grid");
  const gh = el("div", "rp-row rp-head");
  ["Clear rate", "Room", "Last ten", "First half", "Second half", "Per night"].forEach((text) => gh.append(el("span", "", text)));
  grid.append(gh);
  data.safe_grid.cells.forEach((cell) => {
    const row = el("div", `rp-row ${cell.chosen ? "hit" : ""}`);
    row.append(
      el("span", "name", `${Math.round(cell.clear * 100)}%+${cell.chosen ? " (chosen)" : ""}`),
      el("span", "", `${cell.room} SD`),
      el("span", "", `${cell.k10}/10`),
      el("span", "", `${pct(cell.first, 0)} (${cell.n1})`),
      el("span", "", `${pct(cell.second, 0)} (${cell.n2})`),
      el("span", "", String(cell.per_night))
    );
    grid.append(row);
  });
  wrap.append(grid);
  wrap.append(el("p", "rp-note", "Every setting tried hit 88% or better in both halves, so the result does not hinge on one lucky cell. The chosen row keeps about ten players a night."));
  return wrap;
}

function chatgptSection(store) {
  const wrap = section(
    "ChatGPT daily findings",
    "Notes from the NBA Model Progressive Daily Learning chat. A finding changes a Prop Comp score or gate after the split-half test adopts it."
  );
  if (store && store.thread) {
    const link = el("p", "rp-note");
    const anchor = document.createElement("a");
    anchor.href = store.thread;
    anchor.target = "_blank";
    anchor.rel = "noopener";
    anchor.textContent = store.thread_title || "Open the ChatGPT source of truth";
    link.append(anchor);
    wrap.append(link);
  }
  if (store && store.board && ((store.board.lines || []).length || store.board.decision)) {
    const lines = (store.board.lines || []).map((item) => `${item.name} ${item.threshold}`).join(" · ");
    wrap.append(el(
      "p",
      "rp-note",
      `ChatGPT paper board${store.board.date ? ` ${store.board.date}` : ""}${store.board.decision ? `: ${store.board.decision}` : ""}${lines ? `. ${lines}` : ""}. Separate from Prop Comp Challenge Double and walk-forward grades.`
    ));
  }
  const days = (store && store.days) || [];
  if (!days.length) {
    wrap.append(el("p", "rp-note", "No ChatGPT findings have landed yet."));
    return wrap;
  }
  const list = el("div", "rp-lessons");
  days.forEach((day) => {
    const card = el("article", "rp-lesson");
    card.append(el("p", "rp-date", `${prettyDate(day.date)}${day.model_version ? ` · model ${day.model_version}` : ""} · notes only`));
    card.append(el("h3", "", day.summary || "Daily audit"));
    (day.findings || []).forEach((item) => {
      const block = el("div", "rp-kv");
      block.append(el("small", "", `${item.status || "proposed"}${item.feature ? ` · ${item.feature}` : ""}`));
      block.append(el("p", "", item.detail ? `${item.title}. ${item.detail}` : item.title));
      card.append(block);
    });
    list.append(card);
  });
  wrap.append(list);
  return wrap;
}

function render(data) {
  const root = document.getElementById("report");
  root.textContent = "";
  document.getElementById("meta").textContent = data.generated_at ? `Updated ${data.generated_at} ET` : "";

  const intro = el("section", "rp-section");
  intro.append(el("h2", "", "Report in plain terms"));
  const list = el("ul", "rp-plain");
  [
    "Every night this page is rebuilt from the card as it stood before tip, then graded against the box scores.",
    "Misses get an automatic diagnosis: minutes, shot volume, blowout, lost favorite, or plain variance.",
    "Rules are tested against the whole season in two halves. A rule that only works in one half is rejected, even if it would have fixed last night.",
    "The 80% target is met on the locked safe tier. At the posted line the honest rate is about 52%; the book prices that side well.",
  ].forEach((text) => list.append(el("li", "", text)));
  intro.append(list);
  root.append(intro);
  root.append(headline(data));

  const last = section("Last graded night");
  if (data.nights.length) last.append(nightCard(data.nights[0], true));
  root.append(last);

  root.append(chatgptSection(data.chatgpt));

  const lessons = section("What we got wrong and what changed", "Newest first. Each entry says what went wrong, why, what was added, and the backtest evidence.");
  const ordered = [...data.lessons].sort((a, b) => (a.date < b.date ? 1 : -1));
  const lessonList = el("div", "rp-lessons");
  ordered.forEach((lesson) => lessonList.append(lessonCard(lesson, data.spotlights || {})));
  lessons.append(lessonList);
  root.append(lessons);

  root.append(ruleTable(data));
  root.append(setupSection(data));
  root.append(safeSection(data));

  const history = section("Earlier nights");
  data.nights.slice(1).forEach((night) => history.append(nightCard(night, false)));
  root.append(history);
}

Promise.all([
  fetch(`data/postmortem.json?t=${Date.now()}`).then((response) => {
    if (!response.ok) throw new Error(response.status);
    return response.json();
  }),
  fetch(`data/chatgpt_findings.json?t=${Date.now()}`).then((response) => (response.ok ? response.json() : null)).catch(() => null),
])
  .then(([data, chatgpt]) => {
    data.chatgpt = chatgpt;
    render(data);
  })
  .catch((error) => {
    document.getElementById("report").textContent = `Could not load the report (${error.message}).`;
  });
