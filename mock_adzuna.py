"""Fake Adzuna search for testing. Same response shape as the real API, no network.

Only "data analyst" returns real data. Everything else is made up.
"""

import json
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "adzuna_response.json"
_rate_limited = set()  # searches that have already failed once


class AdzunaError(Exception):
    def __init__(self, status):
        super().__init__(f"Adzuna returned HTTP {status}")
        self.status = status


def _job(n, title, where, salary=(None, None), company=None):
    job = {
        "id": f"mock-{title}-{n}",
        "title": title,
        "description": f"We are hiring a {title}. Skills: Python, SQL, PostgreSQL, communication…",
        "created": f"2026-{n % 12 + 1:02d}-10T09:00:00Z",
        "company": {"display_name": company or f"Company {n % 15}"},
        "location": {"display_name": where, "area": [where]},
        "category": {"label": "Mock Jobs", "tag": "mock-jobs"},
        "salary_is_predicted": "0",
        "redirect_url": f"https://example.com/job/{n}",
    }
    if salary[0] is not None:
        job["salary_min"] = salary[0]
    if salary[1] is not None:
        job["salary_max"] = salary[1]
    return job


def _jobs_for(what, where):
    jobs = []

    if what == "data analyst":  # the real saved response
        text = FIXTURE.read_text(encoding="utf-8")
        return json.loads(text)["results"]

    if what == "software engineer":  # large
        for n in range(260):
            salary = (800000 + n * 1000, 1500000 + n * 1000)
            jobs.append(_job(n, "Software Engineer", where, salary))

    elif what == "cobol developer":  # few, more when broadened (where="")
        if where:
            for n in range(5):
                jobs.append(_job(n, "COBOL Developer", where))
        else:
            for n in range(20):
                jobs.append(_job(n, "COBOL Developer", "India"))

    elif what == "engineer":  # mixed roles
        titles = ["Software Engineer", "Civil Engineer", "Mechanical Engineer"]
        for n in range(30):
            title = titles[n % 3]  # % 3 takes turns: 0, 1, 2, 0, 1, 2...
            jobs.append(_job(n, title, where, (70000, 110000)))

    elif what == "nurse":  # messy salary
        salaries = [
            (None, None),    # missing
            (28, 42),        # hourly
            (60000, 80000),  # yearly
            (65000, None),   # min only
            (72000, 72000),  # single figure
        ]
        for n in range(25):
            jobs.append(_job(n, "Nurse", where, salaries[n % 5]))

    elif what == "sales executive":  # duplicates
        for n in range(20):
            jobs.append(_job(n, "Sales Executive", where, company=f"Company {n}"))

        for job in jobs[:5]:  # same id again
            jobs.append(job)

        for job in jobs[5:10]:  # same job, new id
            repost = job.copy()
            repost["id"] = job["id"] + "-repost"
            jobs.append(repost)

    return jobs  # empty for an unknown role


def search_jobs(what, where="", country="in", page=1, results_per_page=50):
    what, where = what.strip().lower(), where.strip()

    # Error triggers: put the word anywhere in `what`.
    if "timeout" in what:
        raise TimeoutError("Adzuna request timed out")
    if "servererror" in what:
        raise AdzunaError(500)
    if "ratelimit" in what:
        if what not in _rate_limited:  # fail once, then succeed
            _rate_limited.add(what)
            raise AdzunaError(429)
        what = "data analyst"

    jobs = _jobs_for(what, where)
    start = (page - 1) * results_per_page
    return {
        "count": len(jobs),
        "results": jobs[start : start + results_per_page],
    }
