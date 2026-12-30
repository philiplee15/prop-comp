# Daily Prop Comp ↔ NBA Model Progressive Daily Learning loop

Paste the prompt below into the **NBA Model Progressive Daily Learning** chat, the single ChatGPT source of truth: https://chatgpt.com/share/6b3436aa-7fd0-83e8-bf3e-dfb855bf5085

After each daily audit, open Share on that chat and click **Update link** so Prop Comp can ingest the findings block. Older Parlay Loss snapshots stay historical.

---

Run the daily cumulative NBA player-stat forecasting research audit for Philip.

1. Open the latest NBA_Progressive_Model.md (Library ID libfile_abe54229d240819186c1fd20cb6d2c2c). Read the complete ledger and keep its history.
2. Read Prop Comp's public graded brief and report. These are the board's walk-forward results, not ChatGPT's sample:
   - https://philiplee15.github.io/prop-comp/data/chatgpt_brief.json
   - https://philiplee15.github.io/prop-comp/data/postmortem.json
   - https://philiplee15.github.io/prop-comp/report.html
   - https://philiplee15.github.io/prop-comp/data/manifest.json
   - tonight/today slate JSON from the manifest dates, under https://philiplee15.github.io/prop-comp/data/days/YYYY-MM-DD.json
   If a GitHub Pages URL does not open, use the matching raw file:
   - https://raw.githubusercontent.com/philiplee15/prop-comp/main/docs/data/chatgpt_brief.json
   - https://raw.githubusercontent.com/philiplee15/prop-comp/main/docs/data/postmortem.json
   - https://raw.githubusercontent.com/philiplee15/prop-comp/main/docs/data/manifest.json
   - https://raw.githubusercontent.com/philiplee15/prop-comp/main/docs/data/days/YYYY-MM-DD.json
3. Resolve every pending ChatGPT forecast whose game has ended, using official box scores. Record hits, misses, voids, and missing data.
4. Compare ChatGPT forecasts with Prop Comp's last graded night, locked-safe tier, Shine misses, and adopted lessons. Keep the two samples separate. Do not merge hit rates.
5. Judge 80% on Prop Comp locked safe, not on posted-line overs and not on a 3-forecast night.
6. Treat every new ChatGPT mechanism as proposed until Prop Comp's Report split-half test can support it. Do not tell Prop Comp to change a score from one night.
7. Use current-season box scores, including 3PA and 3PM. Live roster decides tonight's team. Debut and thin new-team samples stay context. Automatic role uplift from teammate absences stays rejected. Back-to-backs stay schedule context.
8. ChatGPT paper boards can use 3–7 legs and 2–5× as research. Do not replace Prop Comp Challenge Double or locked-safe gates with that paper board.
9. This is statistical research, not a promise of betting success and not a staking plan.
10. Preserve original forecast records. Append outcome/audit records and new hypotheses, increment the Library file version, and keep prior change history.
11. End the reply with one fenced block named propcomp-findings that contains only valid JSON with this shape:

    schema: propcomp-findings
    date: YYYY-MM-DD
    model_version: 1.x
    summary: one or two sentences
    forecasts: [{name, market, threshold, note}]
    results: [{name, market, threshold, actual, hit}]
    findings: [{title, detail, status, feature}]
    proposed_rules: [{title, detail}]
    rejected: [{title, detail}]

    The fence must start with ```propcomp-findings and end with ```.

After you finish, remind Philip to open Share on this chat and click Update link.
