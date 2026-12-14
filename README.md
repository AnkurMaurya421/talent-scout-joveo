# Talent Market Scout

A human-in-the-loop agent, built with LangGraph and LangChain, that turns a hiring request such as
"Data Analyst in Bangalore" into a short market brief: how many jobs are open, what they pay, which
skills employers ask for, and how hard the role may be to hire.

Job data comes from [The Adzuna API](https://www.adzuna.co.uk/).

## What it does

1. **Reads the request.** Role and location, plus optional seniority, remote or on-site, currency,
   date range and target number of postings.
2. **Asks when unclear** (pauses with `interrupt()`), for example which kind of "engineer", or
   all of Texas or one city. After three rounds it stops instead of guessing.
3. **Shows a search plan** (second pause). Approve it in your own words, or change it.
4. **Searches** the main job title. If there are too few postings, it adds the extra titles,
   at most two more rounds.
5. **Analyses** the postings: skills in parallel batches of 50 (`Send` API); demand and salaries
   in code.
6. **Writes the brief** as JSON and Markdown: summary, demand, insights with confidence tags,
   recommendations, hiring outlook (Favourable / Competitive / Hard to fill) and run notes.

Your preferred currency is remembered between searches in the web app (LangGraph `Store`).

## Graph

```
START -> check_input --(unclear)--> ask_user --> check_input
              |    \--(still unclear after 3 rounds)--> stop -> END
              v
     generate_search_plan -> review_plan <--(changed)--+
                                 |  \------------------+
                                 v (approved)
                            search_jobs -> collect_results --(too few)--> search_jobs
                                                 |
                              one Send per batch v
                                           extract_skills -> analyze_results
                                           -> validate_brief -> generate_output -> END
```

## Setup

Needs Python 3.9 or newer and an OpenAI API key.

```bash
git clone https://github.com/AnkurMaurya421/talent-scout-joveo.git
cd talent-scout-joveo
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Then add your keys to `.env`. Adzuna keys are free. Without them the app runs on made-up data,
which is useful for trying it out.

## Run

In the terminal:

```bash
python graph.py
```

As a web app:

```bash
streamlit run app.py
```

To deploy on Streamlit Community Cloud, choose `app.py` as the main file and add the same keys
under **Secrets**.

## Try these

| Request | What happens |
|---|---|
| `Data Analyst, Bangalore` | goes straight to the search plan |
| `Engineer, Texas` | asks whether all of Texas or one city, then which kind of engineer |
| `hire nurses in Tokyo` | Adzuna has no Japan data, so it asks for another location |
| at the plan: `show salaries in USD, last 30 days` | the plan changes and is shown again |

## Files

| File | Contents |
|---|---|
| `graph.py` | the graph, routing, and the terminal runner |
| `nodes.py` | one function per node, with its prompt |
| `schemas.py` | the graph state and the Pydantic models |
| `tools.py` | the job search as a LangChain `@tool`, with retries |
| `adzuna.py` | the real API call |
| `mock_adzuna.py` | made-up and saved data for testing |
| `app.py` | the Streamlit web page |
| `DECISIONS.md` | what was decided, why, and what it costs |

## How the numbers are produced

- The LLM reads the request and writes text. **Code does the maths.**
- Salaries: median and 25th to 75th percentile, yearly, in one currency. Predicted salaries are
  ignored, pay under 500 is treated as hourly, and outliers are dropped.
- Skills are counted once per posting.
- Confidence: **High** for 50 or more supporting postings, **Medium** for 15 or more, else **Low**.
- Numbers in the summary and insights are checked against the data. Sentences with unknown
  numbers are removed.

## Known limitations

**Data**
- Adzuna returns only the first 500 characters of a description, so skill counts are a minimum.
- Adzuna cannot filter by seniority or remote work. They are noted in the brief, not applied.
- Adzuna gives no pay period, so monthly pay can be read as yearly or dropped as an outlier.
- At most 300 postings are fetched per title; the brief warns when more matched.
- Duplicates are removed by id only, so a repost with a new id is counted twice.
- Extra titles used for widening can bring in other roles. The brief warns when they do.
- If you remove the extra titles from the plan, there is only one search round.
- A city search covers 30 km around it.

**Model**
- Spelling variants of skills are merged by the prompt (capitals by code), so an unusual spelling may
  be counted apart. Broad terms such as "software engineering" can be listed as skills.
- Employers are counted by the name in the ad, so "Oracle" and "Oracle Corporation" are separate.
- Some insights only repeat figures that the Demand section already shows.
- The number check confirms a number is in the data, not that the sentence uses it correctly.
- Understanding of requests and plan changes depends on `gpt-4o-mini` and can misread unusual wording.
- The hiring outlook is the model's judgement from job ads alone; it has no data on candidates.
- With zero postings the outlook is "Hard to fill", and the reason says there is no evidence.

**App**
- Exchange rates are fixed, approximate values in `nodes.py`.
- Paused runs and preferences are kept in memory and lost on restart or page refresh.
- There is no login, and a public deployment spends the owner's API allowance.
