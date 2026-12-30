// Anchor: tonight's picks, who leads each team, and a coverage map of every ladder.
// Data comes from day.anchor (propcomp/anchor.py) and data/anchor.json (the walk-forward record).

const MAP_CODES = [
  ["pts", "PTS"], ["reb", "REB"], ["ast", "AST"], ["fg3m", "3PM"], ["fg3a", "3PA"],
];

function foldDefault(key, fallback) {
  return state.heroFolds[key] == null ? fallback : state.heroFolds[key];
}

function anchorKey(leg) {
  return `${leg.game}:${leg.id}:${leg.code}`;
}

function anchorLegs(day) {
  const games = (day && day.anchor && day.anchor.games) || {};
  return Object.values(games).flatMap((game) => game.legs || []);
}

function anchorPicks(day) {
  const refs = (day && day.anchor && day.anchor.picks) || [];
  const legs = anchorLegs(day);
  return refs
    .map((ref) => legs.find((leg) => leg.game === ref.game && leg.id === ref.id && leg.code === ref.code))
    .filter(Boolean);
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function pct(value) {
  return `${Math.round(Number(value) * 100)}%`;
}

function signedRate(value) {
  const number = Number(value) * 100;
  return `${number >= 0 ? "+" : ""}${number.toFixed(1)}%`;
}

function lastName(name) {
  const parts = String(name).split(" ");
  const tail = parts[parts.length - 1];
  return /^(Jr\.?|Sr\.?|II|III|IV)$/.test(tail) && parts.length > 2 ? parts[parts.length - 2] : tail;
}

function legPeg(leg, tier) {
  const index = leg.play ? leg.play[tier] : null;
  return index == null ? null : leg.pegs[index];
}

// "o25.5" for the main line, "20+" for a rung.
function pegLabel(leg, peg) {
  if (peg.main) {
    return leg.line != null ? `o${formatNumber(leg.line)}` : `~${formatNumber(peg.line)}`;
  }
  return `${formatNumber(peg.line)}+`;
}

function setupTone(score) {
  if (score >= 5) return "hot";
  if (score >= 4) return "good";
  if (score <= -1) return "bad";
  return "info";
}

function setupText(score) {
  return `Setup ${score > 0 ? "+" : ""}${score}`;
}

function setupTip(leg) {
  const score = (leg.setup && leg.setup.score) || 0;
  return `Predictive edge ${score > 0 ? "+" : ""}${score}: vacancy, soft/tough matchup by position, pace, locked minutes, usage, returns/comebacks, usage soak when a star returns, grind vs high totals, fragile thin favorites after blowouts, and H2H — not the posted line. Opp outs do not count as soft when the positional matchup is already tough. Picks need +4, or +3 for a clear favorite lead (never on a fragile favorite). Lines only add cushion badges after.`;
}

function tipOn(node, text) {
  if (!text) return node;
  node.addEventListener("pointerenter", () => showTip(node, text));
  node.addEventListener("pointerleave", hideTip);
  node.addEventListener("click", (event) => {
    event.stopPropagation();
    showTip(node, text);
    setTimeout(hideTip, 3600);
  });
  return node;
}

function anchorPill(tag) {
  return tipOn(el("span", `pill ${tag.k || "info"}`, tag.t), tag.tip);
}

function setupPills(leg, limit) {
  const row = el("div", "pills");
  const juice = ((leg.juice && leg.juice.badges) || []).map((item) => ({
    t: item.t, tip: item.tip, k: item.k || "info",
  }));
  const all = [
    ...((leg.setup && leg.setup.plus) || []).map((item) => ({ t: item.t, tip: item.tip, k: "good" })),
    ...((leg.setup && leg.setup.minus) || []).map((item) => ({ t: item.t, tip: item.tip, k: "warn" })),
    ...juice,
    ...(leg.tags || []),
  ];
  all.slice(0, limit || 8).forEach((tag) => row.append(anchorPill(tag)));
  return row;
}

// One bar per game, oldest to newest. Green cleared the mark, red fell short.
function anchorSpark(values, mark, tall) {
  const wrap = el("div", tall ? "spark tall" : "spark");
  const top = Math.max(...values, mark || 0, 1);
  values.forEach((value) => {
    const bar = document.createElement("i");
    bar.style.height = `${Math.max(6, Math.round((value / top) * 100))}%`;
    if (mark != null && value <= mark) bar.className = "under";
    bar.title = String(value);
    wrap.append(bar);
  });
  if (mark != null) {
    const rule = el("span", "spark-line");
    rule.style.bottom = `${Math.round((mark / top) * 100)}%`;
    wrap.append(rule);
  }
  return wrap;
}

// Red at a rung he rarely reaches, green at one he almost always does.
function heatColor(share, alpha) {
  const hue = Math.round(352 + 156 * Math.min(1, Math.max(0, (share - 0.12) / 0.83))) % 360;
  return `hsl(${hue} 78% 48% / ${alpha})`;
}

function openAnchorLeg(leg) {
  state.anchorOpen = `${leg.team}:${leg.id}:${leg.code}`;
  state.mapCode = leg.code;
  state.mapOpen[leg.game] = true;
  foldedSet().delete(leg.game);
  paintBoard();
  requestAnimationFrame(() => {
    const node = document.querySelector(`[data-research="${leg.game}"], [data-map="${leg.game}"]`);
    if (node) node.scrollIntoView({ block: "center", behavior: "smooth" });
  });
}

function setFolds(root, open) {
  const shell = root.closest("details.hero-shell") || root;
  shell.open = open;
  state.heroOpen = open;
  shell.querySelectorAll("details").forEach((node) => {
    node.open = open;
    if (node.dataset.fold) state.heroFolds[node.dataset.fold] = open;
  });
}

function wireKindClass(kind) {
  if (kind === "return") return "return";
  if (kind === "trade") return "trade";
  if (kind === "injury") return "injury";
  return "news";
}

function wireFeed(day) {
  const payload = day && day.wire;
  const items = (payload && payload.items) || [];
  if (!items.length) return null;
  const counts = payload.counts || {};
  const fold = el("details", "hero-fold wire-fold");
  fold.dataset.fold = "wire";
  fold.open = foldDefault("wire", true);
  const bits = [];
  if (counts.return) bits.push(`${counts.return} back`);
  if (counts.trade) bits.push(`${counts.trade} trade`);
  if (counts.talk) bits.push(`${counts.talk} talk`);
  if (counts.injury) bits.push(`${counts.injury} out`);
  if (counts.news) bits.push(`${counts.news} news`);
  fold.append(el("summary", "", `Wire${bits.length ? ` · ${bits.join(" · ")}` : ` · ${items.length}`}`));
  const head = el("div", "wire-head");
  head.append(el("p", "eyebrow", "Tonight’s changes"));
  head.append(el("p", "hero-sub", "Returns, trades, debuts, trade talks, big outs, and ESPN headlines that can move volume before tip. Scan this before the card."));
  fold.append(head);
  const marquee = el("div", "wire-marquee");
  const track = el("div", "wire-track");
  const paintChip = (item) => {
    const chip = item.url ? el("a", `wire-chip ${wireKindClass(item.kind)}`) : el("div", `wire-chip ${wireKindClass(item.kind)}`);
    if (item.url) {
      chip.href = item.url;
      chip.target = "_blank";
      chip.rel = "noopener noreferrer";
    }
    chip.append(el("span", "wire-tag", item.tag || item.kind || "Note"));
    chip.append(el("b", "", item.title || ""));
    if (item.matchup) chip.append(el("i", "", item.matchup));
    if (item.note) tipOn(chip, item.note);
    return chip;
  };
  // Duplicate the strip so the marquee loop has no gap.
  items.concat(items).forEach((item) => track.append(paintChip(item)));
  marquee.append(track);
  fold.append(marquee);
  const list = el("div", "wire-list");
  items.forEach((item) => {
    const row = el("article", `wire-row ${wireKindClass(item.kind)}`);
    const title = el("div", "wire-title");
    title.append(el("span", "wire-tag", item.tag || item.kind || "Note"));
    if (item.url) {
      const link = el("a", "", item.title || "");
      link.href = item.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      title.append(link);
    } else {
      title.append(el("b", "", item.title || ""));
    }
    row.append(title);
    if (item.note) row.append(el("p", "", item.note));
    if (item.matchup) row.append(el("small", "", item.matchup));
    list.append(row);
  });
  fold.append(list);
  return fold;
}

function anchorHero(day, record) {
  const section = el("section", "hero");
  const tools = el("div", "hero-tools");
  const expand = el("button", "", "Expand all");
  expand.type = "button";
  expand.addEventListener("click", () => setFolds(section, true));
  const collapse = el("button", "", "Collapse all");
  collapse.type = "button";
  collapse.addEventListener("click", () => setFolds(section, false));
  tools.append(expand, collapse);
  section.append(tools);

  const wire = wireFeed(day);
  if (wire) section.append(wire);

  const picks = anchorPicks(day);
  const games = day.games || [];
  const open = games.some((game) => game.status !== "final");
  const today = state.manifest && state.manifest.today === day.date;
  const board = el("details", "hero-fold");
  board.dataset.fold = "best";
  board.open = foldDefault("best", true);
  board.append(el("summary", "", picks.length ? `Best ${picks.length}` : "Best chances"));
  const titles = el("div", "hero-head");
  const block = el("div");
  block.append(el("p", "eyebrow", "Shine and safe"));
  block.append(el("h2", "", !open ? "How the picks did" : today ? "Best chances tonight" : `Best chances, ${shortDate(day.date)}`));
  const sub = el("p", "hero-sub");
  if (picks.length && !open) {
    sub.textContent = "One market per player: the mix of points, rebounds, and assists that actually holds. Shine is the number. Safe is a lower rung of that same market.";
  } else if (picks.length) {
    sub.textContent = "Five legs. The market is the one his stat mix supports — when one category goes quiet, the line still includes whatever covers it. Safe is not a different stat. It is the same ladder, one rung down.";
  } else if (open) {
    sub.textContent = "Nobody on a favored lead or support role has a strong enough mix yet. Availability and matchup context fill in through the day.";
  } else {
    sub.textContent = "No favored lead or support scorer cleared the bar on this slate. Passing is part of the system.";
  }
  block.append(sub);
  titles.append(block);
  board.append(titles);
  if (picks.length) {
    const grid = el("div", "picks");
    picks.forEach((leg) => grid.append(anchorPickCard(leg)));
    board.append(grid);
  }
  section.append(board);

  const lockedBlock = lockedSafe(day);
  if (lockedBlock) section.append(lockedBlock);

  const challengeBlock = challengeHero(day);
  if (challengeBlock) {
    const safe = el("details", "hero-fold");
    safe.dataset.fold = "safe";
    safe.open = foldDefault("safe", true);
    const ticket = day && day.challenge && day.challenge.ticket;
    const isKalshi = day && day.challenge && day.challenge.venue === "kalshi";
    let label = isKalshi ? "Safe parlay · Kalshi" : "Safe parlay";
    if (ticket && ticket.graded) {
      label += ` · ${ticket.hits}/${ticket.legs.length}`;
    }
    safe.append(el("summary", "", label));
    safe.append(challengeBlock);
    section.append(safe);
  }
  const watch = anchorWatch(day);
  if (watch) {
    const watchFold = el("details", "hero-fold");
    watchFold.dataset.fold = "watch";
    watchFold.open = foldDefault("watch", true);
    watchFold.append(el("summary", "", "Takeover watch"));
    watchFold.append(watch);
    section.append(watchFold);
  }
  if (record) {
    const recordFold = el("details", "hero-fold");
    recordFold.dataset.fold = "record";
    recordFold.open = foldDefault("record", false);
    recordFold.append(el("summary", "", "Record and method"));
    recordFold.append(anchorTiles(record));
    recordFold.append(anchorMethod(record));
    section.append(recordFold);
  }
  return section;
}

function lockedSafe(day) {
  const refs = (day && day.anchor && day.anchor.locked) || [];
  if (!refs.length) return null;
  const legs = anchorLegs(day);
  const items = refs
    .map((ref) => legs.find((leg) => leg.game === ref.game && leg.id === ref.id && leg.code === ref.code))
    .filter((leg) => leg && leg.safe);
  if (!items.length) return null;
  const graded = items.filter((leg) => leg.safe.hit != null);
  const hits = graded.filter((leg) => leg.safe.hit).length;
  const fold = el("details", "hero-fold");
  fold.dataset.fold = "locked";
  fold.open = foldDefault("locked", true);
  fold.append(el("summary", "", `Locked safe${graded.length ? ` · ${hits}/${graded.length}` : ` · ${items.length}`}`));
  const head = el("div", "wire-head");
  head.append(el("p", "eyebrow", "Highest-accuracy rungs"));
  head.append(el("p", "hero-sub", "The safer rung only when there is real room under the line: it cleared 90%+ of his season, all of his last ten, and sits at least 1.1 SD below the posted number. Backtest hit rate about 93%. Priced short, so it is accuracy, not edge. See the Report tab."));
  fold.append(head);
  const list = el("div", "locked-list");
  items.forEach((leg) => {
    const row = el("div", `locked-row${leg.safe.hit == null ? "" : leg.safe.hit ? " hit" : " miss"}`);
    row.append(el("b", "", leg.name));
    row.append(el("span", "", `${leg.team} vs ${leg.opp}`));
    row.append(el("span", "", `${leg.short} ${formatNumber(leg.safe.line)}+`));
    row.append(el("span", "", `line ${formatNumber(leg.line)} · room ${leg.safe.room} SD`));
    if (leg.safe.hit != null) {
      row.append(el("span", `verdict ${leg.safe.hit ? "hit" : "miss"}`, `${leg.safe.hit ? "HIT" : "MISS"} · ${formatNumber(leg.act)}`));
    } else if (leg.act != null) {
      row.append(el("span", "", `final ${formatNumber(leg.act)}`));
    }
    list.append(row);
  });
  fold.append(list);
  return fold;
}

function challengeHero(day) {
  const payload = day && day.challenge;
  if (!payload) return null;
  const games = payload.games || [];
  const hasTop = games.some((game) => (game.top || []).length);
  const ticket = payload.ticket;
  if (!hasTop && !ticket) return null;

  const wrap = el("div", "challenge");
  const head = el("div", "hero-head");
  const block = el("div");
  const isKalshi = payload.venue === "kalshi";
  block.append(el("p", "eyebrow", isKalshi ? "Challenge Double · Kalshi" : "Challenge Double"));
  block.append(el("h2", "", "Safe 2–3× climb ticket"));
  const sub = el("p", "hero-sub");
  sub.textContent = isKalshi
    ? "Filtered to open Kalshi NBA player props (PTS, REB, AST, PRA) using Kalshi YES ask pricing. Season-first floors, heavy dogs out, opponent allowance, pace, streaks, road splits, and H2H feed the 2.0×–3.0× ticket."
    : "Season-first floors. Heavy dogs (≤ −7) out. Opp allowance ranks by position, pace, locked-minute streaks, road splits, teammate synergy/vacancy, H2H, and Shine safer rungs feed the 2.0×–3.0× ticket.";
  block.append(sub);
  head.append(block);
  if (ticket) {
    const badgeTone = ticket.hit == null ? "" : ticket.hit ? " hit" : " miss";
    const badge = el("div", `challenge-payout${badgeTone}`);
    const statusText = ticket.graded
      ? `${ticket.hit ? "HIT" : "MISS"} · ${ticket.hits}/${ticket.legs.length} legs`
      : `${ticket.n} legs · ~${pct(ticket.gclear)} joint clear`;
    badge.append(el("small", "", ticket.graded ? "Ticket result" : "Tonight’s ticket"), el("b", "", `${ticket.payout.toFixed(2)}×`), el("span", "", statusText));
    head.append(badge);
  }
  wrap.append(head);

  if (ticket && ticket.legs && ticket.legs.length) {
    const strip = el("div", "challenge-ticket");
    ticket.legs.forEach((leg, index) => {
      if (index) strip.append(el("span", "challenge-x", "×"));
      strip.append(challengeLegCard(leg, true));
    });
    wrap.append(strip);
  }
  const shineLegs = payload.shine || [];
  if (shineLegs.length) {
    const row = el("div", "challenge-shine-pool");
    row.append(el("span", "challenge-note", "Shine safer in pool:"));
    shineLegs.forEach((leg) => {
      const cls = `challenge-shine-chip${leg.hit == null ? "" : leg.hit ? " hit" : " miss"}`;
      const txt = `${leg.name} ${leg.mark} ${leg.short}${leg.act != null ? ` (${leg.act})` : ""}`;
      row.append(el("span", cls, txt));
    });
    wrap.append(row);
  }

  games.forEach((game) => {
    if (!(game.top || []).length) return;
    const blockGame = el("div", "challenge-game");
    const title = el("div", "challenge-game-head");
    title.append(el("b", "", `${game.away} @ ${game.home}`));
    const meta = [];
    if (game.spread) meta.push(game.spread);
    if (game.total) meta.push(`total ${game.total}`);
    if (meta.length) title.append(el("span", "", meta.join(" · ")));
    blockGame.append(title);
    (game.notes || []).forEach((note) => blockGame.append(el("p", "challenge-note", note)));
    const grid = el("div", "picks challenge-picks");
    game.top.forEach((leg) => grid.append(challengeLegCard(leg, false)));
    blockGame.append(grid);
    wrap.append(blockGame);
  });

  const algo = payload.algo;
  if (algo && algo.gates) {
    const box = el("details", "method challenge-algo");
    box.append(el("summary", "", "Challenge Double algo — approve, revise, or suggest"));
    const list = el("ul");
    (algo.gates || []).forEach((gate) => {
      const li = el("li");
      li.append(el("b", "", `${gate.title}. `), document.createTextNode(gate.rule));
      list.append(li);
    });
    box.append(list);
    box.append(el("p", "", `${algo.goal}. Markets: ${(algo.markets || []).join(", ")}. Source: ${algo.source}.`));
    wrap.append(box);
  }
  return wrap;
}

function challengeLegCard(leg, compact) {
  const card = el(compact ? "div" : "button", compact ? "challenge-leg" : "pick challenge-leg-card");
  if (!compact) card.type = "button";
  if (leg.hit != null) card.classList.add(leg.hit ? "hit" : "miss");
  const top = el("div", "pick-top");
  if (leg.rank != null) top.append(el("span", "pick-rank", String(leg.rank)));
  if (leg.hit != null) {
    top.append(el("span", `verdict ${leg.hit ? "hit" : "miss"}`, `${leg.hit ? "HIT" : "MISS"} · ${leg.act}`));
  } else {
    top.append(tipOn(el("span", "pill solid good", pct(leg.clear)), `Season clear of ${leg.mark}. L5 ${pct(leg.clear5)}.`));
  }
  if (leg.venue === "kalshi") {
    top.append(el("span", "pill info kalshi-pill", "Kalshi"));
  }
  const who = el("div");
  who.append(el("div", "pick-who", leg.name));
  who.append(el("div", "pick-where", `${leg.team} vs ${leg.opp}`));
  const line = el("div", "pick-leg");
  line.append(el("b", "", leg.mark || `${leg.line}+`), el("span", "", leg.short || ""));
  if (leg.price) line.append(el("span", "price", String(leg.price)));
  if (leg.dec) line.append(el("span", "chance", `${Number(leg.dec).toFixed(2)}×`));
  const facts = el("div", "pick-facts");
  facts.append(
    document.createTextNode("Season "),
    el("b", "", pct(leg.clear)),
  );
  if (leg.robust_clear != null) {
    facts.append(document.createTextNode(" · robust "), el("b", "", pct(leg.robust_clear)));
  }
  facts.append(
    document.createTextNode(" · L5 "),
    el("b", "", pct(leg.clear5)),
    document.createTextNode(" (soft) · cushion "),
    el("b", "", String(leg.cushion)),
    document.createTextNode(" · f80 "),
    el("b", "", String(leg.f80)),
  );
  if (leg.role != null) {
    facts.append(document.createTextNode(" · role #"), el("b", "", String(leg.role)));
  }
  if (leg.early != null) {
    facts.append(document.createTextNode(" · early "), el("b", "", `${leg.early >= 0 ? "+" : ""}${leg.early}`));
  }
  card.append(top, who, line);
  if (leg.l5 && leg.l5.length) card.append(anchorSpark(leg.l5, leg.line - 0.5));
  card.append(facts);
  if (leg.why_safe) {
    const why = el("p", "why-safe", compact ? `Why safe: ${leg.why_safe}` : leg.why_safe);
    card.append(why);
  }
  if (!compact && leg.bits && leg.bits.length) {
    const pills = el("div", "pills");
    leg.bits.slice(0, 4).forEach((bit) => pills.append(el("span", "pill info", bit)));
    card.append(pills);
  }
  if (!compact) {
    card.addEventListener("click", () => {
      foldedSet().delete(leg.game);
      paintBoard();
      requestAnimationFrame(() => {
        const node = document.querySelector(`[data-game="${leg.game}"]`);
        if (node) node.scrollIntoView({ block: "start", behavior: "smooth" });
      });
    });
  }
  return card;
}

function tierCell(leg, label, peg, strong) {
  const cell = el("div", `tier${strong ? " main" : ""}`);
  if (!peg) {
    cell.classList.add("none");
    cell.append(el("small", "", label), el("b", "", "–"), el("span", "", "no rung"));
    return cell;
  }
  if (peg.hit != null) cell.classList.add(peg.hit ? "hit" : "miss");
  cell.append(el("small", "", label));
  cell.append(el("b", "", pegLabel(leg, peg)));
  const line = el("span");
  line.append(el("i", "", peg.est == null ? "–" : pct(peg.est)), document.createTextNode(peg.price ? ` · ${peg.price}` : ""));
  cell.append(line);
  const ten = Math.min(10, (leg.vals || []).length);
  tipOn(cell, `${pegLabel(leg, peg)}: cleared in ${peg.k} of ${leg.n} games this season, ${peg.k10} of the last ${ten}.${peg.price ? ` Price ${peg.price} implies ${pct(1 / peg.dec)}.` : " No price posted yet."}${peg.est == null ? "" : ` Estimated chance ${pct(peg.est)}.`}`);
  return cell;
}

function anchorTiers(leg) {
  const row = el("div", "tiers");
  const safer = legPeg(leg, "safer");
  const down = legPeg(leg, "down");
  row.append(tierCell(leg, safer ? "Safer" : "One down", safer || down, false));
  row.append(tierCell(leg, "The line", legPeg(leg, "main"), true));
  row.append(tierCell(leg, "Reach", legPeg(leg, "reach"), false));
  return row;
}

function coupleBand(leg) {
  const row = el("div", "couple");
  const shine = el("div", "tier main");
  const safe = el("div", "tier");
  const main = legPeg(leg, "main");
  const safer = legPeg(leg, "safer");
  shine.append(el("small", "", "Shine"));
  shine.append(el("b", "", main ? pegLabel(leg, main) : (leg.line != null ? `o${formatNumber(leg.line)}` : "—")));
  shine.append(el("span", "", leg.short));
  safe.append(el("small", "", "Safe"));
  safe.append(el("b", "", safer ? pegLabel(leg, safer) : "—"));
  safe.append(el("span", "", safer ? leg.short : "same market"));
  if (main && main.hit != null) shine.classList.add(main.hit ? "hit" : "miss");
  if (safer && safer.hit != null) safe.classList.add(safer.hit ? "hit" : "miss");
  row.append(shine, safe);
  return row;
}

function anchorPickCard(leg) {
  const card = el("div", "pick");
  if (leg.hit != null) card.classList.add(leg.hit ? "hit" : "miss");
  const top = el("div", "pick-top");
  top.append(el("span", "pick-rank", String(leg.pick)));
  if (leg.hit != null) {
    top.append(el("span", `verdict ${leg.hit ? "hit" : "miss"}`, `${leg.hit ? "OVER" : "UNDER"} · ${leg.act}`));
  } else if (leg.headline) {
    top.append(el("span", "pill solid good", leg.blend && leg.blend.kind === "compensates" ? "Compensates" : leg.blend && leg.blend.kind === "assists_dip" ? "Assists dip" : leg.blend && leg.blend.kind === "rebounds_dip" ? "Boards dip" : leg.blend && leg.blend.kind === "stacks" ? "Stacks" : "Balanced"));
  } else if (leg.setup) {
    const tone = setupTone(leg.setup.score);
    top.append(tipOn(el("span", `pill solid setup-pill ${tone}`, setupText(leg.setup.score)), setupTip(leg)));
  }
  const who = el("div");
  who.append(el("div", "pick-who", leg.name));
  who.append(el("div", "pick-where", `${leg.team} ${leg.fav_by == null ? "vs" : leg.fav_by > 0 ? `-${formatNumber(leg.fav_by)} vs` : leg.fav_by < 0 ? `+${formatNumber(-leg.fav_by)} vs` : "vs"} ${leg.opp} · ${leg.grade}`));
  const facts = el("div", "pick-facts");
  const over = legPeg(leg, "main");
  const ten = Math.min(10, (leg.vals || []).length);
  if (over) {
    facts.append(
      document.createTextNode(leg.line != null ? "Over in " : "Clears mark in "),
      el("b", "", `${over.k}/${leg.n}`), document.createTextNode(" this season · "),
      el("b", "", `${over.k10}/${ten}`), document.createTextNode(" last ten · averages "),
      el("b", "", formatNumber(leg.mean)),
    );
  } else {
    facts.append(document.createTextNode("Averages "), el("b", "", formatNumber(leg.mean)), document.createTextNode(` · median ${formatNumber(leg.median)}`));
  }
  if (leg.setup) {
    const tone = setupTone(leg.setup.score);
    facts.append(document.createTextNode(" · "), tipOn(el("b", "", setupText(leg.setup.score)), setupTip(leg)));
    facts.lastChild.classList.add(`setup-pill`, tone);
  }
  card.append(top, who, coupleBand(leg), anchorSpark(leg.vals || [], leg.line != null ? leg.line : leg.mark), facts, setupPills(leg, 4));
  if (leg.writeup && leg.writeup.length) {
    const box = el("details", "pick-write");
    box.append(el("summary", "", leg.headline || "Why this market"));
    leg.writeup.forEach((text) => box.append(el("p", "", text)));
    box.addEventListener("click", (event) => event.stopPropagation());
    card.append(box);
  }
  card.addEventListener("click", (event) => {
    if (event.target.closest("details, a, button")) return;
    openAnchorLeg(leg);
  });
  return card;
}

// Teams where the usual top scorer is less than even money to lead tonight.
function anchorWatch(day) {
  const games = (day.anchor && day.anchor.games) || {};
  const rows = [];
  (day.games || []).forEach((game) => {
    const view = games[game.id];
    if (!view) return;
    Object.entries(view.teams || {}).forEach(([team, info]) => {
      const carry = info.carry;
      if (carry && carry.watch && carry.field) rows.push({ team, game, field: carry.field });
    });
    ((view.research || {}).ramps || []).forEach((flag) => {
      rows.push({ ramp: flag, game, team: null });
    });
  });
  if (!rows.length) return null;
  const box = el("div", "watch");
  box.append(tipOn(el("b", "", "Takeover watch"), "Teams where the usual top scorer is under 50% to lead and a teammate is at 25% or better. Ramp chips flag a 1–3 game minutes and stat step-up while a teammate is out."));
  rows.forEach((row) => {
    const chip = el("button", "watch-chip");
    chip.type = "button";
    if (row.ramp) {
      chip.append(el("b", "", "Ramp"), document.createTextNode(` ${lastName(row.ramp.name)} ${row.ramp.n}g · ${lastName(row.ramp.out)} out`));
    } else {
      const [first, second] = row.field;
      if (first.led != null) chip.classList.add(first.led ? "hit" : "miss");
      chip.append(el("b", "", row.team), document.createTextNode(` ${lastName(first.name)} ${pct(first.p)} · ${lastName(second.name)} ${pct(second.p)}`));
      if (first.led != null) chip.append(el("i", first.led ? "right" : "wrong", first.led ? " held" : second.led ? " flipped" : " neither"));
    }
    chip.addEventListener("click", () => {
      foldedSet().delete(row.game.id);
      state.researchOpen[row.game.id] = true;
      paintBoard();
      requestAnimationFrame(() => {
        const node = document.querySelector(`[data-game="${row.game.id}"]`);
        if (node) node.scrollIntoView({ block: "start", behavior: "smooth" });
      });
    });
    box.append(chip);
  });
  return box;
}

function anchorTile(label, big, small, tone) {
  const tile = el("div", `tile ${tone || ""}`.trim());
  tile.append(el("small", "", label), el("b", "", big), el("span", "", small));
  return tile;
}

function anchorTiles(record) {
  const grid = el("div", "tiles");
  const picks = record.picks || {};
  const add = (label, part, note) => {
    if (!part || !part.n) return;
    grid.append(anchorTile(label, `${part.hit}/${part.n}`, `${pct(part.rate)} landed · ${signedRate(part.roi)} a leg${note || ""}`, part.roi >= 0 ? "up" : "down"));
  };
  add("Picks at the line", picks.main);
  add("One rung down", picks.down);
  add("Safer rung", picks.safer);
  add("Reach rung", picks.reach);
  if (record.lead && record.lead.n) {
    grid.append(anchorTile("Top scorer named", `${record.lead.right}/${record.lead.n}`, `${pct(record.lead.right / record.lead.n)} of team games`));
  }
  return grid;
}

function anchorSetupChart(record) {
  const rows = record.setup || [];
  if (!rows.length) return null;
  const chart = el("div", "setup-chart");
  rows.forEach((row) => {
    const col = el("div", "setup-col");
    const bar = el("i", row.score >= 3 ? "good" : row.score <= -1 ? "bad" : "");
    bar.style.height = `${Math.round(Math.max(0, row.rate - 0.3) / 0.35 * 100)}%`;
    const well = el("div", "setup-well");
    well.append(bar);
    col.append(el("b", "", pct(row.rate)), well, el("small", "", row.score === -2 ? "-2 or less" : `${row.score > 0 ? "+" : ""}${row.score}`));
    col.title = `${row.hit} of ${row.n} overs at setup ${row.score}. Return ${signedRate(row.roi)} a leg.`;
    chart.append(col);
  });
  return chart;
}

function anchorMethod(record) {
  const rules = record.rules || {};
  const box = el("details", "method");
  box.append(el("summary", "", "How a pick is made, and what the record does and does not show"));
  const list = el("ul");
  const item = (strong, rest) => {
    const li = el("li");
    li.append(el("b", "", strong), document.createTextNode(rest));
    list.append(li);
  };
  item("One market, two rungs. ", "Points, rebounds, and assists are scored together. If a quiet night in one stat is covered by another, the pick is the combo that includes the cover (usually PRA). If assists or boards fall through the floor and do not rescue the other stats, that piece stays off the ticket. Shine is the number. Safe is a lower rung of that same market.");
  item("A real role. ", `Top ${rules.role_rank} on his team in the chosen stat among players active tonight, ${rules.role_minutes}+ minutes, ${rules.min_games}+ games, and top three in at least half of them.`);
  item("On the side expected to win. ", `Picks stay on the favorite when the spread is 3 or more, on a player with at least ${pct(rules.equity_fav ?? 0.22)} chance to lead that team in scoring (the lead or the support). On a coin flip either side needs ${pct(rules.equity_toss ?? 0.30)}. Underdogs are skipped. A clear favorite lead (${pct(rules.equity_clear ?? 0.5)}+) can clear at edge +${rules.setup_clear_lead ?? 3}.`);
  item("Predictive edge, not the posted line. ", `Setup is a weighted edge score from teammate vacancy, opponent allowance by position, pace, locked minutes, usage, opponent absences, and H2H — never from whether the book number looks soft. A pick needs +${rules.setup_min}, or +${rules.setup_clear_lead ?? 3} for a clear favorite lead. +${rules.setup_hot ?? 5} and up is rare and highlighted hard.`);
  item("Lines are juice only. ", "Posted numbers, opens, and moves become cushion badges and safer/reach rungs after the pick is made. Shine does not wait on lines and does not rank by book price.");
  item("Ranked by season clear and ball equity. ", "Season clear rate at the mark (posted line or median-based mark), plus edge and lead share on the favorite. One leg a player, three a game, five a night.");
  item("Three ways to play it. ", `The line itself when posted, a safer rung he has cleared in ${pct(rules.safer_clear)} of his games, and a reach rung one step up.`);
  box.append(list);
  const chart = anchorSetupChart(record);
  if (chart) {
    box.append(el("h5", "", "How often the over hit, by edge score"));
    box.append(chart);
  }
  const lead = record.lead;
  if (lead && lead.buckets && lead.buckets.length) {
    const top = lead.buckets[lead.buckets.length - 1];
    box.append(el("p", "", `Who leads: each scorer's line and game-to-game spread give him a chance to finish with the team high. Players given ${pct(top.low)} or more led ${pct(top.led)} of the time; the most likely scorer led ${lead.right} of ${lead.n} team games. Most teams do not have a lead that certain on a given night.`));
  }
  const nights = record.nights || {};
  const span = nights.first ? `${shortDate(nights.first)} to ${shortDate(nights.last)}` : "this season";
  const blind = record.blind && record.blind.roi != null ? signedRate(record.blind.roi).replace("-", "") : "about 5%";
  box.append(el("p", "", `The record covers ${nights.n || 0} graded nights, ${span}. Each night uses only games played before it, but the checks and the blend were chosen on this same season, so expect less going forward. Every qualifying leg, not just the nightly five, went over ${record.shine && record.shine.main && record.shine.main.n ? pct(record.shine.main.rate) : "about 54%"} of the time, which is close to break-even. A blind alternate rung loses ${blind} a leg. Size bets as if the edge could be zero.`));
  return box;
}

function anchorScript(game, view) {
  const script = view.script || {};
  const box = el("div", "script");
  box.append(el("h4", "", "Game script"));
  if (script.spread == null) {
    box.append(el("p", "", "No spread posted yet."));
    return box;
  }
  const head = el("p");
  head.append(el("b", "", script.fav ? `${script.fav} -${formatNumber(script.spread)}` : "Pick'em"), document.createTextNode(` · ${script.label}`));
  if (script.total) head.append(document.createTextNode(` · total ${formatNumber(script.total)}`));
  box.append(head);
  const meter = el("div", "meter");
  const close = script.p_close || 0;
  const blow = script.p_blow || 0;
  const mid = Math.max(0, 1 - close - blow);
  [["close", close], ["mid", mid], ["blow", blow]].forEach(([name, share]) => {
    const part = document.createElement("i");
    part.className = name;
    part.style.width = `${share * 100}%`;
    meter.append(part);
  });
  meter.title = "Green: decided by single digits. Amber: 10 to 17. Red: 18 or more, where starters sit.";
  box.append(meter);
  const odds = el("p");
  odds.append(
    document.createTextNode(script.fav ? "Favorite wins " : "Either side wins "),
    el("b", "", pct(script.p_fav)),
    document.createTextNode(" · single digits "),
    el("b", "", pct(close)),
    document.createTextNode(" · 18 or more "),
    el("b", "", pct(blow)),
  );
  box.append(odds);
  if (script.like) {
    box.append(el("p", "", `Games lined like this: favorite won ${script.like.won} of ${script.like.n}, and ${script.like.blow} reached 18 or more.`));
  }
  const bits = (script.h2h || []).slice(-2).map((meeting) => `${shortDate(meeting.date)}: ${meeting.away} ${meeting.away_score}, ${meeting.home} ${meeting.home_score}`);
  if (bits.length) box.append(el("p", "", `This season: ${bits.join(" · ")}.`));
  return box;
}

function anchorLead(team, info, final) {
  const box = el("div", "carry");
  box.append(el("h4", "", `Who leads ${team} in scoring`));
  const carry = info.carry;
  const field = carry && carry.field;
  if (!field) {
    box.append(el("p", "", "Not enough games yet to call it."));
  } else {
    const list = el("div", "lead-rows");
    field.slice(0, 4).forEach((row, index) => {
      const line = el("div", `lead-row${index === 0 ? " top" : ""}`);
      const name = el("span", "lead-name", lastName(row.name));
      if (row.led) name.append(el("i", "right", ` led, ${row.pts}`));
      const track = el("span", "lead-track");
      const fill = document.createElement("i");
      fill.style.width = `${Math.round(row.p * 100)}%`;
      track.append(fill);
      line.append(name, track, el("b", "", pct(row.p)));
      const share = row.share == null ? "" : ` He uses ${pct(row.share)} of ${team}'s shots and turnovers${row.share5 == null ? "" : `, ${pct(row.share5)} over the last five`}.`;
      tipOn(line, `${row.name}: ${row.posted ? `points line ${formatNumber(row.proj)}` : `no line yet, averages ${formatNumber(row.proj)}`}.${share}`);
      list.append(line);
    });
    box.append(list);
    const [first, second] = field;
    const note = el("p");
    if (carry.watch) {
      note.append(el("span", "pill warn", "Takeover watch"), document.createTextNode(` ${lastName(second.name)} is live to outscore ${lastName(first.name)}.`));
    } else if (first.p >= 0.6) {
      note.textContent = `${lastName(first.name)} is the clear lead.`;
    } else {
      note.textContent = `${lastName(first.name)} leads, without much room.`;
    }
    box.append(note);
    const trend = field.slice(0, 3).filter((row) => row.share != null && row.share5 != null && Math.abs(row.share5 - row.share) >= 0.025);
    if (trend.length) {
      box.append(el("p", "", `Shot share, last five against the season: ${trend.map((row) => `${lastName(row.name)} ${pct(row.share5)} from ${pct(row.share)}`).join(", ")}.`));
    }
    if (carry.outscored) {
      const out = carry.outscored;
      const better = out.pra > out.pts ? " PRA is the safer line for him." : "";
      box.append(el("p", "", `When a teammate outscored ${lastName(carry.lead)} (${out.n} games), his PRA stayed within 20% of its line ${out.pra} times and his points ${out.pts}.${better}`));
    }
  }
  if ((info.out || []).length) {
    const names = info.out.map((item) => `${item.name} (${formatNumber(item.pts)})`).join(", ");
    box.append(el("p", "", `Out: ${names}. About ${formatNumber(info.miss_pts)} points a game to replace.`));
  }
  return box;
}

function mapCell(leg, peg) {
  const share = peg.k / leg.n;
  const cell = el("div", `cell-peg${peg.main ? " main" : ""}`);
  cell.style.background = heatColor(share, peg.main ? 0.5 : 0.36);
  if (peg.hit != null) cell.classList.add(peg.hit ? "hit" : "miss");
  const picked = leg.status === "pick" && ["safer", "reach"].some((tier) => legPeg(leg, tier) === peg);
  if (picked) cell.classList.add("tiered");
  cell.append(el("small", "", pegLabel(leg, peg)));
  cell.append(el("b", "", pct(share)));
  cell.append(el("span", "", peg.price || "–"));
  const ten = Math.min(10, (leg.vals || []).length);
  const bar = el("i", "l10");
  bar.style.width = `${Math.round((peg.k10 / ten) * 100)}%`;
  cell.append(bar);
  tipOn(cell, `${pegLabel(leg, peg)} ${leg.short}: cleared in ${peg.k} of ${leg.n} games (${pct(share)}), ${peg.k10} of the last ${ten}.${peg.price ? ` Price ${peg.price} implies ${pct(1 / peg.dec)}.` : " No price posted."}${peg.est == null ? "" : ` Estimated chance ${pct(peg.est)}.`}${peg.hit == null ? "" : peg.hit ? ` Landed: he had ${leg.act}.` : ` Missed: he had ${leg.act}.`}`);
  return cell;
}

// Four rungs under the line, the line, and three over it, so the line sits in the same column on every row.
function mapWindow(leg) {
  const at = leg.play ? leg.play.main : null;
  if (at == null) return leg.pegs.slice(0, 8);
  const out = [];
  for (let index = at - 4; index < at + 4; index += 1) out.push(leg.pegs[index] || null);
  return out;
}

function mapRow(leg) {
  const key = anchorKey(leg);
  const open = state.anchorOpen === key;
  const row = el("div", `map-row ${leg.status}${open ? " open" : ""}`);
  row.dataset.leg = key;
  const head = el("button", "map-who");
  head.type = "button";
  const name = el("span", "map-name", leg.name);
  if (leg.status === "pick") name.append(el("i", "pick-dot", String(leg.pick)));
  head.append(name);
  const meta = el("span", "map-meta");
  if (leg.setup && leg.setup.score >= 4) {
    meta.append(tipOn(el("i", `setup ${setupTone(leg.setup.score)}`, setupText(leg.setup.score)), setupTip(leg)));
  }
  if (leg.hit != null) {
    meta.append(el("i", leg.hit ? "right" : "wrong", `${leg.hit ? "over" : "under"}, ${leg.act}`));
  } else if (leg.p_pred != null) {
    meta.append(document.createTextNode(`${pct(leg.p_pred)} clear`));
  } else if (leg.p_over != null) {
    meta.append(document.createTextNode(`${pct(leg.p_over)} over`));
  }
  if (leg.line == null) meta.append(document.createTextNode("no line yet"));
  else if (leg.juice && leg.juice.cushion != null && leg.juice.cushion >= 2.5) {
    meta.append(el("i", "setup good", `cushion +${formatNumber(leg.juice.cushion)}`));
  }
  if (leg.code === "pts" && leg.lead_p != null && leg.lead_p >= 0.25) meta.append(el("i", "lead", `${pct(leg.lead_p)} to lead`));
  head.append(meta);
  head.addEventListener("click", () => {
    state.anchorOpen = open ? "" : key;
    paintBoard();
  });
  const cells = el("div", "map-cells");
  mapWindow(leg).forEach((peg) => cells.append(peg ? mapCell(leg, peg) : el("div", "cell-peg blank")));
  if (!leg.pegs.length) cells.append(el("span", "map-none", `Season floors: 90% of games at ${leg.floors.f90}+, 70% at ${leg.floors.f70}+.`));
  row.append(head, cells);
  return row;
}

function mapStatCell(row, code) {
  const cellData = (row.stats || {})[code] || {};
  const cell = el("button", "cov-stat");
  cell.type = "button";
  const share = cellData.clear;
  if (share != null) cell.style.background = heatColor(share, 0.28);
  const top = el("b", "", cellData.season == null ? "–" : formatNumber(cellData.season));
  const sub = el("small", "", `L5 ${cellData.l5 == null ? "–" : formatNumber(cellData.l5)}`);
  cell.append(top, sub);
  if (cellData.line != null) cell.append(el("i", "", `o${formatNumber(cellData.line)}`));
  else if (code === "fg3a") cell.append(el("i", "", "att"));
  const bits = [`${row.name} ${code.toUpperCase()} season ${cellData.season}, last five ${cellData.l5}`];
  if (cellData.line != null) bits.push(`posted ${cellData.line}`);
  if (share != null) bits.push(`${pct(share)} clear`);
  tipOn(cell, bits.join(" · "));
  cell.addEventListener("click", (event) => {
    event.stopPropagation();
    const key = `${row.team}:${row.id}:${code}`;
    state.anchorOpen = state.anchorOpen === key ? "" : key;
    state.mapOpen[row.game || ""] = true;
    paintBoard();
  });
  return cell;
}

function coverageGrid(game, view) {
  const rows = ((view.research || {}).coverage) || [];
  const wrap = el("div", "cov-grid");
  if (!rows.length) {
    wrap.append(el("p", "map-none", "Coverage fills in once rotation logs are in."));
    return wrap;
  }
  [game.away, game.home].forEach((team) => {
    const mine = rows.filter((row) => row.team === team);
    if (!mine.length) return;
    wrap.append(el("h5", "covmap-team", team));
    const table = el("div", "cov-table");
    const head = el("div", "cov-head");
    head.append(el("span", "", "Player"));
    MAP_CODES.forEach(([, label]) => head.append(el("span", "", label)));
    table.append(head);
    mine.forEach((row) => {
      row.game = game.id;
      const line = el("div", "cov-row");
      const who = el("button", "cov-who");
      who.type = "button";
      who.append(el("b", "", row.name), el("small", "", `${formatNumber(row.min)} min`));
      who.addEventListener("click", () => openPlayer(row.id));
      line.append(who);
      MAP_CODES.forEach(([code]) => line.append(mapStatCell(row, code)));
      table.append(line);
      const openKey = state.anchorOpen;
      if (openKey && openKey.startsWith(`${team}:${row.id}:`)) {
        const code = openKey.split(":")[2];
        const detail = el("div", "cov-detail");
        const cell = (row.stats || {})[code] || {};
        detail.append(el("p", "", `${row.name} ${code.toUpperCase()} · season ${formatNumber(cell.season)} · L5 ${formatNumber(cell.l5)}${cell.line != null ? ` · line ${formatNumber(cell.line)}` : ""}`));
        if ((cell.vals || []).length) detail.append(anchorSpark(cell.vals, cell.line != null ? cell.line : cell.season));
        const match = (view.legs || []).find((leg) => leg.id === row.id && leg.code === code);
        if (match) detail.append(anchorDetail(match));
        table.append(detail);
      }
    });
    wrap.append(table);
  });
  const key = el("div", "rung-key");
  [[0.95, "almost always"], [0.75, "usually"], [0.5, "half the time"], [0.25, "rarely"]].forEach(([share, label]) => {
    const item = el("span");
    const swatch = document.createElement("i");
    swatch.style.background = heatColor(share, 0.75);
    item.append(swatch, document.createTextNode(label));
    key.append(item);
  });
  key.append(el("span", "", "Season average on top, last five underneath. Color is the clear rate of the posted line, or of a nearby integer floor when no line is up. 3PA is volume, not a priced ladder."));
  wrap.append(key);
  return wrap;
}

function anchorMap(game, view) {
  const wrap = el("details", "covmap");
  wrap.dataset.map = game.id;
  wrap.open = Boolean(state.mapOpen[game.id]);
  wrap.append(el("summary", "", "Coverage map · PTS / REB / AST / 3PM / 3PA"));
  const head = el("div", "covmap-head");
  const title = el("div");
  title.append(el("p", "", "All five markets stay on one grid so you can scan a player across points, boards, assists, and threes without tabbing."));
  head.append(title);
  wrap.append(head);
  wrap.append(coverageGrid(game, view));
  wrap.addEventListener("toggle", () => {
    state.mapOpen[game.id] = wrap.open;
  });
  return wrap;
}

function researchFold(game, view) {
  const research = view.research;
  if (!research) return null;
  const wrap = el("details", "research-fold");
  wrap.dataset.research = game.id;
  wrap.open = Boolean(state.researchOpen[game.id]);
  const ramps = research.ramps || [];
  wrap.append(el("summary", "", `Research card${ramps.length ? ` · ${ramps.length} ramp${ramps.length === 1 ? "" : "s"}` : ""}`));
  wrap.append(el("p", "hero-sub", "Same stack as the manual card: top producers, season vs last five, own outs, opponent outs, lineup-aware H2H, blowout / minutes, 65–80% floors, then opportunity checks — shot volume vs conversion, three-point frequencies, PRA offsets, workload sensitivity, concurrent-absence splits, veteran minutes with earlier fourth-quarter sits, trades or debuts, and usage displacement when a teammate spike has pulled a star floor down. Current season only."));
  if (ramps.length) {
    const box = el("div", "research-block");
    box.append(el("h5", "", "Early ramp watch"));
    ramps.forEach((flag) => {
      const stats = (flag.stats || []).map((stat) => `${stat.code} ${stat.season}→${stat.ramp}`).join(" · ");
      box.append(el("p", "", `${flag.name}: minutes ${(flag.minutes || {}).season}→${(flag.minutes || {}).ramp} over ${flag.n}g with ${flag.out} out (${flag.games_out}g / ${flag.days_out}d). ${stats}`));
    });
    wrap.append(box);
  }
  Object.entries(research.teams || {}).forEach(([team, info]) => {
    const block = el("div", "research-block");
    block.append(el("h5", "", `${team} vs ${info.opp}`));
    const producers = info.producers || {};
    ["pra", "pts", "fg3m", "reb"].forEach((code) => {
      const row = producers[code];
      if (!row || !(row.players || []).length) return;
      const line = row.players.map((player) => `${player.name} ${player.season} (L5 ${player.l5})`).join(" · ");
      block.append(el("p", "", `${row.label} producers: ${line}`));
    });
    (info.outs || []).forEach((item) => {
      block.append(el("p", "", `${item.name} out. Helps: ${(item.benefit || []).join("; ") || "minutes open"}. Watch: ${(item.harm || []).join("; ") || "role shuffle"}.`));
    });
    (info.opp_outs || []).forEach((item) => {
      block.append(el("p", "", `${info.opp} without ${item.name}. Up: ${(item.up || []).join("; ") || "possible softer looks"}. Down: ${(item.down || []).join("; ") || "confirm the remaining defense"}.`));
    });
    ((info.h2h || {}).notes || []).forEach((note) => block.append(el("p", "", note)));
    ((info.blowout || {}).notes || []).forEach((note) => block.append(el("p", "", note)));
    if ((info.floors || []).length) {
      const floors = info.floors.slice(0, 4).map((item) => `${item.name} ${item.floor}+ ${item.label} (${pct(item.clear)} season, L5 ${item.l5})`).join(" · ");
      block.append(el("p", "", `65–80% floors: ${floors}`));
    }
    const noteRows = [
      ["Opportunity", info.opportunity],
      ["Threes screen", info.threes],
      ["PRA compensation", info.pra_offset],
      ["Workload sensitivity", info.workload],
      ["Absence splits", info.absences],
      ["Veteran minutes", info.veterans],
      ["Trades and debuts", info.trades],
      ["Usage displacement", info.displacement],
    ];
    noteRows.forEach(([label, rows]) => {
      (rows || []).forEach((item) => {
        if (item && item.note) block.append(el("p", "", `${label}: ${item.note}`));
      });
    });
    wrap.append(block);
  });
  if ((research.edges || []).length) {
    const box = el("div", "research-block");
    box.append(el("h5", "", "Stacked edges"));
    research.edges.forEach((note) => box.append(el("p", "", note)));
    wrap.append(box);
  }
  wrap.addEventListener("toggle", () => {
    state.researchOpen[game.id] = wrap.open;
  });
  return wrap;
}

function anchorDetail(leg) {
  const box = el("div", "map");
  const ten = Math.min(10, (leg.vals || []).length);

  if (leg.setup) {
    box.append(el("h5", "", `${setupText(leg.setup.score)}: predictive edge tonight`));
    const list = el("ul", "checks");
    leg.setup.plus.forEach((item) => {
      const li = el("li", "plus");
      li.append(el("b", "", item.t), document.createTextNode(` ${item.tip}`));
      list.append(li);
    });
    leg.setup.minus.forEach((item) => {
      const li = el("li", "minus");
      li.append(el("b", "", item.t), document.createTextNode(` ${item.tip}`));
      list.append(li);
    });
    if (!leg.setup.plus.length && !leg.setup.minus.length) list.append(el("li", "", "Nothing stands out either way."));
    ((leg.juice && leg.juice.badges) || []).forEach((item) => {
      const li = el("li", item.k === "warn" ? "minus" : "plus");
      li.append(el("b", "", `Juice · ${item.t}`), document.createTextNode(` ${item.tip}`));
      list.append(li);
    });
    box.append(list);
    box.append(anchorTiers(leg));
  }
  if ((leg.why_not || []).length && leg.status === "watch") {
    box.append(el("p", "", `Not a pick: ${leg.why_not.join(". ")}.`));
  }

  box.append(el("h5", "", `${leg.label} by game, oldest to newest`));
  box.append(anchorSpark(leg.vals || [], leg.line, true));
  const lineBits = [];
  if (leg.line != null) lineBits.push(`Line ${formatNumber(leg.line)}`);
  if (leg.open != null && leg.open !== leg.line) lineBits.push(`opened ${formatNumber(leg.open)}`);
  if (leg.line_avg != null) lineBits.push(`his last five numbers averaged ${formatNumber(leg.line_avg)}`);
  lineBits.push(`season average ${formatNumber(leg.mean)}, median ${formatNumber(leg.median)}`);
  box.append(el("p", "", `${lineBits.join(" · ")}.`));

  if (leg.pegs.length) {
    box.append(el("h5", "", "Full ladder"));
    const cells = el("div", "map-cells wide");
    leg.pegs.forEach((peg) => cells.append(mapCell(leg, peg)));
    box.append(cells);
  }
  const floors = leg.floors || {};
  box.append(el("p", "", `Season floors: never below ${formatNumber(leg.low)} · 90% of games at ${floors.f90 == null ? "–" : floors.f90}+ · 80% at ${floors.f80 == null ? "–" : floors.f80}+ · 70% at ${floors.f70 == null ? "–" : floors.f70}+.`));

  box.append(el("h5", "", "Profile"));
  const facts = el("div", "facts");
  const fact = (label, text, tip) => {
    const item = el("div", "fact");
    item.append(el("small", "", label), el("b", "", text));
    if (tip) item.title = tip;
    facts.append(item);
  };
  fact("Swing", `±${formatNumber(leg.sd)}`, `Standard deviation. ${Math.round(leg.cv * 100)}% of his average; under 33% is tight.`);
  fact("Tail", leg.skew >= 0.3 ? "Upside" : leg.skew <= -0.3 ? "Downside" : "Even", `Skew ${leg.skew}. Upside means his misses are small and his big nights are big.`);
  fact("Last 5", formatNumber(leg.l5), "Shown for context. It does not move the pick.");
  fact("Minutes", `${formatNumber(leg.min)} ±${formatNumber(leg.min_sd)}`);
  if (leg.diag && leg.diag.fga != null) {
    fact("Shots", `${formatNumber(leg.diag.fga)} FGA · L5 ${formatNumber(leg.diag.fga5)}`, "Season vs last-five field-goal attempts. Opportunity is tracked separately from conversion.");
    fact("Season range", `${formatNumber(leg.diag.low)}–${formatNumber(leg.diag.high)}`, "Current-season low and high in this stat.");
  }
  fact("Team rank", `#${leg.rank}`, "Rank in this stat among teammates active tonight.");
  fact("Top three", leg.top3 == null ? "–" : pct(leg.top3), "Share of recent games he finished top three on his team in this stat.");
  fact("Role", leg.grade, "Star: top three in 70%+ of games with a tight spread. Core: top three in half or more. Swing: less.");
  if (leg.lead_p != null) fact("Leads team", pct(leg.lead_p), "Chance he finishes as his team's top scorer tonight.");
  box.append(facts);

  const context = [];
  (leg.splits || []).forEach((split) => {
    context.push(`Without ${split.name} (${split.n} games): ${formatNumber(split.without)}. With him: ${formatNumber(split.with)}.`);
  });
  if (leg.opp_ratio != null) context.push(`${leg.opp} allow ${Math.round(leg.opp_ratio * 100)}% of the league average in this stat.`);
  if (leg.star_ratio != null) context.push(`Lead scorers post ${Math.round(leg.star_ratio * 100)}% of their average against ${leg.opp}.`);
  if (context.length) {
    box.append(el("h5", "", "Tonight"));
    context.forEach((line) => box.append(el("p", "", line)));
  }
  if ((leg.tags || []).length) {
    const row = el("div", "pills");
    leg.tags.forEach((tag) => row.append(anchorPill(tag)));
    box.append(row);
  }
  const link = el("button", "leg-more", "Open his player page");
  link.type = "button";
  link.addEventListener("click", () => openPlayer(leg.id));
  box.append(link);
  return box;
}

function anchorGame(game, view) {
  const wrap = el("div", "anchor-game");
  wrap.dataset.game = game.id;
  const final = game.status === "final";
  const bar = el("div", "scriptbar");
  bar.append(anchorScript(game, view));
  [game.away, game.home].forEach((team) => {
    const info = (view.teams || {})[team];
    if (info) bar.append(anchorLead(team, info, final));
  });
  wrap.append(bar);
  const research = researchFold(game, view);
  if (research) wrap.append(research);
  if ((view.research && view.research.coverage && view.research.coverage.length) || (view.legs || []).length) {
    wrap.append(anchorMap(game, view));
  }
  return wrap;
}
