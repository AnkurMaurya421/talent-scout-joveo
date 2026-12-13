"""One function per graph node. The LLM reads and writes text; code does the maths."""

import os
from collections import Counter
from statistics import median, quantiles
from typing import Literal, Type, TypeVar, cast

from dotenv import load_dotenv
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI
from langgraph.types import interrupt
from pydantic import BaseModel

from schemas import (BatchSkills, BriefDraft, Insight, MarketBrief, Recommendations,
                     RequestCheck, SearchPlan, State)
from tools import search_job_postings

load_dotenv()
llm = ChatOpenAI(model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"), temperature=0, max_retries=2)

BATCH_SIZE = 50
CURRENCY = {"in": "INR", "us": "USD", "gb": "GBP", "ca": "CAD", "au": "AUD", "de": "EUR", "fr": "EUR", "sg": "SGD"}


Schema = TypeVar("Schema", bound=BaseModel)


def ask_llm(schema: Type[Schema], prompt: str) -> Schema:
    """LLM call that returns a validated Pydantic object (retried if malformed)."""
    return cast(Schema, llm.with_structured_output(schema).with_retry(stop_after_attempt=2).invoke(prompt))


def input_request(state: State):
    return {"qa": [], "searches": [], "postings": [], "attempts": 0}


def check_input(state: State):
    check = ask_llm(RequestCheck, f"""You check a hiring request before a job market search.
Request: {state['request']!r}
Questions already asked and answers: {state['qa']}

Only two things can be ambiguous: the kind of role and the location.
Never ask about skills, seniority, salary or experience.
Extract the role and location from the request. Do not invent either one.
Ask a question only if:
- the role is missing, or is a bare word like "engineer(s)" or "manager" with no field before it:
  you must then ask which kind, and never guess one
- the location is missing, or is a large state or country and the user has not said
  whether they mean all of it or one city
These are already clear, never ask to narrow them further:
- roles such as "Data Analyst", "Software Engineer", "Civil Engineer" or "Nurse"
- a well-known city, or an answer like "the whole state" or "anywhere in the country"
A clear answer settles that point: never ask about it again.
Only if an answer is vague ("not sure", "anything"), ask that point again.
When both role and location are clear, return an empty list of questions.""")
    update: dict = {"questions": check.questions}
    if not check.questions:
        update.update(role=check.role, location=check.location, country=check.country)
    return update


def ask_user(state: State):
    answers = interrupt(state["questions"])  # pauses here; resumes with a list of answers
    new = [{"question": q, "answer": a} for q, a in zip(state["questions"], answers)]
    return {"qa": state["qa"] + new}


def generate_search_plan(state: State):
    plan = ask_llm(SearchPlan, f"Plan a job postings search for a {state['role']} in {state['location']}.")
    return {"search_plan": plan.model_dump()}


def search_jobs(state: State):
    prompt = f"""Search job postings with the tool.
Plan: {state['search_plan']}
Country: {state['country']}
Use a title from the plan, unchanged, as `what`."""
    if state["attempts"]:
        prompt += f"""Only {len(state['postings'])} postings found so far. Broaden the search.
Searches already made: {state['searches']}
Try another title, or a wider location (empty `where` means the whole country)."""

    reply = llm.bind_tools([search_job_postings], tool_choice="any").invoke(prompt)

    jobs, searches = [], []
    for call in cast(AIMessage, reply).tool_calls:
        result = search_job_postings.invoke(call["args"])
        jobs += result["jobs"]
        searches.append({**call["args"], "found": len(result["jobs"]), "error": result["error"]})
    return {"search_results": jobs, "searches": state["searches"] + searches, "attempts": state["attempts"] + 1}


def collect_results(state: State):
    # Same id = same posting.
    unique = {job["id"]: job for job in state["postings"] + state["search_results"]}
    return {"postings": list(unique.values())}


def _annual_salary(job):
    values = [v for v in (job.get("salary_min"), job.get("salary_max")) if v]
    if not values or job.get("salary_is_predicted") == "1":
        return None
    pay = sum(values) / len(values)
    return pay * 2080 if pay < 500 else pay  # small numbers are hourly rates


def analyze_results(state: State):
    postings = state["postings"]

    skills = Counter()
    for start in range(0, len(postings), BATCH_SIZE):
        batch = postings[start : start + BATCH_SIZE]
        text = "\n".join(f"{i}. {job['title']}: {job.get('description', '')}" for i, job in enumerate(batch))
        result = ask_llm(BatchSkills, f"""List the skills each posting explicitly names.
Use one standard spelling (e.g. "PostgreSQL", not "Postgres"). Do not guess.

{text}""")
        for item in result.postings:
            skills.update(set(item.skills))  # once per posting

    salaries = sorted(filter(None, map(_annual_salary, postings)))
    salary = None
    if salaries:
        low, _, high = quantiles(salaries, n=4) if len(salaries) > 1 else salaries * 3
        salary = {"median": round(median(salaries)), "p25": round(low), "p75": round(high)}

    employers = Counter(job.get("company", {}).get("display_name", "Unknown") for job in postings)
    dates = sorted(job["created"][:10] for job in postings if job.get("created"))

    return {"analysis": {
        "postings": len(postings),
        "oldest": dates[0] if dates else None,
        "newest": dates[-1] if dates else None,
        "top_employers": employers.most_common(5),
        "top_skills": skills.most_common(10),
        "salary": salary,
        "salary_postings": len(salaries),
        "currency": CURRENCY[state["country"]],
    }}


def _confidence(count: int) -> Literal["High", "Medium", "Low"]:
    return "High" if count >= 50 else "Medium" if count >= 15 else "Low"


def validate_brief(state: State):
    data = state["analysis"]
    draft = ask_llm(BriefDraft, f"""Write a talent market brief for {state['role']} in {state['location']}.
Use only these numbers, never invent any: {data}
Salaries are per year. Skills come from short description snippets, so counts are a minimum.
`oldest` and `newest` are the dates postings were published.
postings_behind is the number of postings supporting that one finding (e.g. a skill's own count).
Outlook is about how hard it is to hire: Favourable = plenty of talent relative to demand,
Competitive = many employers chasing the same people, Hard to fill = scarce talent or high demand.
If there are few or no postings, say so plainly.""")

    salary = data["salary"]
    band = f"{data['currency']} {salary['p25']:,} - {salary['p75']:,} per year" if salary else "Not enough pay data"

    brief = MarketBrief(
        summary=draft.summary,
        insights=[
            Insight(
                text=f.text,
                postings_behind=min(f.postings_behind, data["postings"]),
                confidence=_confidence(min(f.postings_behind, data["postings"])),
            )
            for f in draft.findings
        ],
        recommendations=Recommendations(
            job_title=draft.suggested_title, salary_band=band, top_skills=draft.top_skills
        ),
        outlook=draft.outlook,
        outlook_reason=draft.outlook_reason,
        run_notes={
            "questions_and_answers": state["qa"],
            "postings_analysed": data["postings"],
            "postings_with_salary": data["salary_postings"],
            "searches": state["searches"],
            "assumptions": [
                "Mock data, not live Adzuna results",
                f"Currency assumed to be {data['currency']}; pay below 500 treated as hourly (x2080)",
                "Descriptions are snippets, so skill counts are a minimum",
                "Duplicates are removed by id only, so reposts with new ids are counted again",
            ],
        },
    )
    return {"brief": brief.model_dump()}


def generate_output(state: State):
    b, rec = state["brief"], state["brief"]["recommendations"]
    lines = [
        f"# Market brief: {state['role']}, {state['location']}",
        "", b["summary"],
        "", "## Insights",
        *[f"- [{i['confidence']}] {i['text']} ({i['postings_behind']} postings)" for i in b["insights"]],
        "", "## Recommendations",
        f"- Job title: {rec['job_title']}",
        f"- Salary band: {rec['salary_band']}",
        f"- Top skills: {', '.join(rec['top_skills'])}",
        "", "## Hiring outlook",
        f"**{b['outlook']}**: {b['outlook_reason']}",
        "", "## Run notes",
        *[f"- {key}: {value}" for key, value in b["run_notes"].items()],
    ]
    return {"markdown": "\n".join(lines)}
