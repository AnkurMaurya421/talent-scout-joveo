"""The jobs search exposed to the LLM. Uses the mock, so no Adzuna calls."""

import time

from langchain_core.tools import tool

from mock_adzuna import AdzunaError, search_jobs

MAX_PAGES = 6  # 50 jobs per page
MAX_TRIES = 3  # per page


def fetch_page(what, where, country, page):
    """One page of results. Rate limits, timeouts and server errors are tried again."""
    for attempt in range(1, MAX_TRIES):
        try:
            return search_jobs(what, where, country, page)
        except TimeoutError:
            pass
        except AdzunaError as error:
            if error.status != 429 and error.status < 500:
                raise  # for example a wrong key: trying again will not help
        time.sleep(attempt)  # wait 1 second, then 2
    return search_jobs(what, where, country, page)  # last try: let any error through


@tool
def search_job_postings(what: str, where: str, country: str) -> dict:
    """Search job postings. `what` is a plain job title such as "Data Analyst", `where` a city or state
    (empty string searches the whole country), `country` a two-letter code."""
    jobs = []
    total = 0  # how many postings matched, even if we fetch fewer
    try:
        for page in range(1, MAX_PAGES + 1):
            data = fetch_page(what, where, country, page)
            jobs = jobs + data["results"]
            total = data["count"]

            no_more_pages = len(jobs) >= data["count"] or not data["results"]
            if no_more_pages:
                break
    except (AdzunaError, TimeoutError) as error:
        return {"jobs": jobs, "total": total, "error": str(error)}  # report it, do not crash
    return {"jobs": jobs, "total": total, "error": None}
