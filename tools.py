"""The jobs search exposed to the LLM. It calls the real Adzuna API, or the mock for testing."""

import os
import time

from langchain_core.tools import tool

import adzuna
import mock_adzuna
from mock_adzuna import AdzunaError

MAX_PAGES = 6  # 50 jobs per page
MAX_TRIES = 3  # per page


def using_mock():
    """The mock is used when USE_MOCK=true, or when there are no Adzuna keys."""
    has_keys = os.getenv("ADZUNA_APP_ID") and os.getenv("ADZUNA_APP_KEY")
    return os.getenv("USE_MOCK", "").lower() == "true" or not has_keys


def fetch_page(what, where, country, page, max_days_old, distance):
    """One page of results. Rate limits, timeouts and server errors are tried again."""
    search_jobs = mock_adzuna.search_jobs if using_mock() else adzuna.search_jobs
    for attempt in range(1, MAX_TRIES):
        try:
            return search_jobs(what, where, country, page, max_days_old=max_days_old, distance=distance)
        except TimeoutError:
            pass
        except AdzunaError as error:
            if error.status != 429 and error.status < 500:
                raise  # for example a wrong key: trying again will not help
        time.sleep(attempt)  # wait 1 second, then 2
    return search_jobs(what, where, country, page, max_days_old=max_days_old, distance=distance)  # last try


@tool
def search_job_postings(what: str, where: str, country: str, max_days_old: int = 0,
                        distance: int = 30) -> dict:
    """Search job postings. `what` is a plain job title such as "Data Analyst", `where` a city or state
    (empty string searches the whole country), `country` a two-letter code, `max_days_old` the date
    range in days (0 for any age), `distance` the radius in km around `where`."""
    jobs = []
    total = 0  # how many postings matched, even if we fetch fewer
    try:
        for page in range(1, MAX_PAGES + 1):
            data = fetch_page(what, where, country, page, max_days_old, distance)
            jobs = jobs + data["results"]
            total = data["count"]

            no_more_pages = len(jobs) >= data["count"] or not data["results"]
            if no_more_pages:
                break
    except (AdzunaError, TimeoutError) as error:
        return {"jobs": jobs, "total": total, "error": str(error)}  # report it, do not crash
    return {"jobs": jobs, "total": total, "error": None}
