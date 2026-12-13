"""The jobs search exposed to the LLM. Uses the mock, so no Adzuna calls."""

from langchain_core.tools import tool

from mock_adzuna import AdzunaError, search_jobs

MAX_PAGES = 6  # 50 jobs per page


@tool
def search_job_postings(what: str, where: str, country: str) -> dict:
    """Search job postings. `what` is a plain job title such as "Data Analyst", `where` a city or state
    (empty string searches the whole country), `country` a two-letter code."""
    jobs = []
    try:
        for page in range(1, MAX_PAGES + 1):
            try:
                data = search_jobs(what, where, country, page)
            except AdzunaError as error:
                if error.status != 429:
                    raise
                data = search_jobs(what, where, country, page)  # retry once
            jobs += data["results"]
            if len(jobs) >= data["count"] or not data["results"]:
                break
    except (AdzunaError, TimeoutError) as error:
        return {"jobs": jobs, "error": str(error)}
    return {"jobs": jobs, "error": None}
