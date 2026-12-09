// Anchor: tonight's picks, the game script, the scoring lead, and the floor ladder for each leg.
// Data comes from day.anchor (propcomp/anchor.py) and data/anchor.json (the walk-forward record).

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

function rungText(leg) {
  return `${formatNumber(leg.rung.line)}+`;
}

function priceText2(rung) {
  return `${rung.price} · ${Number(rung.dec).toFixed(2)}x`;
}

function anchorPill(tag) {
  const pill = el("span", `pill ${tag.k || "info"}`, tag.t);
  if (tag.tip) {
    pill.addEventListener("pointerenter", () => showTip(pill, tag.tip));
    pill.addEventListener("pointerleave", hideTip);
    pill.addEventListener("click", (event) => {
      event.stopPropagation();
      showTip(pill, tag.tip);
      setTimeout(hideTip, 3200);
    });
  }
  return pill;
}

function anchorPills(leg, limit) {
  const row = el("div", "pills");
  const tags = (leg.tags || []).slice(0, limit || 6);
  tags.forEach((tag) => row.append(anchorPill(tag)));
  return row;
}

// One bar per game, oldest to newest. Green reached the mark, red fell short.
function anchorSpark(values, mark, tall) {
  const wrap = el("div", tall ? "spark tall" : "spark");
  const top = Math.max(...values, mark || 0, 1);
  values.forEach((value) => {
    const bar = document.createElement("i");
    bar.style.height = `${Math.max(6, Math.round((value / top) * 100))}%`;
    if (mark != null && value < mark) bar.className = "under";
    bar.title = String(value);
    wrap.append(bar);
  });
  return wrap;
}

function anchorVerdict(leg) {
  if (leg.hit == null) return null;
  return el("span", `verdict ${leg.hit ? "hit" : "miss"}`, leg.hit ? `HIT · ${leg.act}` : `MISS · ${leg.act}`);
}

function openAnchorLeg(leg) {
  state.anchorOpen = anchorKey(leg);
  foldedSet().delete(leg.game);
  paintBoard();
  requestAnimationFrame(() => {
    const node = document.querySelector(`[data-leg="${anchorKey(leg)}"]`);
    if (node) node.scrollIntoView({ block: "center", behavior: "smooth" });
  });
}

function anchorHero(day, record) {
  const section = el("section", "hero");
  const picks = anchorPicks(day);
  const games = day.games || [];
  const open = games.some((game) => game.status !== "final");
  const head = el("div", "hero-head");
  const titles = el("div");
  titles.append(el("p", "eyebrow", "Anchor picks"));
  const today = state.manifest && state.manifest.today === day.date;
  const first = record && record.nights && record.nights.first;
  titles.append(el("h2", "", !open ? "How the anchors did" : today ? "Tonight's anchors" : `Anchors for ${shortDate(day.date)}`));
  const sub = el("p", "hero-sub");
  if (picks.length) {
    sub.textContent = "Steady scorers, a rung each has cleared in at least nine games of ten, a price that still pays, and a line the book has not just pushed up.";
  } else if (open && games.some((game) => !anchorGameHasLadder(day, game))) {
    sub.textContent = "No leg clears every gate yet. Alternate ladders post through the day and this fills in as they do.";
  } else if (first && day.date < first) {
    sub.textContent = `Alternate ladders were not captured before ${shortDate(first)}, so there are no picks to grade on this slate.`;
  } else {
    sub.textContent = "No leg clears every gate on this slate. Passing is part of the system.";
  }
  titles.append(sub);
  head.append(titles);
  section.append(head);

  if (picks.length) {
    const grid = el("div", "picks");
    picks.forEach((leg) => grid.append(anchorPickCard(leg)));
    section.append(grid);
    const parlay = anchorParlay(day, picks, record);
    if (parlay) section.append(parlay);
  }
  if (record) {
    section.append(anchorTiles(record));
    section.append(anchorMethod(record));
  }
  return section;
}

function anchorGameHasLadder(day, game) {
  const view = ((day.anchor || {}).games || {})[game.id];
  return Boolean(view && (view.legs || []).some((leg) => (leg.ladder || []).length));
}

function anchorPickCard(leg) {
  const card = el("button", "pick");
  card.type = "button";
  if (leg.hit != null) card.classList.add(leg.hit ? "hit" : "miss");
  const top = el("div", "pick-top");
  top.append(el("span", "pick-rank", String(leg.pick)));
  const verdict = anchorVerdict(leg);
  top.append(verdict || el("span", "price", priceText2(leg.rung)));
  const who = el("div");
  who.append(el("div", "pick-who", leg.name));
  who.append(el("div", "pick-where", `${leg.team} vs ${leg.opp} · ${leg.grade}`));
  const line = el("div", "pick-leg");
  line.append(el("b", "", rungText(leg)), el("span", "", leg.short));
  if (verdict) line.append(el("span", "price", priceText2(leg.rung)));
  const facts = el("div", "pick-facts");
  facts.append(
    el("b", "", `${leg.rung.k}/${leg.rung.n}`), document.createTextNode(" this season · "),
    el("b", "", `${leg.rung.k10}/${leg.rung.n10}`), document.createTextNode(" last ten"),
    document.createElement("br"),
    document.createTextNode(`Main line ${formatNumber(leg.line)} · averages ${formatNumber(leg.mean)}`),
  );
  card.append(top, who, line, anchorSpark(leg.vals || [], leg.rung.line), facts, anchorPills(leg, 4));
  card.addEventListener("click", () => openAnchorLeg(leg));
  return card;
}

function anchorParlay(day, picks, record) {
  const info = day.anchor && day.anchor.parlay;
  if (!info) return null;
  const top = picks.slice(0, info.legs);
  const row = el("div", "parlay");
  const settled = top.every((leg) => leg.hit != null);
  row.append(el("span", "big", `${Number(info.dec).toFixed(2)}x`));
  const text = el("span");
  const landed = settled ? (top.every((leg) => leg.hit) ? " It landed." : " It missed.") : "";
  text.append(
    document.createTextNode(`Top ${info.legs} together at the multiplied price. Needs to land `),
    el("b", "", pct(1 / info.dec)),
    document.createTextNode(` of the time to break even.${landed}`),
  );
  row.append(text);
  const nights = record && record.nights;
  if (nights && nights.n) {
    const past = el("span");
    past.append(
      document.createTextNode("All three landed on "),
      el("b", "", `${nights.all3} of ${nights.n}`),
      document.createTextNode(" graded nights."),
    );
    row.append(past);
  }
  if (info.same_game) {
    row.append(el("span", "", "Two legs share a game. Books price same-game slips below the multiplied number."));
  }
  return row;
}

function anchorTile(label, big, small, tone) {
  const tile = el("div", `tile ${tone || ""}`.trim());
  tile.append(el("small", "", label), el("b", "", big), el("span", "", small));
  return tile;
}

function anchorTiles(record) {
  const grid = el("div", "tiles");
  const safe = (part) => part && part.n;
  if (safe(record.top5)) {
    grid.append(anchorTile("Picks graded", `${record.top5.hit}/${record.top5.n}`, `${pct(record.top5.rate)} landed · ${signedRate(record.top5.roi)} a leg`, record.top5.roi >= 0 ? "up" : "down"));
  }
  if (safe(record.pool)) {
    grid.append(anchorTile("Every qualifying leg", `${record.pool.hit}/${record.pool.n}`, `${pct(record.pool.rate)} landed · ${signedRate(record.pool.roi)} a leg`, record.pool.roi >= 0 ? "up" : "down"));
  }
  if (record.nights && record.nights.n) {
    grid.append(anchorTile("Top three all landed", `${record.nights.all3}/${record.nights.n}`, "nights with three picks"));
  }
  if (safe(record.control)) {
    grid.append(anchorTile("Same rung, any player", signedRate(record.control.roi), `${record.control.hit}/${record.control.n} landed without the gates`, record.control.roi >= 0 ? "up" : "down"));
  }
  if (safe(record.raised)) {
    grid.append(anchorTile("After a raised line", signedRate(record.raised.roi), `${record.raised.hit}/${record.raised.n} landed, so they are blocked`, record.raised.roi >= 0 ? "up" : "down"));
  }
  return grid;
}

function anchorMethod(record) {
  const rules = record.rules || {};
  const box = el("details", "method");
  box.append(el("summary", "", "How a leg makes the list, and what the record does and does not show"));
  const list = el("ul");
  const item = (strong, rest) => {
    const li = el("li");
    li.append(el("b", "", strong), document.createTextNode(rest));
    list.append(li);
  };
  item("A real role. ", `Top ${rules.role_rank} on his team in the stat among players active tonight, ${rules.role_minutes}+ minutes a game, ${rules.min_games}+ games played, and top three in at least half his games. Bench shooters and swing scorers stay off.`);
  item("A scoring line. ", `Points, PRA, points + rebounds, or points + assists.${record.boards && record.boards.n ? ` Rebound and assist floors went ${record.boards.hit}/${record.boards.n} (${signedRate(record.boards.roi)} a leg), so they show on the game but are not picked.` : ""}`);
  item("A floor, not a streak. ", `The alternate rung he has reached in ${pct(rules.clear)} or more of his games all season. The last five games do not move it.`);
  item("A price that pays. ", `Between ${Number(rules.price_low).toFixed(2)}x and ${Number(rules.price_high).toFixed(2)}x. Shorter pays too little; longer means the book sees a problem the season average does not.`);
  item("No raised line. ", "If tonight's main number is above his last five posted numbers, the leg is blocked. The book has already priced the hot run.");
  item("Ranked by the chance it lands. ", "The book's price and his season record are blended, the way Bill Benter blended a model with the public odds. One leg per player, two per game, five at most.");
  box.append(list);
  const span = record.nights && record.nights.first ? `${shortDate(record.nights.first)} to ${shortDate(record.nights.last)}` : "the nights with full ladders";
  box.append(el("p", "", `The record is walk-forward: each night is graded using only games played before it, at the last price captured before tip. It covers ${span}, which is a small sample. The blind ladder in the same price window lost ${record.blind && record.blind.roi != null ? signedRate(record.blind.roi).replace("-", "") : "about 5%"} a leg, so the book's margin is real and the edge shown here is thin and unproven. Size bets as if it could be zero.`));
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
  const bits = [];
  (script.h2h || []).slice(-2).forEach((meeting) => {
    bits.push(`${shortDate(meeting.date)}: ${meeting.away} ${meeting.away_score}, ${meeting.home} ${meeting.home_score}`);
  });
  if (bits.length) box.append(el("p", "", `This season: ${bits.join(" · ")}.`));
  if (script.form) {
    const form = Object.entries(script.form).map(([team, margin]) => `${team} ${margin >= 0 ? "+" : ""}${formatNumber(margin)}`);
    box.append(el("p", "", `Last ten, average margin: ${form.join(", ")}.`));
  }
  return box;
}

function anchorCarry(team, info, final) {
  const box = el("div", "carry");
  box.append(el("h4", "", `${team} scoring lead`));
  const carry = info.carry;
  if (!carry) {
    box.append(el("p", "", "Not enough games yet to call it."));
  } else {
    box.append(el("div", "who", carry.lead));
    const unit = carry.source === "line" ? "line" : "average";
    const versus = el("p");
    versus.append(document.createTextNode(`${formatNumber(carry.lead_num)} ${unit}, ${formatNumber(carry.gap)} clear of ${carry.second} (${formatNumber(carry.second_num)}).`));
    box.append(versus);
    const held = el("p");
    held.append(
      document.createTextNode("A gap this size has held "),
      el("b", "", pct(carry.conf)),
      document.createTextNode(carry.conf_n ? ` of ${carry.conf_n} times.` : " of the time."),
    );
    if (carry.team_rate != null) {
      held.append(document.createTextNode(` ${team}'s top line has led ${pct(carry.team_rate)} of ${carry.team_n} games.`));
    }
    box.append(held);
    if (carry.lead_led != null && carry.second_led != null) {
      box.append(el("p", "", `Led the team: ${carry.lead.split(" ").slice(-1)[0]} ${pct(carry.lead_led)}, ${carry.second.split(" ").slice(-1)[0]} ${pct(carry.second_led)} of recent games.`));
    }
    if (carry.outscored) {
      const out = carry.outscored;
      const better = out.pra > out.pts ? "PRA is the safer line for him." : out.pra < out.pts ? "He holds up on points alone." : "";
      box.append(el("p", "", `When a teammate outscored him (${out.n} games), PRA stayed within 20% of its line ${out.pra} times and points ${out.pts}. ${better}`.trim()));
    }
    if (final && carry.right != null) {
      const result = el("p");
      result.append(
        el("span", carry.right ? "right" : "wrong", carry.right ? "Held. " : "Flipped. "),
        document.createTextNode(carry.actual ? `${carry.actual} led with ${carry.actual_pts}.` : ""),
      );
      box.append(result);
    }
  }
  if ((info.out || []).length) {
    const names = info.out.map((item) => `${item.name} (${formatNumber(item.pts)})`).join(", ");
    box.append(el("p", "", `Out: ${names}. About ${formatNumber(info.miss_pts)} points a game to replace.`));
  }
  return box;
}

function anchorLegRow(leg) {
  const key = anchorKey(leg);
  const open = state.anchorOpen === key;
  const row = el("button", `leg ${leg.status}${open ? " open" : ""}`);
  row.type = "button";
  row.dataset.leg = key;
  const name = el("div", "leg-name", leg.name);
  name.append(el("small", "", leg.short));
  const right = el("div", "leg-rung");
  if (leg.rung) {
    right.textContent = `${rungText(leg)} `;
    right.append(el("small", "", `${leg.rung.price} · ${leg.rung.k}/${leg.rung.n}`));
  } else {
    right.textContent = leg.line == null ? "no line" : `line ${formatNumber(leg.line)}`;
    right.append(el("small", "", leg.floors && leg.floors.f90 ? `90% floor ${leg.floors.f90}` : "no rung"));
  }
  const pills = anchorPills(leg, 4);
  if (leg.status === "pick") pills.prepend(anchorPill({ t: `Pick ${leg.pick}`, k: "story", tip: "One of tonight's ranked picks." }));
  const verdict = anchorVerdict(leg);
  if (verdict) pills.prepend(verdict);
  row.append(name, right, pills);
  row.addEventListener("click", () => {
    state.anchorOpen = open ? "" : key;
    paintBoard();
  });
  return row;
}

function anchorRungClass(share) {
  if (share >= 1) return "c100";
  if (share >= 0.9) return "c90";
  if (share >= 0.8) return "c80";
  if (share >= 0.7) return "c70";
  return "";
}

function anchorMap(leg) {
  const box = el("div", "map");
  const ten = Math.min(10, (leg.vals || []).length);

  box.append(el("h5", "", `${leg.label} by game, oldest to newest`));
  const mark = leg.rung ? leg.rung.line : leg.line;
  box.append(anchorSpark(leg.vals || [], mark, true));
  const lineBits = [];
  if (leg.line != null) lineBits.push(`Main line ${formatNumber(leg.line)}`);
  if (leg.open != null && leg.open !== leg.line) lineBits.push(`opened ${formatNumber(leg.open)}`);
  if (leg.line_avg != null) lineBits.push(`last five numbers averaged ${formatNumber(leg.line_avg)}`);
  if (mark != null) lineBits.push(`bars are green at ${formatNumber(mark)} or more`);
  box.append(el("p", "", `${lineBits.join(" · ")}.`));

  box.append(el("h5", "", "Alternate ladder"));
  if ((leg.ladder || []).length) {
    const rungs = el("div", "rungs");
    leg.ladder.forEach(([line, price, clears, lastTen]) => {
      const share = clears / leg.n;
      const dec = american(price);
      const chip = el("div", `rung ${anchorRungClass(share)}`.trim());
      if (leg.rung && leg.rung.line === line) chip.classList.add("best");
      if (dec && dec < 1.08) chip.classList.add("cheap");
      if (leg.act != null) chip.classList.add(leg.act >= line ? "hit" : "miss");
      chip.append(el("b", "", `${formatNumber(line)}+`));
      chip.append(el("span", "", `${price}${dec ? ` · ${dec.toFixed(2)}x` : ""}`));
      const bar = el("span", "bar");
      const fill = document.createElement("i");
      fill.style.width = `${Math.round(share * 100)}%`;
      bar.append(fill);
      chip.append(bar);
      chip.append(el("span", "", `${clears}/${leg.n} · L10 ${lastTen}/${ten}`));
      chip.title = `Reached ${formatNumber(line)} in ${clears} of ${leg.n} games (${Math.round(share * 100)}%). Price implies ${Math.round(impliedOf(price) * 100)}%.`;
      rungs.append(chip);
    });
    box.append(rungs);
    const key = el("div", "rung-key");
    [["var(--accent-2)", "never missed"], ["var(--good)", "90%+"], ["#a3e635", "80%+"], ["var(--warn)", "70%+"]].forEach(([color, label]) => {
      const item = el("span");
      const swatch = document.createElement("i");
      swatch.style.background = color;
      item.append(swatch, document.createTextNode(label));
      key.append(item);
    });
    key.append(el("span", "", "Outlined: the highest rung that clears the gates. Faded: pays under 1.08x."));
    box.append(key);
  } else {
    box.append(el("p", "", "The alternate ladder is not posted yet."));
  }
  const floors = leg.floors || {};
  box.append(el("p", "", `Season floors: never below ${formatNumber(leg.low)} · 90% of games at ${floors.f90 == null ? "–" : floors.f90}+ · 80% at ${floors.f80 == null ? "–" : floors.f80}+ · 70% at ${floors.f70 == null ? "–" : floors.f70}+.`));

  if ((leg.why_not || []).length) {
    box.append(el("h5", "", leg.status === "watch" ? "Why it is not a pick" : "Notes"));
    leg.why_not.forEach((line) => box.append(el("p", "", `${line}.`.replace("..", "."))));
  }

  box.append(el("h5", "", "Profile"));
  const facts = el("div", "facts");
  const fact = (label, text, tip) => {
    const item = el("div", "fact");
    item.append(el("small", "", label), el("b", "", text));
    if (tip) item.title = tip;
    facts.append(item);
  };
  fact("Average", formatNumber(leg.mean));
  fact("Median", formatNumber(leg.median));
  fact("Swing", `±${formatNumber(leg.sd)}`, `Standard deviation. ${Math.round(leg.cv * 100)}% of his average; under 33% is tight.`);
  fact("Tail", leg.skew >= 0.3 ? "Upside" : leg.skew <= -0.3 ? "Downside" : "Even", `Skew ${leg.skew}. Upside means his misses are small and his big nights are big.`);
  fact("Last 5", formatNumber(leg.l5), "Shown for context. It does not move the pick.");
  fact("Minutes", `${formatNumber(leg.min)} ±${formatNumber(leg.min_sd)}`);
  fact("Team rank", `#${leg.rank}`, "Rank in this stat among teammates active tonight.");
  fact("Top three", leg.top3 == null ? "–" : pct(leg.top3), "Share of recent games he finished top three on his team in this stat.");
  fact("Role", leg.grade, "Star: top three in 70%+ of games with a tight spread. Core: top three in half or more. Swing: less.");
  box.append(facts);

  const context = [];
  (leg.splits || []).forEach((split) => {
    context.push(`Without ${split.name} (${split.n} games): ${formatNumber(split.without)}. With him: ${formatNumber(split.with)}.`);
  });
  if (leg.opp_ratio != null) {
    context.push(`${leg.opp} allow ${Math.round(leg.opp_ratio * 100)}% of the league average in this stat.`);
  }
  if (leg.star_ratio != null) {
    context.push(`Lead scorers post ${Math.round(leg.star_ratio * 100)}% of their average against ${leg.opp}.`);
  }
  if (context.length) {
    box.append(el("h5", "", "Tonight"));
    context.forEach((line) => box.append(el("p", "", line)));
  }
  const link = el("button", "leg-more", "Open his player page");
  link.type = "button";
  link.addEventListener("click", () => openPlayer(leg.id));
  box.append(link);
  return box;
}

function american(price) {
  const number = Number(String(price).replace("+", ""));
  if (!Number.isFinite(number) || number === 0) return null;
  return number < 0 ? 1 + 100 / -number : 1 + number / 100;
}

function impliedOf(price) {
  const dec = american(price);
  return dec ? 1 / dec : 0;
}

function anchorGame(game, view) {
  const wrap = el("div", "anchor-game");
  const final = game.status === "final";
  const bar = el("div", "scriptbar");
  bar.append(anchorScript(game, view));
  [game.away, game.home].forEach((team) => {
    const info = (view.teams || {})[team];
    if (info) bar.append(anchorCarry(team, info, final));
  });
  wrap.append(bar);

  const legs = view.legs || [];
  if (!legs.length) return wrap;
  const showAll = Boolean(state.anchorAll && state.anchorAll[game.id]);
  const grid = el("div", "legs");
  let hidden = 0;
  [game.away, game.home].forEach((team) => {
    const order = { pick: 0, pool: 1, watch: 2 };
    const mine = legs
      .filter((leg) => leg.team === team)
      .sort((a, b) => order[a.status] - order[b.status]
        || (a.pick || 9) - (b.pick || 9)
        || (a.status === "watch" ? a.rank - b.rank || a.name.localeCompare(b.name) : (b.score || 0) - (a.score || 0)));
    if (!mine.length) return;
    const column = el("div", "legs-team");
    const live = mine.filter((leg) => leg.status !== "watch");
    column.append(el("h4", "", `${team} · ${live.length ? `${live.length} ${live.length === 1 ? "leg clears" : "legs clear"} the gates` : "nothing clears the gates"}`));
    const shown = showAll ? mine : mine.filter((leg, index) => leg.status !== "watch" || index < 2 || state.anchorOpen === anchorKey(leg));
    hidden += mine.length - shown.length;
    shown.forEach((leg) => {
      column.append(anchorLegRow(leg));
      if (state.anchorOpen === anchorKey(leg)) column.append(anchorMap(leg));
    });
    grid.append(column);
  });
  wrap.append(grid);
  if (hidden || showAll) {
    const more = el("button", "leg-more", showAll ? "Show fewer lines" : `Show ${hidden} more line${hidden === 1 ? "" : "s"} on the watch list`);
    more.type = "button";
    more.addEventListener("click", () => {
      if (!state.anchorAll) state.anchorAll = {};
      state.anchorAll[game.id] = !showAll;
      paintBoard();
    });
    wrap.append(more);
  }
  return wrap;
}
