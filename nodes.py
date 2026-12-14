"""One function per graph node. The LLM reads and writes text; code does the maths."""

import json
import os
import re
from collections import Counter  # counts how often each item appears
from statistics import median, quantiles
from typing import Any

from dotenv import load_dotenv
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.store.base import BaseStore
from langgraph.types import interrupt

from schemas import (BatchSkills, BriefDraft, Demand, Insight, MarketBrief, PlanChange,
                     Recommendations, RequestCheck, SearchPlan, SkillBatch, State)
from tools import search_job_postings, using_mock

load_dotenv()
llm = ChatOpenAI(model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"), temperature=0, max_retries=2)
# Used only when the main model fails.
backup_llm = ChatOpenAI(model=os.getenv("FALLBACK_MODEL", "gpt-4o"), temperature=0, max_retries=2)

BATCH_SIZE = 50
DEFAULT_DAYS = 90  # date range, unless the user names one
DEFAULT_TARGET = 100  # postings to aim for; with fewer, the search is widened (at most twice)
MAX_DAYS = 3650
MAX_TARGET = 900  # the most that three search rounds are likely to reach
RADIUS = 30  # km around a place in the first round
WIDER_RADIUS = 100  # km in the second round; the third searches the whole country
# An amount followed by its period, e.g. "50,000 per month" or "25k a month"
PAY_PERIOD = re.compile(r"(\d+(?:,\d+)*(?:\.\d+)?)\s*(k)?\s*(?:/-)?\s*"
                        r"(per hour|an hour|/ ?hour|/ ?hr|per day|a day|/ ?day|per month|a month|/ ?month|monthly|p\.m\.)",
                        re.IGNORECASE)
APPROVE_WORDS = ["", "yes", "y", "ok", "approve"]
FEW_POSTINGS = 15  # below this the data is too thin to trust
VAGUE_ROLES = ["engineer", "developer", "manager", "analyst", "consultant", "designer"]
# What is clear and what needs a question. Used for the first request and for plan changes.
CLEAR_RULES = """Ask a question only if:
- the role is missing, or is a bare word like "engineer(s)", "developer" or "manager" with no
  field before it: you must then ask which kind, and never guess one
  (a seniority or remote word is not a field: "senior engineer" still needs the kind)
- the location is missing, or is a large state or country and the user has not said
  whether they mean all of it or one city, e.g. for "Texas" or "Karnataka" ask
  "All of Texas, or one city?"
These are already clear, never ask to narrow them further:
- roles such as "Data Analyst", "Software Engineer", "Civil Engineer" or "Nurse"
- a well-known city, or an answer like "the whole state" or "anywhere in the country"
"""
CURRENCY = {
    "at": "EUR", "au": "AUD", "be": "EUR", "br": "BRL", "ca": "CAD", "ch": "CHF", "de": "EUR",
    "es": "EUR", "fr": "EUR", "gb": "GBP", "in": "INR", "it": "EUR", "mx": "MXN", "nl": "EUR",
    "nz": "NZD", "pl": "PLN", "sg": "SGD", "us": "USD", "za": "ZAR",
}
# How much of each currency one US dollar buys. Fixed, approximate rates.
PER_USD = {
    "USD": 1, "AUD": 1.50, "BRL": 5.4, "CAD": 1.38, "CHF": 0.80, "EUR": 0.86, "GBP": 0.75,
    "INR": 90, "MXN": 18, "NZD": 1.70, "PLN": 3.7, "SGD": 1.30, "ZAR": 17.5,
}


def ask_llm(schema, prompt) -> Any:
    """Ask the LLM, and get the answer back as a `schema` object."""
    model = llm.with_structured_output(schema)
    model = model.with_retry(stop_after_attempt=2)  # try again if the answer is malformed
    backup = backup_llm.with_structured_output(schema)
    model = model.with_fallbacks([backup])  # still failing: ask the backup model
    return model.invoke(prompt)


def check_input(state: State, config: RunnableConfig, *, store: BaseStore):
    check = ask_llm(RequestCheck, f"""You check a hiring request before a job market search.
Request: {state['request']!r}
Questions already asked and answers: {state['qa']}

First apply the answers to the request, in order. An answer overrides the request: if the user
was asked for another location and replied with one, that reply is now THE location and country,
and the location written in the request no longer counts.

Only two things can be ambiguous: the kind of role and the location.
Never ask about skills, seniority, salary, experience, remote work, dates or number of postings.
Seniority, work mode (remote or on-site), currency, date range and target number of postings are
optional: fill them only if the user stated them, and never ask about them.
Extract the role and location from the request. Do not invent either one.
{CLEAR_RULES}A clear answer settles that point: never ask about it again.
Only if an answer is vague ("not sure", "anything"), ask that point again.
When both role and location are clear, return an empty list of questions.""")

    # Only when a place was named: without one, the country is just a guess and we ask.
    if check.country == "unsupported" and check.location:  # no job data there
        question = f"There is no job data for {check.location}. Which other location should I search?"
        return {"questions": [question], "country": "unsupported"}

    if check.questions:  # unclear: just ask
        return {"questions": check.questions}
    question = vague_role_question(check.role)
    if question:
        return {"questions": [question]}

    currency = remember_currency(config, store, check.currency)

    return {  # clear: save what we understood
        "questions": [],
        "role": check.role,
        "location": check.location,
        "country": check.country,
        "currency": currency,
        "seniority": check.seniority,
        "work_mode": check.work_mode,
        "max_days_old": setting(check.max_days_old, DEFAULT_DAYS, MAX_DAYS),
        "target_postings": setting(check.target_postings, DEFAULT_TARGET, MAX_TARGET),
    }


def setting(value, default, highest):
    """The user's number, or the default if they gave none, never above the limit."""
    if value <= 0:
        return default
    return min(value, highest)


def vague_role_question(role):
    """A code check, because the LLM sometimes accepts a bare role and guesses the kind."""
    word = role.strip().lower().rstrip("s")  # "developers" -> "developer"
    if word in VAGUE_ROLES:
        return f"Which kind of {word} do you mean?"
    return ""


def remember_currency(config, store, currency):
    """Long-term memory: save the currency if one was named, else return the saved one."""
    user_id = config.get("configurable", {}).get("user_id", "default")
    namespace = ("preferences", user_id)
    if currency:  # named now: save it
        store.put(namespace, "currency", {"value": currency})
        return currency
    saved = store.get(namespace, "currency")
    return saved.value["value"] if saved else ""


def ask_user(state: State):
    reply = interrupt(state["questions"])  # show questions, wait for the reply
    turn = {"asked": state["questions"], "reply": reply}
    return {"qa": state["qa"] + [turn]}  # keep earlier turns too


def stop(state: State):
    """End without a brief, and say why."""
    if state.get("country") == "unsupported":
        message = "There is no job data for that country, so no brief was written. "
        message += "Supported country codes: " + ", ".join(CURRENCY) + "."
    else:
        message = "The request is still unclear after several questions, so no brief was written. "
        message += "Please start again with a specific role and location."
    return {"brief": {}, "markdown": message}


def optional_details(state: State):
    """Seniority and work mode as text, e.g. "senior, remote". Empty if neither was given."""
    details = [state.get("seniority", ""), state.get("work_mode", "")]
    return ", ".join(detail for detail in details if detail)


def date_range(days):
    return "any time" if days >= MAX_DAYS else f"in the last {days} days"


def search_steps(plan):
    """What each round searches, as (titles, where, distance in km). The first round uses the
    main title only. Later rounds add the extra titles, then widen the area."""
    titles, where = plan["titles"], plan["where"]
    steps = [(titles[:1], where, RADIUS)]
    for extra in [titles[1:2], titles[2:]]:
        if extra:
            steps.append((extra, where, RADIUS))
    if where:  # an empty `where` is already the whole country
        steps.append((titles, where, WIDER_RADIUS))
        steps.append((titles, "", RADIUS))
    return steps


def widening_note(plan):
    """How the search would widen, told to the user before they approve."""
    later = []
    for titles, where, distance in search_steps(plan)[1:3]:  # at most two more rounds
        if where and distance == RADIUS:
            later.append(f"add {', '.join(titles)}")
        elif where:
            later.append(f"search {distance} km around {where}")
        elif plan["where"]:
            later.append("search the whole country")
        else:
            later.append(f"add {', '.join(titles)}")
    if not later:
        return "there is nothing wider to try, so the search stops."
    return ", then ".join(later) + ". The figures then cover more than you asked for."


def generate_search_plan(state: State):
    plan = ask_llm(SearchPlan, f"Plan a job postings search for a {state['role']} in {state['location']} (country code {state['country']}).")
    return {"search_plan": plan.model_dump()}


def review_plan(state: State, config: RunnableConfig, *, store: BaseStore):
    plan = state["search_plan"]
    message = [
        "Search plan:",
        f"  Job title: {plan['titles'][0]}",
        f"  Extra titles, used only to widen: {', '.join(plan['titles'][1:]) or 'none'}",
        f"  Location: {plan['where'] or 'whole country'} ({plan['country']})",
        f"  Salaries in: {state['currency'] or CURRENCY[plan['country']]}",
        f"  Posted: {date_range(state['max_days_old'])}",
        f"  Target: at least {state['target_postings']} postings",
        f"  With fewer, the search is widened: {widening_note(plan)}",
        "Type 'yes' to approve, or describe what to change.",
    ]
    if optional_details(state):
        message.insert(-2, f"  Asked for: {optional_details(state)} (Adzuna cannot filter by this)")
    if state.get("plan_note"):  # why the last change was not made
        message.insert(0, state["plan_note"])
    reply = interrupt(message)  # second pause: nothing is fetched until approved

    if reply.strip().lower() in APPROVE_WORDS:  # obvious yes: no need to ask the LLM
        return {"plan_approved": True}

    current = dict(plan, currency=state["currency"], seniority=state["seniority"], work_mode=state["work_mode"],
                   max_days_old=state["max_days_old"], target_postings=state["target_postings"])
    change = ask_llm(PlanChange, f"""The user was shown this job search plan and asked to approve or change it.
Plan: {json.dumps(current)}
Question you asked about their last reply: {state.get('plan_note') or 'none'}
User's reply: {reply!r}

If the reply accepts the plan (e.g. "yes go ahead", "looks good"), set approved to true.
A reply that describes what they want (e.g. "the whole state", "just Austin") is a change, not a yes.
`country` is always the country of `where`: whenever `where` changes, set `country` to match it.
In `titles`, the first is the job title that is searched; the others are only used to widen.
If it asks for any change, even together with a yes ("yes but in Pune"), set approved to false,
make that change and copy every other value from the plan unchanged. A change can be to the job
titles, location, salary currency, seniority, work mode, date range (`max_days_old`, in days)
or target number of postings (`target_postings`).
About `titles`: copy them exactly unless the reply is about the job title or role.
- "add X": keep every current title and add X at the end
- "only X": just X
- a different role ("change role to X"): X and its own variants replace the old titles
If it is a refusal or unsure ("no", "hmm"), set approved to false and copy the whole plan,
including its country, unchanged.
Never put a place under the wrong country: use "unsupported" for a country that is not allowed.

If the new role or location is too vague, put a question in `question`, using these rules.
For example "change location to Texas" or "move to California" needs "All of Texas, or one city?".
{CLEAR_RULES}""")

    titles = list(dict.fromkeys(change.titles))  # drop repeated titles, keep the order
    days = setting(change.max_days_old, DEFAULT_DAYS, MAX_DAYS)
    target = setting(change.target_postings, DEFAULT_TARGET, MAX_TARGET)
    new_plan = {"titles": titles, "where": change.where, "country": change.country,
                "currency": change.currency, "seniority": change.seniority, "work_mode": change.work_mode,
                "max_days_old": days, "target_postings": target}
    # Approve only if nothing changed, so a change can never start a search unseen.
    if change.approved and new_plan == current:
        return {"plan_approved": True}

    # A change we cannot apply: keep the old plan and say why.
    if change.country == "unsupported":
        note = f"There is no job data for {change.where or 'that country'}, so the plan is unchanged."
        return {"plan_approved": False, "plan_note": note}
    question = vague_role_question(titles[0]) or change.question
    if question:  # keep the old plan; the note also tells the LLM what the next reply answers
        return {"plan_approved": False, "plan_note": f"About your change {reply!r}: {question}"}

    return {  # not approved yet: the changed plan is shown again
        "plan_approved": False,
        "plan_note": "",
        "search_plan": {"titles": titles, "where": change.where, "country": change.country},
        "role": titles[0],  # keep the brief in line with the new plan
        "location": change.where or "the whole country",
        "country": change.country,
        "currency": remember_currency(config, store, change.currency),
        "seniority": change.seniority,
        "work_mode": change.work_mode,
        "max_days_old": days,
        "target_postings": target,
    }


def ask_for_searches(prompt, titles, where, country):
    """The model calls the search tool. Code keeps the calls to this round's titles and area,
    and adds any title the model skipped, so every run searches the same things."""
    asked = []
    for model in [llm, backup_llm]:
        try:
            # tool_choice="any" means the LLM must call the tool.
            reply: Any = model.bind_tools([search_job_postings], tool_choice="any").invoke(prompt)
        except Exception:
            continue  # this model failed, try the next one
        asked = [str(call["args"].get("what", "")).lower() for call in reply.tool_calls]
        if asked:
            break

    allowed = {title.lower(): title for title in titles}
    chosen = [allowed[what] for what in asked if what in allowed]  # the model's order first
    ordered = dict.fromkeys(chosen + titles)  # then the skipped ones, without repeats
    return [{"what": title, "where": where, "country": country} for title in ordered]


def search_jobs(state: State):
    titles, where, distance = search_steps(state["search_plan"])[state["attempts"]]
    prompt = f"""Search job postings with the tool, once for each of these job titles: {titles}
Use each title unchanged as `what`, `where` = {where!r} and country = {state['country']!r}."""

    jobs = []
    searches = state["searches"]
    # The LLM only says which searches it wants. We run them here.
    for arguments in ask_for_searches(prompt, titles, where, state["country"]):
        # The date range and distance come from the plan and the round, not from the LLM.
        result = search_job_postings.invoke(
            dict(arguments, max_days_old=state["max_days_old"], distance=distance))
        jobs = jobs + result["jobs"]

        record = {
            "what": arguments["what"],
            "where": arguments["where"],
            "country": arguments["country"],
            "distance_km": distance if arguments["where"] else None,
            "found": len(result["jobs"]),
            "total": result["total"],
            "error": result["error"],
        }
        searches = searches + [record]

    return {"search_results": jobs, "searches": searches, "attempts": state["attempts"] + 1}


def collect_results(state: State):
    # A dictionary keeps one value per key, so the same id is stored only once.
    jobs_by_id = {}
    for job in state["postings"] + state["search_results"]:
        jobs_by_id[job["id"]] = job
    return {"postings": list(jobs_by_id.values())}


def times_per_year(job):
    """How often the ad says its pay is paid, or None. The amount in the text must be the job's
    own salary figure, so "monthly targets" or a monthly bonus change nothing."""
    figures = {round(value) for value in (job.get("salary_min"), job.get("salary_max")) if value}
    for amount, thousand, period in PAY_PERIOD.findall(job.get("description", "")):
        value = float(amount.replace(",", "")) * (1000 if thousand else 1)
        if round(value) in figures:
            if "hour" in period.lower() or "hr" in period.lower():
                return 2080
            if "day" in period.lower():
                return 260
            return 12
    return None


def yearly_salary(job):
    """One yearly figure for a job, or None if it has no usable pay."""
    if job.get("salary_is_predicted") == "1":  # Adzuna's guess, not the employer's figure
        return None

    low = job.get("salary_min")
    high = job.get("salary_max")
    if low and high:
        pay = (low + high) / 2
    elif low:
        pay = low
    elif high:
        pay = high
    else:
        return None

    times = times_per_year(job)
    if times:  # the ad says what period the figure is for
        return pay * times
    if pay < 500:  # a number this small is an hourly rate
        pay = pay * 2080  # working hours in a year
    return pay


def extract_skills(state: SkillBatch):
    """Ask the LLM for the skills in one batch. Batches run in parallel."""
    lines = []
    for number, job in enumerate(state["batch"]):
        lines.append(f"{number}. {job['title']}: {job.get('description', '')}")
    text = "\n".join(lines)

    result = ask_llm(BatchSkills, f"""List the skills each posting explicitly names.
Do not guess.

Write every skill under its official name, NOT as the posting spells it. The same skill must have
exactly the same text in every posting, because identical text is counted together.
- Join or split words the way the maker does: "Power-BI" and "PowerBI" are "Power BI",
  "Git Hub" is "GitHub".
- Expand nicknames: "JS" is "JavaScript", "Postgres" is "PostgreSQL", "K8s" is "Kubernetes".
- Abbreviations that are the usual name stay short: "AWS" (also for "Amazon Web Services"),
  "SQL", "SEO", "CRM".
- A stray space inside one product name is a typo: "Auto CAD" is "AutoCAD".
- Never leave a skill out because it is written in a short or unusual way.

{text}""")
    return {"skill_results": [posting.skills for posting in result.postings]}


def remove_outliers(salaries):
    """Drop figures 5 times above or below the middle one, such as monthly pay among yearly."""
    if len(salaries) < 5:  # too few to know what is normal
        return salaries
    middle = median(salaries)
    return [pay for pay in salaries if middle / 5 <= pay <= middle * 5]


def salary_summary(salaries):
    """Median and the middle 50% (25th to 75th percentile)."""
    if not salaries:
        return None

    if len(salaries) == 1:
        low = salaries[0]
        high = salaries[0]
    else:
        # "inclusive" keeps the answers between the lowest and highest salary
        quarters = quantiles(salaries, n=4, method="inclusive")  # 25th, 50th, 75th percentile
        low = quarters[0]
        high = quarters[2]

    return {"median": round(median(salaries)), "p25": round(low), "p75": round(high)}


def analyze_results(state: State):
    postings = state["postings"]

    skill_counts = Counter()
    for skills in state["skill_results"]:
        skill_counts.update(set(skills))  # set: count once per posting

    salaries = []
    converted = 0  # figures the ad itself gave per month, day or hour
    employers = Counter()
    dates = []
    for job in postings:
        pay = yearly_salary(job)
        if pay is not None:
            salaries.append(pay)
            if times_per_year(job):
                converted += 1

        company = job.get("company", {})
        employers[company.get("display_name", "Unknown")] += 1

        if job.get("created"):
            dates.append(job["created"][:10])  # first 10 characters: YYYY-MM-DD
    dates.sort()

    plausible = remove_outliers(salaries)

    # Postings pay in the country's own currency. Convert if the user wants another.
    local_currency = CURRENCY[state["country"]]
    currency = state["currency"] or local_currency
    rate = PER_USD[currency] / PER_USD[local_currency]
    plausible = [pay * rate for pay in plausible]

    oldest = None
    newest = None
    if dates:
        oldest = dates[0]
        newest = dates[-1]

    analysis = {
        "postings": len(postings),
        "oldest": oldest,
        "newest": newest,
        "top_employers": employers.most_common(5),
        "top_skills": skill_counts.most_common(10),
        "salary": salary_summary(plausible),
        "salary_postings": len(plausible),
        "pay_disclosed": len(salaries),  # includes the implausible ones
        "salary_dropped": len(salaries) - len(plausible),
        "currency": currency,
        "local_currency": local_currency,
        "pay_converted": converted,
    }
    return {"analysis": analysis}


def confidence_tag(count):
    if count >= 50:
        return "High"
    if count >= 15:
        return "Medium"
    return "Low"


def build_warnings(state: State):
    """Problems with the data that the reader must know about."""
    warnings = []

    failed = [search for search in state["searches"] if search["error"]]
    if failed:
        warnings.append(f"{len(failed)} of {len(state['searches'])} searches failed: {failed[0]['error']}")

    count = state["analysis"]["postings"]
    if count < FEW_POSTINGS:
        warnings.append(f"Only {count} postings found after {state['attempts']} search rounds. Treat this as directional only.")
    elif count < state["target_postings"]:
        warning = f"Only {count} postings found, short of the {state['target_postings']} aimed for"
        if state["attempts"] > 1:
            warning += f", even after {state['attempts']} search rounds"
        warnings.append(warning + ".")

    for search in state["searches"]:
        if search["total"] > search["found"]:
            warning = f"'{search['what']}' matched {search['total']} postings but only {search['found']} were fetched."
            if warning not in warnings:  # the same search can run in several rounds
                warnings.append(warning)

    main_title = state["search_plan"]["titles"][0]
    extras = [s["what"] for s in state["searches"] if s["what"] != main_title and s["found"]]
    if extras:
        warnings.append(f"Widened with other titles ({', '.join(dict.fromkeys(extras))}), "
                        "so the figures include those roles.")

    place = state["search_plan"]["where"]
    if place and any(not search["where"] for search in state["searches"]):
        warnings.append(f"The search was widened to the whole country, so the figures are not only for {place}.")
    elif any(search.get("distance_km") == WIDER_RADIUS for search in state["searches"]):
        warnings.append(f"The search was widened to {WIDER_RADIUS} km around {place}.")

    dropped = state["analysis"]["salary_dropped"]
    if dropped:
        warnings.append(f"Ignored {dropped} implausible pay figure(s).")

    return warnings


def build_run_notes(state: State):
    data = state["analysis"]

    currency_note = f"Salaries are in {data['currency']}"
    if data["currency"] != data["local_currency"]:
        local = data["local_currency"]
        currency_note += f", converted from {local} at fixed approximate rates"
        rate = PER_USD[data["currency"]] / PER_USD[local]
        currency_note += f" (1 {local} = {rate:.4g} {data['currency']})"

    source = "Mock data, not live Adzuna results"
    if not using_mock():  # Adzuna's terms require this credit
        source = "Job data from The Adzuna API (https://www.adzuna.co.uk/)"

    assumptions = [
        source,
        f"Date range: {date_range(state['max_days_old'])}; target {state['target_postings']} postings",
        currency_note,
        f"{data['pay_converted']} pay figure(s) converted to yearly because the ad states a period; "
        "otherwise pay below 500 is treated as hourly (x2080) and the rest as yearly",
        "Descriptions are snippets, so skill counts are a minimum",
        "Duplicates are removed by id only, so reposts with new ids are counted again",
    ]
    if optional_details(state):
        assumptions.append(f"Asked for {optional_details(state)}, but postings are not filtered by it")

    return {
        "questions_and_answers": state["qa"],
        "postings_analysed": data["postings"],
        "postings_with_salary": data["salary_postings"],
        "searches": state["searches"],
        "assumptions": assumptions,
    }


def build_demand(data):
    share = "no postings"
    if data["postings"]:
        percent = round(100 * data["pay_disclosed"] / data["postings"])
        share = f"{data['pay_disclosed']} of {data['postings']} postings ({percent}%)"

    employers = [f"{name} ({count})" for name, count in data["top_employers"]]
    return Demand(postings=data["postings"], oldest=data["oldest"], newest=data["newest"],
                  top_employers=employers, pay_disclosed=share)


def empty_brief(state: State):
    """No postings: write the brief ourselves, so the LLM cannot fill the gap with guesses."""
    brief = MarketBrief(
        summary=f"No postings were found for {state['role']} in {state['location']}. Try another title or a wider location.",
        demand=build_demand(state["analysis"]),
        insights=[],
        recommendations=Recommendations(job_title=state["role"], salary_band="Not enough pay data", top_skills=[]),
        outlook="Hard to fill",
        outlook_reason="No matching postings, so this rests on no evidence; check the title and location first",
        warnings=build_warnings(state),
        run_notes=build_run_notes(state),
    )
    return brief.model_dump()


def numbers_in(text):
    """Every number written in a text, e.g. "1,450,000" -> 1450000.0. Digits inside words are skipped."""
    found = re.findall(r"(?<![A-Za-z0-9])\d+(?:,\d+)*(?:\.\d+)?", text)
    return {float(number.replace(",", "")) for number in found}


def allowed_numbers(state, data):
    """The numbers the LLM may quote: the ones in our data, and their percentages."""
    allowed = numbers_in(json.dumps(data))
    allowed |= {state["target_postings"], state["max_days_old"], state["attempts"]}
    counts = [count for _, count in data["top_skills"] + data["top_employers"]]
    counts += [data["salary_postings"], data["pay_disclosed"]]
    allowed |= {round(100 * count / data["postings"]) for count in counts}
    return allowed


def wrong_numbers(text, allowed):
    """Numbers in the text that are not in the data."""
    text = re.sub(r"\b(25|50|75)(th|%)", "", text)  # "25th to 75th percentile", "middle 50%"
    return sorted(numbers_in(text) - allowed)


def postings_behind(finding, data):
    """How many postings support a finding, taken from our own counts."""
    if finding.about == "demand":
        return data["postings"]
    if finding.about == "salary":
        return data["salary_postings"]

    counted = data["top_skills"] if finding.about == "skills" else data["top_employers"]
    named = []  # counts of the skills or employers the sentence names
    for name, count in counted:
        if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", finding.text, re.IGNORECASE):
            named.append(count)
    return min(named, default=0)  # the weakest one; 0 if none of them is something we counted


def write_draft(state, data, prompt):
    """Ask for the brief's text. If it quotes numbers we do not have, ask once more."""
    allowed = allowed_numbers(state, data)
    draft = ask_llm(BriefDraft, prompt)
    texts = [draft.summary, draft.outlook_reason] + [finding.text for finding in draft.findings]
    wrong = wrong_numbers(" ".join(texts), allowed)
    if wrong:
        draft = ask_llm(BriefDraft, prompt + f"""
Your last answer used numbers that are not in the data: {wrong}. Use only numbers from the data,
or write the sentence without a number.""")
    return draft, allowed


def validate_brief(state: State):
    data = state["analysis"]
    if data["postings"] == 0:
        if any(search["error"] for search in state["searches"]):  # nothing was measured: no brief
            message = "Job data could not be fetched, so no brief was written. Please try again later."
            return {"brief": {}, "markdown": message}
        return {"brief": empty_brief(state)}

    draft, allowed = write_draft(state, data, f"""Write a talent market brief for {state['role']} in {state['location']}.
Use only these numbers, never invent any: {data}
Salaries are per year. Skills come from short description snippets, so counts are a minimum.
`oldest` and `newest` are the dates postings were published.
Write numbers exactly as given, never rounded or shortened (no "1.4 million" or "lakh").
Do not add numbers together or work out new ones.
Outlook is about how hard it is to hire: Favourable = plenty of talent relative to demand,
Competitive = many employers chasing the same people, Hard to fill = scarce talent or high demand.
If there are few or no postings, say so plainly.
The user asked for: {optional_details(state) or "no particular seniority or work mode"}.
The postings are NOT filtered by that, so never claim the numbers are specific to it.""")

    # The salary band comes from our numbers, not from the LLM.
    salary = data["salary"]
    if salary:
        band = f"{data['currency']} {salary['p25']:,} - {salary['p75']:,} per year"
        band += f" (median {salary['median']:,}, from {data['salary_postings']} of {data['postings']} postings)"
    else:
        band = "Not enough pay data"

    # Anything still quoting a number we do not have is left out.
    removed = 0
    insights = []
    for finding in draft.findings:
        if wrong_numbers(finding.text, allowed):
            removed += 1
            continue
        count = postings_behind(finding, data)
        insight = Insight(text=finding.text, postings_behind=count, confidence=confidence_tag(count))
        insights.append(insight)

    summary = draft.summary
    if wrong_numbers(summary, allowed):
        removed += 1
        summary = f"{data['postings']} postings were analysed for {state['role']} in {state['location']}."
    outlook_reason = draft.outlook_reason
    if wrong_numbers(outlook_reason, allowed):
        removed += 1
        outlook_reason = "See the demand and pay figures above"

    warnings = build_warnings(state)
    if removed:
        warnings.append(f"Replaced or removed {removed} statement(s) whose numbers did not match the data.")

    # Skills also come from our own counts, so each one can be traced to postings.
    top_skills = [f"{skill} ({count} of {data['postings']})" for skill, count in data["top_skills"][:5]]

    recommendations = Recommendations(
        job_title=draft.suggested_title,
        salary_band=band,
        top_skills=top_skills,
    )

    # Pydantic checks every field here, and raises an error if one is wrong.
    brief = MarketBrief(
        summary=summary,
        demand=build_demand(data),
        insights=insights,
        recommendations=recommendations,
        outlook=draft.outlook,
        outlook_reason=outlook_reason,
        warnings=warnings,
        run_notes=build_run_notes(state),
    )
    return {"brief": brief.model_dump()}  # model_dump: object -> dictionary


def generate_output(state: State):
    brief = state["brief"]
    if not brief:  # no brief was written; `markdown` already says why
        return {}
    advice = brief["recommendations"]
    skills = ", ".join(advice["top_skills"])

    lines = []
    lines.append(f"# Market brief: {state['role']}, {state['location']}")
    lines.append("")
    lines.append(brief["summary"])

    if brief["warnings"]:
        lines.append("")
        lines.append("## Warnings")
        for warning in brief["warnings"]:
            lines.append(f"- {warning}")

    demand = brief["demand"]
    lines.append("")
    lines.append("## Demand")
    lines.append(f"- Postings: {demand['postings']}")
    if demand["postings"]:
        lines.append(f"- Posted between: {demand['oldest']} and {demand['newest']}")
        lines.append(f"- Top employers: {', '.join(demand['top_employers'])}")
        lines.append(f"- Postings that state pay: {demand['pay_disclosed']}")

    lines.append("")
    lines.append("## Insights")
    if not brief["insights"]:
        lines.append("- None.")
    for insight in brief["insights"]:
        lines.append(f"- [{insight['confidence']}] {insight['text']} ({insight['postings_behind']} postings)")

    lines.append("")
    lines.append("## Recommendations")
    lines.append(f"- Job title: {advice['job_title']}")
    lines.append(f"- Salary band: {advice['salary_band']}")
    lines.append(f"- Top skills: {skills or 'none found'}")

    lines.append("")
    lines.append("## Hiring outlook")
    lines.append(f"**{brief['outlook']}**: {brief['outlook_reason']}")

    lines.append("")
    lines.append("## Run notes")
    for key, value in brief["run_notes"].items():
        lines.append(f"- {key}: {value}")

    return {"markdown": "\n".join(lines)}
