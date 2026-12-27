"""
Pydantic schemas and domain invariant validators for ghpm datasets.
"""

import re
from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

ISO_WEEK_REGEX = re.compile(r"^\d{4}-W\d{2}$")


class RepoModel(BaseModel):
    """Schema representing a tracked GitHub repository entry."""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(..., min_length=1)
    description: str = ""
    updatedAt: str = ""


class IssueModel(BaseModel):
    """Schema representing a tracked GitHub issue item."""

    model_config = ConfigDict(extra="ignore")

    repo_name: str = Field(..., min_length=1)
    issue_number: int | str
    title: str = ""
    labels: str = ""


def validate_iso_week(date_str: str, iso_week: str) -> None:
    """Validate YYYY-Www format and exact calendar coherence with date_str."""
    if not ISO_WEEK_REGEX.match(iso_week):
        raise ValueError(f"Invalid iso_week format '{iso_week}', expected YYYY-Www")

    dt = datetime.strptime(date_str, "%Y-%m-%d").date()
    iso_year, iso_week_num, _ = dt.isocalendar()
    expected_week = f"{iso_year}-W{iso_week_num:02d}"
    if iso_week != expected_week:
        raise ValueError(
            f"Coherence failure: date '{date_str}' belongs to ISO week '{expected_week}', not '{iso_week}'"
        )


class HistorySnapshot(BaseModel):
    """
    Schema representing a point-in-time weekly velocity and backlog snapshot.
    Enforces strict mathematical coherence between calendar dates and ISO weeks,
    and conservation of stock repository states.
    """

    model_config = ConfigDict(extra="ignore")

    date: str
    iso_week: str
    total_repos: int | None = Field(default=None, ge=0)
    total_issues: int | None = Field(default=None, ge=0)
    active_repos: int | None = Field(default=None, ge=0)
    zero_repos: int | None = Field(default=None, ge=0)
    concentration_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    opened: int = Field(default=0, ge=0)
    closed: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_domain_invariants(self) -> Self:
        validate_iso_week(self.date, self.iso_week)

        # Stock conservation invariant
        if (
            self.total_repos is not None
            and self.active_repos is not None
            and self.zero_repos is not None
            and (self.active_repos + self.zero_repos != self.total_repos)
        ):
            raise ValueError(
                f"Stock conservation invariant failed: active_repos ({self.active_repos}) + "
                f"zero_repos ({self.zero_repos}) != total_repos ({self.total_repos})"
            )

        return self


class WeeklySummary(BaseModel):
    """
    Schema representing the persisted weekly AI/fallback briefing paragraph.
    Enforces ISO week coherence and bans em-dashes in rendered UI copy.
    """

    model_config = ConfigDict(extra="ignore")

    date: str
    iso_week: str
    summary: str = Field(..., min_length=10, max_length=500)
    source: Literal["gemini", "fallback"]
    model: str = ""
    verified: bool = True

    @model_validator(mode="after")
    def validate_summary_invariants(self) -> Self:
        validate_iso_week(self.date, self.iso_week)

        if "\u2014" in self.summary or "&mdash;" in self.summary:
            raise ValueError("Summary must not contain em-dashes")

        return self
