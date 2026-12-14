"""Graph state and the Pydantic schemas the LLM must fill."""

import operator
from typing import Annotated, List, Literal, Optional, TypedDict

from pydantic import BaseModel, Field


# Lists of allowed values that more than one class uses.
# The 19 countries Adzuna's search supports
Country = Literal["at", "au", "be", "br", "ca", "ch", "de", "es", "fr", "gb",
                  "in", "it", "mx", "nl", "nz", "pl", "sg", "us", "za"]
Outlook = Literal["Favourable", "Competitive", "Hard to fill"]
# Optional details. Empty means the user did not say.
Currency = Literal["", "AUD", "BRL", "CAD", "CHF", "EUR", "GBP", "INR",
                   "MXN", "NZD", "PLN", "SGD", "USD", "ZAR"]
Seniority = Literal["", "intern", "junior", "mid", "senior", "lead"]
WorkMode = Literal["", "remote", "on-site", "hybrid"]


class State(TypedDict):
    # Input and clarification
    request: str  # the user's raw text
    role: str  # extracted from the request
    location: str
    country: str  # Adzuna country code, e.g. "in"
    currency: str  # what to show salaries in; empty means the country's own
    seniority: str  # optional, e.g. "senior"; empty means not said
    work_mode: str  # optional: "remote", "on-site" or "hybrid"; empty means not said
    max_days_old: int  # date range: only postings from the last N days
    target_postings: int  # with fewer than this, the search is widened
    qa: list  # clarifying questions and the user's answers
    questions: List[str]  # empty means the request is clear

    # Search plan and fetching
    search_plan: dict
    plan_approved: bool  # True once the user accepts the plan
    plan_note: str  # shown with the plan when a change could not be made
    searches: list  # every tool call made, for the run notes
    search_results: list  # raw jobs from the latest search
    postings: list  # unique jobs collected so far
    attempts: int

    # Analysis
    # Batches run in parallel; operator.add joins their lists instead of overwriting.
    skill_results: Annotated[list, operator.add]  # one list of skills per posting
    analysis: dict

    # Output
    brief: dict
    markdown: str


class SkillBatch(TypedDict):
    """The input of one parallel `extract_skills` run."""
    batch: list  # up to 50 postings


class RequestCheck(BaseModel):
    role: str = Field(description="Singular job title from the request or answers, without seniority "
                                  "or remote words, empty if not given")
    location: str = Field(description="City or state from the request or answers, empty if not given. "
                                      "For 'the whole state', give the state's name")
    country: Literal[Country, "unsupported"] = Field(
        description="Country of the location. 'unsupported' only if it is clearly in a country not listed")
    currency: Currency = Field(description="Currency the user asked to see salaries in, empty if they did not say")
    seniority: Seniority = Field(description="Seniority the user named, empty if they did not say")
    work_mode: WorkMode = Field(description="Work mode the user named, empty if they did not say")
    max_days_old: int = Field(description="How recent postings must be, in days, e.g. 30 for 'last month'. "
                                          "3650 for 'any time', 0 if they did not say")
    target_postings: int = Field(description="How many job postings they want analysed, not how many people "
                                             "to hire. 0 if they did not say")
    questions: List[str] = Field(description="1-3 questions if anything is still ambiguous, else empty", max_length=3)


class SearchPlan(BaseModel):
    titles: List[str] = Field(
        description="Plain job titles only (no location, no words like 'jobs'). The role itself first, then up to 2 variants",
        min_length=1,
        max_length=3,
    )
    where: str = Field(description="City or state to search, empty for the whole country")
    country: Country


class PlanChange(BaseModel):
    """The user's reply to the plan: an approval, or an edited plan."""
    titles: List[str] = Field(description="Job titles after this reply, one per item: the searched one "
                                          "first, then the ones used only to widen",
                              min_length=1, max_length=6)  # room for titles the user adds
    where: str = Field(description="City or state to search, empty for the whole country")
    approved: bool = Field(description="True only if the user says to go ahead, with no change requested. "
                                       "Asking for something is never approval, even if the plan already has it")
    country: Literal[Country, "unsupported"] = Field(
        description="The country `where` is really in (Austin is 'us', Pune is 'in'), not the old plan's. "
                    "'unsupported' if that place is in a country not listed, e.g. Japan")
    currency: Currency = Field(description="Salary currency after this reply")
    seniority: Seniority = Field(description="Seniority after this reply")
    work_mode: WorkMode = Field(description="Work mode after this reply")
    max_days_old: int = Field(description="Date range in days after this reply; 3650 for any age")
    target_postings: int = Field(description="Target number of postings after this reply")
    question: str = Field(description="One question if the requested change is too vague to apply, else empty")


class PostingSkills(BaseModel):
    # Code never reads this, but without it the model loses its place in a batch of 50 and runs on.
    posting: int = Field(description="Posting number")
    skills: List[str] = Field(description="Skills named in that posting, using standard spellings")


class BatchSkills(BaseModel):
    postings: List[PostingSkills]


class Finding(BaseModel):
    text: str = Field(description="One full sentence a recruiter can read on its own, with its figure")
    about: Literal["demand", "salary", "skills", "employers"] = Field(
        description="What the sentence is about. demand: how many postings there are, "
                                  "or when they were posted. salary: pay. skills or employers: which ones, "
                                  "named in the sentence as in the data")


class BriefDraft(BaseModel):
    """What the LLM writes. Code checks its numbers and adds the counts and confidence tags."""

    summary: str = Field(description="2-3 sentences")
    findings: List[Finding] = Field(min_length=2, max_length=5)
    suggested_title: str = Field(description="Job title to put on the job ad, e.g. 'Data Analyst'")
    outlook: Outlook
    outlook_reason: str = Field(description="One line")


class Insight(BaseModel):
    text: str
    postings_behind: int
    confidence: Literal["High", "Medium", "Low"]


class Recommendations(BaseModel):
    job_title: str
    salary_band: str
    top_skills: List[str]


class Demand(BaseModel):
    """How much hiring there is. Filled by code, never by the LLM."""
    postings: int
    oldest: Optional[str]  # date of the oldest posting, None if there are none
    newest: Optional[str]
    top_employers: List[str]
    pay_disclosed: str  # share of postings that state pay


class MarketBrief(BaseModel):
    summary: str
    demand: Demand
    insights: List[Insight]
    recommendations: Recommendations
    outlook: Outlook
    outlook_reason: str
    warnings: List[str]
    run_notes: dict
