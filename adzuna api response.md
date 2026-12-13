# Adzuna API response format

Based on one request made on 2026-12-13 (HTTP 200).

## Request

```
GET https://api.adzuna.com/v1/api/jobs/{country}/search/{page}
```

Used: `country=in`, `page=1`

| Query parameter | Value sent |
|---|---|
| `app_id` | from `.env` / your Adzuna account |
| `app_key` | from `.env` / your Adzuna account |
| `what` | `data analyst` |
| `where` | `Bangalore` |
| `results_per_page` | `50` |
| `content-type` | `application/json` |

## Response shape

Values are shortened.

```json
{
  "__CLASS__": "Adzuna::API::Response::JobSearchResults",
  "count": 636,
  "mean": 1373250,
  "results": [
    {
      "__CLASS__": "Adzuna::API::Response::Job",
      "id": "5955041425",
      "title": "Data Analyst",
      "description": "About the Role Data Analyst 2 to 5 years ...",
      "created": "2026-11-06T08:53:55Z",
      "company": {
        "__CLASS__": "Adzuna::API::Response::Company",
        "display_name": "Rentomojo"
      },
      "location": {
        "__CLASS__": "Adzuna::API::Response::Location",
        "display_name": "Bangalore, Karnataka",
        "area": ["India", "Karnataka", "Bangalore"]
      },
      "category": {
        "__CLASS__": "Adzuna::API::Response::Category",
        "label": "IT Jobs",
        "tag": "it-jobs"
      },
      "salary_min": 800000,
      "salary_max": 1000000,
      "salary_is_predicted": "0",
      "contract_type": "permanent",
      "contract_time": "full_time",
      "latitude": 12.95703,
      "longitude": 77.59837,
      "redirect_url": "https://www.adzuna.in/details/5955041425?utm_medium=api&utm_source=<app_id>",
      "adref": "<long token>"
    }
  ]
}
```

## Top-level fields

| Field | Type | Meaning |
|---|---|---|
| `count` | int | Total matching jobs, not the number returned |
| `mean` | number | Appears to be the average salary of the matches |
| `results` | list | Jobs on this page |

## Job fields

"Present" is out of the 50 jobs returned.

| Field | Type | Present |
|---|---|---|
| `id` | string | 50 |
| `title` | string | 50 |
| `description` | string | 50 |
| `created` | string (ISO 8601) | 50 |
| `company.display_name` | string | 50 |
| `location.display_name` | string | 50 |
| `location.area` | list of strings | 50 |
| `category.label`, `category.tag` | string | 50 |
| `redirect_url` | string | 50 |
| `adref` | string | 50 |
| `salary_is_predicted` | string (`"0"` for all 50) | 50 |
| `contract_time` | string | 42 |
| `salary_min`, `salary_max` | number | 26 |
| `latitude`, `longitude` | number | 6 |
| `contract_type` | string | 3 |

## Things that affect our agent

- **Descriptions are cut off.** The longest is 500 characters and 47 of 50 end with `…`. Skills listed later in a posting will be missed.
- **Salary is often missing.** 26 of 50 have it.
- **No currency or pay period field.** For `in` the values look like annual INR (100,000 to 3,000,000), but the response does not say so.
- **Possible duplicates.** 50 unique ids, but only 44 unique title + company pairs.
- **Old postings appear.** `created` ranges from 2019-06-05 to 2026-12-13, so a date filter is needed.
- **One page is not everything.** 636 matches, 50 returned. The rest need more pages.
- **Optional fields** must be read with `.get()`.
