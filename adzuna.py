"""The real Adzuna search. Same inputs and output as the mock in mock_adzuna.py."""

import os

import requests

from mock_adzuna import AdzunaError

URL = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"


def search_jobs(what, where="", country="in", page=1, results_per_page=50, max_days_old=0, distance=30):
    params = {
        "app_id": os.environ["ADZUNA_APP_ID"],
        "app_key": os.environ["ADZUNA_APP_KEY"],
        "title_only": what,  # match the job title, not any word in the description
        "results_per_page": results_per_page,
    }
    if max_days_old:
        params["max_days_old"] = max_days_old
    if where:  # empty means the whole country
        params["where"] = where
        params["distance"] = distance  # km around the place; Adzuna's default is only 5

    # `from None` hides the original error, because its text contains the URL with our keys.
    try:
        response = requests.get(URL.format(country=country, page=page), params=params, timeout=20)
    except requests.RequestException:
        raise TimeoutError("Adzuna could not be reached") from None

    if response.status_code != 200:
        raise AdzunaError(response.status_code)

    try:
        data = response.json()
        return {"count": data["count"], "results": data["results"]}
    except (ValueError, KeyError):
        raise AdzunaError(502) from None  # an answer we cannot read
