"""Daily loop between Prop Comp and the NBA Model Progressive Daily Learning chat.

Prop Comp publishes a compact brief ChatGPT can read. ChatGPT writes a
machine-readable findings block. This module pulls that block from the public
share snapshot when the link has been updated, stores it as research notes,
and never lets a finding change a score or gate until the Report's split-half
test adopts it.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

from propcomp.db import ROOT

EASTERN = ZoneInfo("America/New_York")
FINDINGS = ROOT / "data" / "chatgpt_findings.json"
PROMPT = ROOT / "data" / "chatgpt_daily_prompt.md"
SHARE_ID = "6b3436aa-7fd0-83e8-bf3e-dfb855bf5085"
SHARE_IDS = (
    SHARE_ID,
    "6b340ed8-682c-83e8-8bc6-148dc7870fe5",
    "6b303cf3-0e70-83e8-a682-149280ab1f1e",
)
SHARE_API = f"https://chatgpt.com/backend-api/share/{SHARE_ID}"
SHARE_PAGE = f"https://chatgpt.com/share/{SHARE_ID}"
SHARE_TITLE = "NBA Model Progressive Daily Learning"
MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}
BOARD_ROW = re.compile(
    r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|",
    re.MULTILINE,
)
BOARD_DECISION = re.compile(r"Combination decision\s*[—:\-]+\s*(.+)", re.IGNORECASE)
BOARD_DATE = re.compile(
    r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})",
    re.IGNORECASE,
)
BOARD_UPDATED = re.compile(r"Updated\s+([^\n*]+)", re.IGNORECASE)
SITE = "https://philiplee15.github.io/prop-comp"
SCHEMA = "propcomp-findings"
USER_AGENT = "prop-comp/1.0 (personal research board)"
BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
FENCE = re.compile(
    r"```(?:propcomp-findings|json)\s*(\{.*?\})\s*```",
    re.DOTALL | re.IGNORECASE,
)


def _now() -> str:
    return datetime.now(EASTERN).isoformat(timespec="seconds")


def empty_store() -> dict:
    return {
        "about": (
            "ChatGPT daily findings for Prop Comp. Notes only. A finding can show on "
            "the board and Report immediately. It changes a score or gate only after "
            "the same split-half test used for every other rule."
        ),
        "schema": SCHEMA,
        "thread": SHARE_PAGE,
        "thread_title": SHARE_TITLE,
        "library_file": "NBA_Progressive_Model.md",
        "library_id": "libfile_abe54229d240819186c1fd20cb6d2c2c",
        "site": SITE,
        "updated_at": None,
        "share_updated_at": None,
        "ingest": {"ok": False, "detail": "not run"},
        "board": None,
        "days": [],
    }


def load_findings() -> dict:
    try:
        data = json.loads(FINDINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty_store()
    if not isinstance(data, dict):
        return empty_store()
    store = empty_store()
    store.update({key: data.get(key, store.get(key)) for key in store})
    days = []
    for item in data.get("days") or []:
        cleaned = normalize_day(item)
        if cleaned:
            days.append(cleaned)
    store["days"] = sorted(days, key=lambda item: item["date"], reverse=True)
    return store


def save_findings(store: dict) -> None:
    FINDINGS.parent.mkdir(parents=True, exist_ok=True)
    FINDINGS.write_text(json.dumps(store, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def normalize_day(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    date = str(item.get("date") or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        return None
    findings = [_note(entry) for entry in item.get("findings") or [] if _note(entry)]
    proposed = [_rule(entry) for entry in item.get("proposed_rules") or [] if _rule(entry)]
    rejected = [_rule(entry) for entry in item.get("rejected") or [] if _rule(entry)]
    forecasts = [_forecast(entry) for entry in item.get("forecasts") or [] if _forecast(entry)]
    results = [_result(entry) for entry in item.get("results") or [] if _result(entry)]
    return {
        "date": date,
        "model_version": str(item.get("model_version") or "").strip() or None,
        "source": str(item.get("source") or "chatgpt-daily-audit"),
        "status": "notes-only",
        "summary": str(item.get("summary") or "").strip(),
        "forecasts": forecasts,
        "results": results,
        "findings": findings,
        "proposed_rules": proposed,
        "rejected": rejected,
    }


def _note(entry) -> dict | None:
    if isinstance(entry, str) and entry.strip():
        return {"title": entry.strip(), "detail": "", "status": "proposed"}
    if not isinstance(entry, dict):
        return None
    title = str(entry.get("title") or entry.get("finding") or "").strip()
    if not title:
        return None
    status = str(entry.get("status") or "proposed").strip().lower()
    if status not in {"proposed", "observed", "rejected", "validated"}:
        status = "proposed"
    # ChatGPT cannot mark a Prop Comp rule validated. That stays with the Report.
    if status not in {"proposed", "observed", "rejected"}:
        status = "proposed"
    return {
        "title": title,
        "detail": str(entry.get("detail") or entry.get("why") or "").strip(),
        "status": status,
        "feature": str(entry.get("feature") or "").strip() or None,
    }


def _rule(entry) -> dict | None:
    note = _note(entry if isinstance(entry, dict) else {"title": str(entry)})
    if not note:
        return None
    return {"title": note["title"], "detail": note["detail"], "status": "proposed"}


def _forecast(entry) -> dict | None:
    if not isinstance(entry, dict):
        return None
    name = str(entry.get("name") or entry.get("player") or "").strip()
    if not name:
        return None
    return {
        "name": name,
        "market": str(entry.get("market") or entry.get("stat") or "").strip(),
        "threshold": entry.get("threshold") or entry.get("line"),
        "note": str(entry.get("note") or "").strip(),
    }


def _result(entry) -> dict | None:
    if not isinstance(entry, dict):
        return None
    name = str(entry.get("name") or entry.get("player") or "").strip()
    if not name:
        return None
    hit = entry.get("hit")
    return {
        "name": name,
        "market": str(entry.get("market") or entry.get("stat") or "").strip(),
        "threshold": entry.get("threshold") or entry.get("line"),
        "actual": entry.get("actual") if entry.get("actual") is not None else entry.get("act"),
        "hit": hit if isinstance(hit, bool) else None,
    }


def extract_blocks(text: str) -> list[dict]:
    found = []
    blob = text or ""
    for match in FENCE.finditer(blob):
        try:
            payload = json.loads(match.group(1))
        except ValueError:
            continue
        if isinstance(payload, dict) and (
            payload.get("schema") == SCHEMA or payload.get("date")
        ):
            found.append(payload)
    if found:
        return found
    decoder = json.JSONDecoder()
    needle = '"schema"'
    start = 0
    while True:
        idx = blob.find(needle, start)
        if idx < 0:
            break
        brace = blob.rfind("{", 0, idx)
        if brace < 0:
            start = idx + len(needle)
            continue
        try:
            payload, end = decoder.raw_decode(blob[brace:])
        except ValueError:
            start = idx + len(needle)
            continue
        if isinstance(payload, dict) and payload.get("schema") == SCHEMA:
            found.append(payload)
        start = brace + max(end, 1)
    return found


def messages_from_share(data: dict) -> list[str]:
    texts = []
    mapping = data.get("mapping") or {}
    rows = []
    for node in mapping.values():
        message = (node or {}).get("message") or {}
        role = ((message.get("author") or {}).get("role"))
        if role not in {"user", "assistant"}:
            continue
        parts = ((message.get("content") or {}).get("parts")) or []
        blob = []
        for part in parts:
            if isinstance(part, str) and part.strip():
                blob.append(part)
            elif isinstance(part, dict) and part.get("text"):
                blob.append(str(part["text"]))
        if blob:
            rows.append((message.get("create_time") or 0, "\n".join(blob)))
    rows.sort()
    texts.extend(text for _, text in rows)
    return texts


def fetch_share(timeout: int = 25, share_id: str | None = None) -> dict:
    api = f"https://chatgpt.com/backend-api/share/{share_id or SHARE_ID}"
    last_error = None
    for agent in (USER_AGENT, BROWSER_UA):
        request = urllib.request.Request(
            api,
            headers={"User-Agent": agent, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as error:
            last_error = error
    raise last_error


def _version_key(value) -> tuple:
    parts = []
    for bit in str(value or "0").split("."):
        try:
            parts.append(int(bit))
        except ValueError:
            parts.append(0)
    return tuple(parts) or (0,)


def merge_days(store: dict, incoming: list[dict]) -> int:
    by_date = {item["date"]: item for item in store.get("days") or []}
    latest = {}
    for raw in incoming:
        day = normalize_day(raw.get("day") if isinstance(raw.get("day"), dict) else raw)
        if not day:
            continue
        previous_incoming = latest.get(day["date"])
        if previous_incoming and _version_key(day.get("model_version")) < _version_key(previous_incoming.get("model_version")):
            continue
        latest[day["date"]] = day
    added = 0
    for day in latest.values():
        previous = by_date.get(day["date"])
        if previous == day:
            continue
        if previous and _version_key(day.get("model_version")) < _version_key(previous.get("model_version")):
            continue
        by_date[day["date"]] = day
        added += 1
    store["days"] = sorted(by_date.values(), key=lambda item: item["date"], reverse=True)
    return added


def extract_board(texts: list[str]) -> dict | None:
    for text in reversed(texts or []):
        if "Combination decision" not in text and "Top 10 individual" not in text:
            continue
        decision_match = BOARD_DECISION.search(text)
        date_match = BOARD_DATE.search(text)
        updated_match = BOARD_UPDATED.search(text)
        lines = []
        for row in BOARD_ROW.finditer(text):
            rank = int(row.group(1))
            name = row.group(2).strip()
            if rank < 1 or rank > 20 or name.lower() in {"player", "rank", "metric"}:
                continue
            lines.append(
                {
                    "rank": rank,
                    "name": name,
                    "threshold": row.group(3).strip(),
                    "price": row.group(4).strip(),
                }
            )
        if not decision_match and not lines:
            continue
        date = None
        if date_match:
            month = MONTHS.get(date_match.group(1).lower())
            day = int(date_match.group(2))
            if month:
                date = f"2026-{month:02d}-{day:02d}"
        return {
            "date": date,
            "updated": updated_match.group(1).strip() if updated_match else None,
            "decision": decision_match.group(1).strip() if decision_match else None,
            "lines": lines[:10],
            "source": "chatgpt-paper",
            "note": (
                "ChatGPT paper research from the living model. Separate from Prop Comp "
                "Challenge Double, locked safe, and walk-forward grades."
            ),
        }
    return None


def ensure_thread_notes(store: dict) -> None:
    latest = latest_day(store)
    if not latest:
        return
    titles = {item.get("title") for item in latest.get("findings") or []}
    extras = [
        {
            "title": "Single ChatGPT source of truth",
            "detail": (
                "Daily audits and paper boards now live in NBA Model Progressive Daily Learning. "
                "Older Parlay Loss snapshots stay historical. ChatGPT paper parlays stay a separate sample."
            ),
            "status": "observed",
            "feature": "F14",
        },
        {
            "title": "Conditional usage displacement",
            "detail": (
                "A star floor can fail when a teammate absorbs the night's shots, as in the Siakam/Oubre miss. "
                "Prop Comp now shows that as a current-season research note. It changes a score only after split-half holds."
            ),
            "status": "proposed",
            "feature": "F06/F12",
        },
    ]
    findings = list(latest.get("findings") or [])
    changed = False
    for extra in extras:
        if extra["title"] not in titles:
            findings.append(extra)
            changed = True
    if changed:
        latest["findings"] = findings
        store["days"] = [latest] + [day for day in store.get("days") or [] if day.get("date") != latest.get("date")]
        store["days"] = sorted(store["days"], key=lambda item: item["date"], reverse=True)


def ingest_share(store: dict | None = None) -> dict:
    store = store or load_findings()
    if os.environ.get("PROPCOMP_CHATGPT_INGEST", "1") == "0":
        store["ingest"] = {"ok": False, "detail": "ingest skipped"}
        return store
    blocks = []
    reached = 0
    latest_update = store.get("share_updated_at")
    errors = []
    primary_texts = []
    for share_id in SHARE_IDS:
        try:
            payload = fetch_share(share_id=share_id)
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError, TypeError) as error:
            errors.append(f"{share_id}: {error}")
            continue
        reached += 1
        update = payload.get("update_time")
        if update and share_id == SHARE_ID:
            latest_update = update
        elif update and latest_update is None:
            latest_update = update
        texts = messages_from_share(payload)
        if share_id == SHARE_ID:
            primary_texts = texts
        for text in texts:
            blocks.extend(extract_blocks(text))
    if not reached:
        store["ingest"] = {"ok": False, "detail": "share fetch failed: " + "; ".join(errors)}
        return store
    added = merge_days(store, blocks)
    ensure_thread_notes(store)
    board = extract_board(primary_texts)
    if board:
        store["board"] = board
    store["thread"] = SHARE_PAGE
    store["thread_title"] = SHARE_TITLE
    store["share_updated_at"] = latest_update
    store["updated_at"] = _now()
    if blocks:
        store["ingest"] = {
            "ok": True,
            "detail": f"read {len(blocks)} findings block{'s' if len(blocks) != 1 else ''}, updated {added} day{'s' if added != 1 else ''}",
        }
    else:
        store["ingest"] = {
            "ok": True,
            "detail": "share reachable, no propcomp-findings block yet; kept stored notes",
        }
    return store


def latest_day(store: dict) -> dict | None:
    days = store.get("days") or []
    return days[0] if days else None


def build_brief(postmortem: dict, findings: dict, generated: str) -> dict:
    nights = postmortem.get("nights") or []
    last = nights[0] if nights else {}
    lessons = []
    for lesson in postmortem.get("lessons") or []:
        lessons.append(
            {
                "date": lesson.get("date"),
                "title": lesson.get("title"),
                "added": lesson.get("added") or [],
                "evidence": lesson.get("evidence"),
            }
        )
    locked = []
    for leg in last.get("locked") or []:
        locked.append(
            {
                "name": leg.get("name"),
                "code": leg.get("code"),
                "line": leg.get("line"),
                "safe": leg.get("safe"),
                "act": leg.get("act"),
                "line_hit": leg.get("hit"),
                "safe_hit": leg.get("safe_hit"),
            }
        )
    picks = []
    for leg in last.get("picks") or []:
        picks.append(
            {
                "name": leg.get("name"),
                "code": leg.get("code"),
                "line": leg.get("line"),
                "act": leg.get("act"),
                "hit": leg.get("hit"),
                "safe": leg.get("safe"),
                "safe_hit": leg.get("safe_hit"),
            }
        )
    return {
        "schema": "propcomp-brief",
        "generated_at": generated,
        "site": SITE,
        "read": {
            "board": f"{SITE}/",
            "report": f"{SITE}/report.html",
            "postmortem": f"{SITE}/data/postmortem.json",
            "brief": f"{SITE}/data/chatgpt_brief.json",
            "findings": f"{SITE}/data/chatgpt_findings.json",
            "today": f"{SITE}/data/days/{(generated or '')[:10]}.json" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", (generated or "")[:10]) else f"{SITE}/data/manifest.json",
            "last_graded": f"{SITE}/data/days/{last['date']}.json" if last.get("date") else f"{SITE}/data/manifest.json",
            "manifest": f"{SITE}/data/manifest.json",
            "raw_brief": "https://raw.githubusercontent.com/philiplee15/prop-comp/main/docs/data/chatgpt_brief.json",
            "raw_findings": "https://raw.githubusercontent.com/philiplee15/prop-comp/main/docs/data/chatgpt_findings.json",
            "raw_postmortem": "https://raw.githubusercontent.com/philiplee15/prop-comp/main/docs/data/postmortem.json",
        },
        "rules": {
            "notes_only": "ChatGPT findings are research notes. They change Prop Comp scores or gates after the Report split-half test adopts them.",
            "do_not_mix_samples": "Keep ChatGPT prospective forecasts and Prop Comp walk-forward ledgers as separate hit rates.",
            "eighty_percent": "Judge 80% on Prop Comp locked safe, not on posted-line overs or a 3-forecast night.",
        },
        "tiers": postmortem.get("tiers") or {},
        "split_half": {
            "locked_first": (postmortem.get("tiers") or {}).get("locked_first"),
            "locked_second": (postmortem.get("tiers") or {}).get("locked_second"),
            "line_first": (postmortem.get("tiers") or {}).get("line_base", {}).get("first") if isinstance((postmortem.get("tiers") or {}).get("line_base"), dict) else None,
            "line_second": (postmortem.get("tiers") or {}).get("line_base", {}).get("second") if isinstance((postmortem.get("tiers") or {}).get("line_base"), dict) else None,
        },
        "last_graded_night": {
            "date": last.get("date"),
            "shine": picks,
            "locked_safe": locked,
            "misses": [
                {
                    "name": miss.get("name"),
                    "code": miss.get("code"),
                    "line": miss.get("line"),
                    "act": miss.get("act"),
                    "tier": miss.get("tier"),
                    "diagnosis": ((miss.get("diagnosis") or {}).get("verdict")),
                }
                for miss in last.get("misses") or []
            ],
        },
        "lessons": lessons,
        "chatgpt_findings": {
            "updated_at": findings.get("updated_at"),
            "ingest": findings.get("ingest"),
            "latest": latest_day(findings),
        },
        "prompt_file": "data/chatgpt_daily_prompt.md",
    }


def refresh(postmortem: dict, generated: str) -> tuple[dict, dict]:
    store = ingest_share(load_findings())
    save_findings(store)
    brief = build_brief(postmortem, store, generated)
    return store, brief


def _self_test() -> None:
    sample = """
    notes
    ```propcomp-findings
    {"schema":"propcomp-findings","date":"2026-12-26","model_version":"1.7","summary":"audit","findings":[{"title":"Blowout resistance","detail":"Tatum scored before sitting","status":"validated"}]}
    ```
    """
    blocks = extract_blocks(sample)
    assert len(blocks) == 1, blocks
    bare = extract_blocks('notes {"schema":"propcomp-findings","date":"2026-12-27","summary":"bare"} end')
    assert len(bare) == 1 and bare[0]["date"] == "2026-12-27"
    day = normalize_day(blocks[0])
    assert day["date"] == "2026-12-26"
    assert day["findings"][0]["status"] == "proposed"
    store = empty_store()
    assert merge_days(store, blocks) == 1
    assert merge_days(store, blocks) == 0
    store["days"][0]["model_version"] = "1.14"
    older = dict(blocks[0], model_version="1.7")
    assert merge_days(store, [older]) == 0
    assert store["days"][0]["model_version"] == "1.14"
    board = extract_board(
        [
            "# December 29 — NBA parlay research\n**Updated 12:09 PM PST · Kalshi**\n"
            "### Combination decision — PASS for now\n"
            "| Rank | Player | Threshold | Price | Primary risk |\n"
            "| 1 | Desmond Bane | 2+ threes | 84¢ | Expensive threshold |\n"
        ]
    )
    assert board and board["decision"].startswith("PASS") and board["lines"][0]["name"] == "Desmond Bane"
    brief = build_brief({"tiers": {"locked_all": {"n": 1}}, "nights": [], "lessons": []}, store, "now")
    assert brief["schema"] == "propcomp-brief"
    assert brief["read"]["brief"].endswith("/data/chatgpt_brief.json")
    today_brief = build_brief({"tiers": {}, "nights": [{"date": "2026-12-25"}], "lessons": []}, store, "2026-12-26T22:00:00-05:00")
    assert today_brief["read"]["today"].endswith("/data/days/2026-12-26.json")
    assert today_brief["read"]["last_graded"].endswith("/data/days/2026-12-25.json")
    assert today_brief["split_half"]["locked_first"] is None
    print("chatgpt_loop self-test ok")


if __name__ == "__main__":
    _self_test()
    store = ingest_share(load_findings())
    save_findings(store)
    print(store["ingest"]["detail"], "days", len(store["days"]))
