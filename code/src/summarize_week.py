"""
Generate, fact-check, and persist a weekly coaching summary paragraph for the
dashboard using Gemini AI (via GEMINI_AI_TOKEN in CI) with a deterministic
grounded fallback. Never called by build_dashboard.py directly.
"""

import csv
import json
import math
import os
import re
import subprocess
import urllib.error
import urllib.request
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from schema import HistorySnapshot, WeeklySummary

REPOS_CSV = Path("data/interim/repos.csv")
ISSUES_CSV = Path("data/interim/issues.csv")
HISTORY_JSONL = Path("data/final/history.jsonl")
SUMMARY_JSON = Path("data/final/weekly_summary.json")

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
OWNER = "Asifdotexe"


def compute_metrics(
    repos_csv: Path = REPOS_CSV,
    issues_csv: Path = ISSUES_CSV,
    history_jsonl: Path = HISTORY_JSONL,
) -> dict:
    """Compute ground-truth snapshot metrics, 4-week burn rate, and clearance pace."""
    with open(repos_csv, encoding="utf-8") as f:
        repos = list(csv.DictReader(f))
    with open(issues_csv, encoding="utf-8") as f:
        issues = list(csv.DictReader(f))

    issue_counts = Counter(iss["repo_name"] for iss in issues if iss.get("repo_name"))
    total_repos = len(repos)
    total_issues = len(issues)
    active_repos = sum(1 for r in repos if issue_counts.get(r["name"], 0) > 0)
    zero_repos = total_repos - active_repos
    top_repos = issue_counts.most_common(5)
    top5_sum = sum(cnt for _, cnt in top_repos)
    concentration_pct = round((top5_sum / total_issues) * 100, 1) if total_issues > 0 else 0.0

    history_rows: list[HistorySnapshot] = []
    if history_jsonl.exists():
        with open(history_jsonl, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    history_rows.append(HistorySnapshot.model_validate_json(line))

    latest = history_rows[-1] if history_rows else None
    prev = history_rows[-2] if len(history_rows) >= 2 else None

    if latest:
        date_str = latest.date
        iso_week = latest.iso_week
        opened = latest.opened
        closed = latest.closed
    else:
        today = datetime.now(UTC).date()
        y, w, _ = today.isocalendar()
        date_str = today.strftime("%Y-%m-%d")
        iso_week = f"{y}-W{w:02d}"
        opened = 0
        closed = 0

    prev_issues = prev.total_issues if prev and prev.total_issues is not None else total_issues
    issue_delta = total_issues - prev_issues
    net_week = opened - closed

    recent_4w = history_rows[-4:] if history_rows else []
    avg_net_burn = (
        round(sum((h.closed - h.opened) for h in recent_4w) / len(recent_4w), 1)
        if recent_4w
        else 0.0
    )
    weeks_to_clear = math.ceil(total_issues / avg_net_burn) if avg_net_burn > 0 and total_issues > 0 else None
    target_pace_quarter = math.ceil(total_issues / 12) if total_issues > 0 else 0

    return {
        "date": date_str,
        "iso_week": iso_week,
        "total_repos": total_repos,
        "total_issues": total_issues,
        "active_repos": active_repos,
        "zero_repos": zero_repos,
        "concentration_pct": concentration_pct,
        "top5_sum": top5_sum,
        "opened": opened,
        "closed": closed,
        "net_week": net_week,
        "issue_delta": issue_delta,
        "avg_net_burn": avg_net_burn,
        "weeks_to_clear": weeks_to_clear,
        "target_pace_quarter": target_pace_quarter,
        "top_repos": top_repos,
        "repo_names": {r["name"] for r in repos},
    }


def fetch_weekly_issue_activity(ref_date: str, owner: str = OWNER) -> dict[str, list[dict]]:
    """
    Fetch issues opened and closed in the 7 days ending at ref_date via gh CLI
    when GH_TOKEN is available. Returns empty lists gracefully if unavailable.
    """
    if not os.environ.get("GH_TOKEN"):
        return {"opened": [], "closed": []}

    try:
        end_dt = datetime.strptime(ref_date, "%Y-%m-%d").date()
        start_dt = end_dt - timedelta(days=6)
        opened_q = f"author:{owner} is:issue created:{start_dt}..{end_dt}"
        closed_q = f"author:{owner} is:issue closed:{start_dt}..{end_dt}"

        def _search(query: str) -> list[dict]:
            res = subprocess.run(
                ["gh", "api", "search/issues", "-f", f"q={query}", "-f", "per_page=15"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if res.returncode != 0 or not res.stdout:
                return []
            payload = json.loads(res.stdout)
            items = []
            for item in payload.get("items", []):
                repo_url = item.get("repository_url", "")
                repo_name = repo_url.rsplit("/", 1)[-1] if repo_url else ""
                title = (item.get("title") or "").strip()
                if repo_name and title:
                    items.append({"repo": repo_name, "title": title})
            return items

        return {"opened": _search(opened_q), "closed": _search(closed_q)}
    except (OSError, ValueError, json.JSONDecodeError, subprocess.SubprocessError):
        return {"opened": [], "closed": []}


def sanitize_summary_text(text: str) -> str:
    """Normalize whitespace and strip em-dashes or markdown wrapping from model output."""
    cleaned = text.replace("\u2014", ", ").replace("&mdash;", ", ").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip('"\' ')


def verify_summary_grounding(text: str, metrics: dict) -> tuple[bool, str]:
    """
    Verify that a candidate summary paragraph contains no hallucinated numbers
    or backticked repo names, and fits UI length constraints.
    """
    cleaned = sanitize_summary_text(text)
    if not (20 <= len(cleaned) <= 480):
        return False, f"Summary length {len(cleaned)} out of [20, 480] bounds"

    allowed_numbers = {
        *(str(metrics[k]) for k in ("total_repos", "total_issues", "active_repos", "zero_repos", "concentration_pct", "top5_sum", "opened", "closed", "target_pace_quarter")),
        *(str(abs(metrics[k])) for k in ("net_week", "issue_delta", "avg_net_burn")),
        metrics["date"][:4],
        "5",
        "12",
        *(str(cnt) for _, cnt in metrics["top_repos"]),
        *(num for name in metrics["repo_names"] for num in re.findall(r"\d+", name)),
    }
    if metrics["weeks_to_clear"] is not None:
        allowed_numbers.add(str(metrics["weeks_to_clear"]))

    for token in re.findall(r"\b\d+(?:\.\d+)?%?", cleaned):
        if token.rstrip("%") not in allowed_numbers:
            return False, f"Ungrounded number '{token}' in summary"

    for bt in re.findall(r"`([^`]+)`", cleaned):
        if bt not in metrics["repo_names"]:
            return False, f"Unknown backticked repo '{bt}' in summary"

    return True, cleaned


def build_fallback_summary(metrics: dict, activity: dict[str, list[dict]] | None = None) -> str:
    """Build a motivating, grounded coaching summary without an LLM."""
    opened, closed = metrics["opened"], metrics["closed"]
    if closed > opened:
        verdict = f"Strong week: you knocked down {closed} issues while opening {opened}"
    elif opened > closed:
        verdict = f"Planning-heavy week: you scoped {opened} new items and closed {closed}"
    elif closed > 0:
        verdict = f"Steady week: you closed {closed} issues and opened {opened}"
    else:
        verdict = "Quiet week on issue turnover"

    activity = activity or {"opened": [], "closed": []}
    closed_repos = list(dict.fromkeys(x["repo"] for x in activity.get("closed", [])))
    opened_repos = list(dict.fromkeys(x["repo"] for x in activity.get("opened", [])))
    top_repos = [name for name, _ in metrics["top_repos"][:2]]

    focus_parts = []
    if closed_repos:
        focus_parts.append(f"shipping fixes in {', '.join(closed_repos[:2])}")
    if opened_repos:
        focus_parts.append(f"scoping work in {', '.join(opened_repos[:2])}")
    if not focus_parts and top_repos:
        focus_parts.append(f"with main backlog in {', '.join(top_repos)}")
    focus_clause = f" ({'; '.join(focus_parts)})" if focus_parts else ""

    if metrics["weeks_to_clear"] is not None:
        pace_clause = (
            f"At your 4-week burn rate of {metrics['avg_net_burn']} net/week, "
            f"you will clear all {metrics['total_issues']} open issues in ~{metrics['weeks_to_clear']} weeks "
            f"(or aim for {metrics['target_pace_quarter']}/week to finish in 12 weeks)."
        )
    else:
        pace_clause = (
            f"Target {metrics['target_pace_quarter']} net closures/week to clear all "
            f"{metrics['total_issues']} open issues within 12 weeks."
        )

    return f"{verdict}{focus_clause}. {pace_clause}"


def call_gemini(prompt: str, token: str, model: str = DEFAULT_GEMINI_MODEL) -> str:
    """Call Gemini generateContent REST API using Python stdlib urllib."""
    url = f"{GEMINI_API_BASE}/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 220},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": token,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    candidates = body.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini returned no candidates")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        raise RuntimeError("Gemini returned empty text")
    return text


def _build_prompt(metrics: dict, activity: dict[str, list[dict]]) -> str:
    top_desc = ", ".join(f"{name} ({cnt})" for name, cnt in metrics["top_repos"]) or "none"
    closed_list = "; ".join(f"{x['repo']}: {x['title']}" for x in activity.get("closed", [])[:6]) or "none recorded"
    opened_list = "; ".join(f"{x['repo']}: {x['title']}" for x in activity.get("opened", [])[:6]) or "none recorded"
    pace_hint = (
        f"4-week net burn rate: {metrics['avg_net_burn']}/week (~{metrics['weeks_to_clear']} weeks to clear)"
        if metrics["weeks_to_clear"] is not None
        else f"Target pace to clear in 12 weeks: {metrics['target_pace_quarter']} net closures/week"
    )
    return (
        "You are a motivating engineering coach writing a concise 2-3 sentence weekly brief "
        "(max 420 characters) for a solo developer's GitHub backlog dashboard.\n"
        "Include:\n"
        "1. A motivating verdict (e.g. crushed execution vs planning-heavy week).\n"
        "2. High-level projects touched, what was knocked down, and what was created.\n"
        "3. The concrete weekly pace needed to clear the backlog.\n"
        "Rules: Use ONLY exact numbers and repo names below. No em-dashes, no markdown, no bullets.\n\n"
        f"Week: {metrics['iso_week']} ({metrics['date']})\n"
        f"Opened this week: {metrics['opened']} | Closed this week: {metrics['closed']} | Open total: {metrics['total_issues']} across {metrics['active_repos']} active / {metrics['total_repos']} total repos\n"
        f"Knocked down this week: {closed_list}\n"
        f"Created this week: {opened_list}\n"
        f"Heaviest repos: {top_desc}\n"
        f"{pace_hint}\n"
    )


def generate_and_persist_summary(
    summary_path: Path = SUMMARY_JSON,
    repos_csv: Path = REPOS_CSV,
    issues_csv: Path = ISSUES_CSV,
    history_jsonl: Path = HISTORY_JSONL,
    token: str | None = None,
    model: str = DEFAULT_GEMINI_MODEL,
) -> WeeklySummary:
    """
    Generate a verified weekly coaching summary via Gemini AI (when token is present)
    or fall back to a deterministic grounded summary, and persist to weekly_summary.json.
    """
    metrics = compute_metrics(repos_csv=repos_csv, issues_csv=issues_csv, history_jsonl=history_jsonl)
    activity = fetch_weekly_issue_activity(metrics["date"])
    api_token = token if token is not None else os.environ.get("GEMINI_AI_TOKEN", "").strip()

    chosen: WeeklySummary | None = None

    if api_token:
        try:
            raw = call_gemini(_build_prompt(metrics, activity), api_token, model=model)
            ok, result = verify_summary_grounding(raw, metrics)
            if ok:
                chosen = WeeklySummary(
                    date=metrics["date"],
                    iso_week=metrics["iso_week"],
                    summary=result,
                    source="gemini",
                    model=model,
                    verified=True,
                )
            else:
                print(f"Gemini summary rejected by grounding check: {result}")
        except (urllib.error.URLError, TimeoutError, RuntimeError, ValueError, KeyError) as exc:
            print(f"Gemini summary unavailable ({exc}); using fallback.")

    if chosen is None:
        chosen = WeeklySummary(
            date=metrics["date"],
            iso_week=metrics["iso_week"],
            summary=build_fallback_summary(metrics, activity),
            source="fallback",
            model="",
            verified=True,
        )

    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(chosen.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(f"Persisted weekly summary ({chosen.source}) to {summary_path}")
    return chosen


def load_or_fallback_summary(
    summary_path: Path = SUMMARY_JSON,
    repos_csv: Path = REPOS_CSV,
    issues_csv: Path = ISSUES_CSV,
    history_jsonl: Path = HISTORY_JSONL,
) -> WeeklySummary:
    """
    Read persisted weekly_summary.json without calling Gemini.
    Generates a local deterministic fallback only if weekly_summary.json does not exist.
    """
    if summary_path.exists():
        try:
            return WeeklySummary.model_validate_json(summary_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"Existing summary unreadable ({exc}); building local fallback.")

    return generate_and_persist_summary(
        summary_path=summary_path,
        repos_csv=repos_csv,
        issues_csv=issues_csv,
        history_jsonl=history_jsonl,
        token="",
    )


if __name__ == "__main__":
    generate_and_persist_summary()
