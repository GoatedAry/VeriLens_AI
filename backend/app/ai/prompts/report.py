"""Prompt template for summarizing verified verdicts without introducing unverified facts."""

from __future__ import annotations

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field


class ReportSummaryOutput(BaseModel):
    executive_summary: str = Field(..., max_length=1500)
    key_limitations: list[str] = Field(default_factory=list)


REPORT_SUMMARY_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Summarize only the verified claim verdicts and evidence IDs supplied below. "
            "Do NOT introduce new factual claims, URLs, dates, or certainty beyond the verdicts.",
        ),
        (
            "human",
            "Mode: {mode}\n"
            "<verified_verdicts>\n{verdicts_json}\n</verified_verdicts>",
        ),
    ]
)
