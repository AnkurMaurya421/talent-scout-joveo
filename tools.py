"""The jobs search exposed to the LLM. Uses the mock, so no Adzuna calls."""

from langchain_core.tools import tool

from mock_adzuna import AdzunaError, search_jobs

MAX_PAGES = 6  # 50 jobs per page


def fetch_page(what, where, country, page):
    """One page of results. If we hit the rate limit (429), try once more."""
    try:
        return search_jobs(what, where, country, page)
    except AdzunaError as error:
        if error.status == 429:
            return search_jobs(what, where, country, page)
        raise  # any other error


@tool
def search_job_postings(what: str, where: str, country: str) -> dict:
    """Search job postings. `what` is a plain job title such as "Data Analyst", `where` a city or state
    (empty string searches the whole country), `country` a two-letter code."""
    jobs = []
    try:
        for page in range(1, MAX_PAGES + 1):
            data = fetch_page(what, where, country, page)
            jobs = jobs + data["results"]

            no_more_pages = len(jobs) >= data["count"] or not data["results"]
            if no_more_pages:
                break
    except (AdzunaError, TimeoutError) as error:
        return {"jobs": jobs, "error": str(error)}  # report it, do not crash
    return {"jobs": jobs, "error": None}
