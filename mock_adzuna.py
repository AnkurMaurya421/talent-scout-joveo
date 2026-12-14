"""Fake Adzuna search for testing. Same response shape as the real API, no network.

Only "data analyst" returns real data. Everything else is made up.
"""

import json
from datetime import date, timedelta
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "adzuna_response.json"
_rate_limited = set()  # searches that have already failed once

# search term: (job title, number of postings, four skills)
# The 1st skill is in every posting, the 2nd in every 2nd, the 3rd in every 3rd, the 4th in every 4th.
# So we know the right skill counts and can compare them with the brief.
ROLES = {
    "software engineer": ("Software Engineer", 260, ["Python", "SQL", "PostgreSQL", "Docker"]),
    "software developer": ("Software Developer", 80, ["Java", "Git", "PostgreSQL", "React"]),
    "devops engineer": ("DevOps Engineer", 70, ["AWS", "Kubernetes", "Terraform", "Linux"]),
    "civil engineer": ("Civil Engineer", 60, ["AutoCAD", "Site Supervision", "Estimation", "STAAD Pro"]),
    "mechanical engineer": ("Mechanical Engineer", 55, ["SolidWorks", "AutoCAD", "GD&T", "ANSYS"]),
    "marketing manager": ("Marketing Manager", 40, ["SEO", "Google Analytics", "Content Strategy", "CRM"]),
}
# Half of the mentions use another spelling, to test that variants are merged.
OTHER_SPELLING = {"PostgreSQL": "Postgres", "Kubernetes": "K8s", "AutoCAD": "Auto CAD"}
# A typical yearly salary in each country's own currency
TYPICAL_PAY = {"at": 55000, "au": 120000, "be": 55000, "br": 120000, "ca": 95000,
               "ch": 110000, "de": 65000, "es": 40000, "fr": 55000, "gb": 55000,
               "in": 1000000, "it": 40000, "mx": 500000, "nl": 60000, "nz": 95000,
               "pl": 150000, "sg": 90000, "us": 100000, "za": 600000}


class AdzunaError(Exception):
    def __init__(self, status):
        super().__init__(f"Adzuna returned HTTP {status}")
        self.status = status


def _job(n, title, where, salary=(None, None), company=None, skills="Python, SQL, PostgreSQL, communication"):
    job = {
        "id": f"mock-{title}-{n}",
        "title": title,
        "description": f"We are hiring a {title}. Skills: {skills}…",
        "created": f"{date.today() - timedelta(days=n % 80)}T09:00:00Z",  # within the last 80 days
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


def _salary(n, country):
    """A low and high figure, from 70% to 130% of the typical pay."""
    low = TYPICAL_PAY.get(country, TYPICAL_PAY["in"]) * (70 + n % 7 * 10) // 100
    return (low, low * 13 // 10)


def _role_jobs(what, where, country):
    title, how_many, skills = ROLES[what]
    jobs = []
    for n in range(how_many):
        named = []
        for position, skill in enumerate(skills):
            every = position + 1
            if n % every == 0:
                if (n // every) % 2 == 1:  # every second mention
                    skill = OTHER_SPELLING.get(skill, skill)
                named.append(skill)
        jobs.append(_job(n, title, where, _salary(n, country), skills=", ".join(named)))
    return jobs


def _jobs_for(what, where, country):
    jobs = []

    if what == "data analyst":  # the real saved response
        text = FIXTURE.read_text(encoding="utf-8")
        return json.loads(text)["results"]

    if what in ROLES:  # "software engineer" is the large one (more than 200)
        return _role_jobs(what, where, country)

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
            jobs.append(_job(n, title, where, _salary(n, country)))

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


def search_jobs(what, where="", country="in", page=1, results_per_page=50, max_days_old=0, distance=30):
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

    jobs = _jobs_for(what, where, country)
    if max_days_old:  # like Adzuna: leave out older postings
        oldest = str(date.today() - timedelta(days=max_days_old))
        jobs = [job for job in jobs if job["created"][:10] >= oldest]
    start = (page - 1) * results_per_page
    return {
        "count": len(jobs),
        "results": jobs[start : start + results_per_page],
    }
