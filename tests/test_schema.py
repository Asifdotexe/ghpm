"""
Unit tests for Pydantic schema validation and domain invariants.
"""

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

# Add code/src to path
sys.path.insert(0, str(Path(__file__).parent.parent / "code" / "src"))

from schema import HistorySnapshot, IssueModel, RepoModel, WeeklySummary
from summarize_week import (
    compute_metrics,
    generate_and_persist_summary,
    load_or_fallback_summary,
    verify_summary_grounding,
)


def test_valid_history_snapshot():
    data = {
        "date": "2026-09-12",
        "iso_week": "2026-W37",
        "total_repos": 100,
        "total_issues": 116,
        "active_repos": 46,
        "zero_repos": 54,
        "concentration_pct": 42.2,
        "opened": 5,
        "closed": 9,
    }
    snapshot = HistorySnapshot.model_validate(data)
    assert snapshot.date == "2026-09-12"
    assert snapshot.iso_week == "2026-W37"
    assert snapshot.opened == 5
    assert snapshot.closed == 9


def test_valid_imputed_history_snapshot_with_null_stock():
    data = {
        "date": "2026-09-05",
        "iso_week": "2026-W36",
        "total_repos": None,
        "total_issues": None,
        "active_repos": None,
        "zero_repos": None,
        "concentration_pct": None,
        "opened": 6,
        "closed": 4,
    }
    snapshot = HistorySnapshot.model_validate(data)
    assert snapshot.date == "2026-09-05"
    assert snapshot.total_repos is None
    assert snapshot.opened == 6


def test_coherence_failure_between_date_and_iso_week():
    # 2026-09-12 is Saturday of 2026-W37, not 2026-W40
    data = {
        "date": "2026-09-12",
        "iso_week": "2026-W40",
        "total_repos": 100,
        "active_repos": 46,
        "zero_repos": 54,
    }
    with pytest.raises(ValidationError) as exc:
        HistorySnapshot.model_validate(data)
    assert "Coherence failure" in str(exc.value)


def test_stock_conservation_invariant_failure():
    # 60 + 30 = 90 != 100
    data = {
        "date": "2026-09-12",
        "iso_week": "2026-W37",
        "total_repos": 100,
        "active_repos": 60,
        "zero_repos": 30,
    }
    with pytest.raises(ValidationError) as exc:
        HistorySnapshot.model_validate(data)
    assert "Stock conservation invariant failed" in str(exc.value)


def test_negative_flux_validation_failure():
    data = {
        "date": "2026-09-12",
        "iso_week": "2026-W37",
        "opened": -1,
    }
    with pytest.raises(ValidationError) as exc:
        HistorySnapshot.model_validate(data)
    assert "greater_than_equal" in str(exc.value)


def test_concentration_pct_out_of_bounds():
    data = {
        "date": "2026-09-12",
        "iso_week": "2026-W37",
        "concentration_pct": 105.0,
    }
    with pytest.raises(ValidationError) as exc:
        HistorySnapshot.model_validate(data)
    assert "less_than_equal" in str(exc.value)


def test_repo_model_validation():
    valid = RepoModel.model_validate({"name": "ghpm", "description": "tool", "updatedAt": "2026-10-11T00:00:00Z"})
    assert valid.name == "ghpm"

    with pytest.raises(ValidationError):
        RepoModel.model_validate({"name": ""})


def test_issue_model_validation():
    valid = IssueModel.model_validate({"repo_name": "ghpm", "issue_number": 19, "title": "test"})
    assert valid.issue_number == 19

    with pytest.raises(ValidationError):
        IssueModel.model_validate({"repo_name": ""})


def test_weekly_summary_schema_validation():
    valid = WeeklySummary.model_validate(
        {
            "date": "2026-12-26",
            "iso_week": "2026-W52",
            "summary": "Backlog burned down by 3 net issues across 74 repositories.",
            "source": "gemini",
            "model": "gemini-2.5-flash",
            "verified": True,
        }
    )
    assert valid.source == "gemini"

    with pytest.raises(ValidationError):
        WeeklySummary.model_validate(
            {
                "date": "2026-12-26",
                "iso_week": "2026-W01",
                "summary": "Invalid ISO week coherence.",
                "source": "fallback",
            }
        )

    with pytest.raises(ValidationError):
        WeeklySummary.model_validate(
            {
                "date": "2026-12-26",
                "iso_week": "2026-W52",
                "summary": "Summary with em-dash \u2014 disallowed.",
                "source": "fallback",
            }
        )


def test_summary_grounding_verifier_rejects_hallucinations():
    metrics = {
        "date": "2026-12-26",
        "iso_week": "2026-W52",
        "total_repos": 74,
        "total_issues": 72,
        "active_repos": 34,
        "zero_repos": 40,
        "concentration_pct": 40.3,
        "top5_sum": 29,
        "opened": 2,
        "closed": 5,
        "net_week": -3,
        "issue_delta": -3,
        "avg_net_burn": 3.0,
        "weeks_to_clear": 24,
        "target_pace_quarter": 6,
        "top_repos": [("DORA", 8)],
        "repo_names": {"DORA", "ghpm"},
    }
    ok, cleaned = verify_summary_grounding(
        "Backlog fell by 3 net issues to 72 open across 74 repos, led by DORA (8).",
        metrics,
    )
    assert ok and "72" in cleaned

    bad_num, reason_num = verify_summary_grounding(
        "Backlog jumped to 999 open issues across 74 repos.",
        metrics,
    )
    assert not bad_num and "999" in reason_num

    bad_repo, reason_repo = verify_summary_grounding(
        "Most issues live in `nonexistent-repo` with 72 open.",
        metrics,
    )
    assert not bad_repo and "nonexistent-repo" in reason_repo


def test_generate_summary_missing_token_and_mocked_gemini(tmp_path, monkeypatch):
    repos_csv = tmp_path / "repos.csv"
    issues_csv = tmp_path / "issues.csv"
    history_jsonl = tmp_path / "history.jsonl"
    summary_json = tmp_path / "weekly_summary.json"

    repos_csv.write_text("name,description,updatedAt\nDORA,EDA tool,2026-12-21T07:54:38Z\n", encoding="utf-8")
    issues_csv.write_text("repo_name,issue_number,title,labels\nDORA,73,Fix bug,bug\n", encoding="utf-8")
    history_jsonl.write_text(
        '{"date": "2026-12-26", "iso_week": "2026-W52", "total_repos": 1, "total_issues": 1, '
        '"active_repos": 1, "zero_repos": 0, "concentration_pct": 100.0, "opened": 0, "closed": 1}\n',
        encoding="utf-8",
    )

    monkeypatch.delenv("GEMINI_AI_TOKEN", raising=False)
    fallback = generate_and_persist_summary(
        summary_path=summary_json,
        repos_csv=repos_csv,
        issues_csv=issues_csv,
        history_jsonl=history_jsonl,
        token="",
    )
    assert fallback.source == "fallback"
    assert "DORA" in fallback.summary

    monkeypatch.setattr(
        "summarize_week.call_gemini",
        lambda prompt, token, model="gemini-2.5-flash": (
            "Backlog burned down by 1 net issue to 1 open in DORA across 1 repository."
        ),
    )
    ai_summary = generate_and_persist_summary(
        summary_path=summary_json,
        repos_csv=repos_csv,
        issues_csv=issues_csv,
        history_jsonl=history_jsonl,
        token="fake-token",
    )
    assert ai_summary.source == "gemini"
    assert ai_summary.verified is True

    # Hallucinated Gemini output must fall back to the existing verified summary or deterministic fallback
    monkeypatch.setattr(
        "summarize_week.call_gemini",
        lambda prompt, token, model="gemini-2.5-flash": "Backlog hit 420 open issues.",
    )
    guarded = generate_and_persist_summary(
        summary_path=summary_json,
        repos_csv=repos_csv,
        issues_csv=issues_csv,
        history_jsonl=history_jsonl,
        token="fake-token",
    )
    assert guarded.verified is True
    assert "420" not in guarded.summary


def test_load_or_fallback_never_calls_gemini_and_pace_math(tmp_path, monkeypatch):
    repos_csv = tmp_path / "repos.csv"
    issues_csv = tmp_path / "issues.csv"
    history_jsonl = tmp_path / "history.jsonl"
    summary_json = tmp_path / "weekly_summary.json"

    repos_csv.write_text("name,description,updatedAt\nDORA,EDA tool,2026-12-21T07:54:38Z\n", encoding="utf-8")
    issues_csv.write_text(
        "repo_name,issue_number,title,labels\nDORA,1,A,bug\nDORA,2,B,bug\nDORA,3,C,bug\nDORA,4,D,bug\n",
        encoding="utf-8",
    )
    history_jsonl.write_text(
        '{"date": "2026-12-19", "iso_week": "2026-W51", "total_repos": 1, "total_issues": 6, '
        '"active_repos": 1, "zero_repos": 0, "concentration_pct": 100.0, "opened": 1, "closed": 3}\n'
        '{"date": "2026-12-26", "iso_week": "2026-W52", "total_repos": 1, "total_issues": 4, '
        '"active_repos": 1, "zero_repos": 0, "concentration_pct": 100.0, "opened": 0, "closed": 2}\n',
        encoding="utf-8",
    )

    metrics = compute_metrics(repos_csv=repos_csv, issues_csv=issues_csv, history_jsonl=history_jsonl)
    assert metrics["avg_net_burn"] == 2.0
    assert metrics["weeks_to_clear"] == 2
    assert metrics["target_pace_quarter"] == 1

    monkeypatch.setenv("GEMINI_AI_TOKEN", "should-not-be-called")
    monkeypatch.setattr(
        "summarize_week.call_gemini",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Gemini must not be called on dashboard build")),
    )
    res = load_or_fallback_summary(
        summary_path=summary_json,
        repos_csv=repos_csv,
        issues_csv=issues_csv,
        history_jsonl=history_jsonl,
    )
    assert res.source == "fallback"
    assert "~2 weeks" in res.summary
