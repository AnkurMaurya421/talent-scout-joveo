# Decisions

Every choice made so far, big or small: what was decided, why, and what it costs.
Add a line whenever a new one is made.

## How we work

| Decision | Why |
|---|---|
| Plain, beginner-level Python | every line must be explainable in the interview |
| Build one step at a time, one commit per step | easy to follow and to undo |
| Start with a skeleton graph of empty nodes | check the flow before adding logic |
| Fix prompts and reliability before adding the live Adzuna call | test for free on predictable data first |
| Prompts stay inside the node that uses them, not in a separate file | they are short, and easier to read next to their code |

## Data

| Decision | Why | Cost |
|---|---|---|
| Use a mock of Adzuna (`mock_adzuna.py`) | no API costs, repeatable tests, can force errors | not real market data |
| Live Adzuna when the keys are set; `USE_MOCK=true` forces the mock | real data for use, free data for tests | |
| Live search matches the job title only (`title_only`) | keeps postings relevant | ads that word the title differently are missed |
| Live search covers 30 km around a place | Adzuna's default is 5 km | a fixed radius for every city |
| "data analyst" returns 50 real postings saved from one request | one realistic case | always rupee figures, whatever the country |
| Other mock roles have four skills at known frequencies | the brief's skill counts can be checked | salaries are the same across roles |
| Duplicates are removed by job id only | simple | a repost with a new id is counted again |
| Skills are read from the description snippet | Adzuna cuts descriptions at 500 characters | skill counts are a minimum |

## Graph

| Decision | Why | Cost |
|---|---|---|
| No intake node; defaults are passed when the graph is invoked | simpler | `graph.py` and `app.py` both list the defaults |
| Two pauses: clarifying questions and plan approval | nothing is searched until the user agrees | one extra step for the user |
| One `stop` node for every run that ends without a brief | both endings did the same thing | |
| Skill batches of 50 run in parallel with `Send` | faster on large results | |
| Each posting's skills come back with its posting number, though code never reads it | without it a batch of 50 ran for over 4 minutes | |
| `MemorySaver` checkpointer | enough to pause and resume | runs are lost on restart |

## Limits and thresholds

| Setting | Value | Why |
|---|---|---|
| Target number of postings | 100 by default, user can set it (at most 900) | with fewer, the search is widened; 200 was too high for 90 days of postings |
| Date range | last 90 days by default, user can set it | leaves out stale postings |
| Extra search rounds | 2 | the assessment says broaden at most twice |
| Clarifying rounds | 3 | never continue while unclear, never loop forever |
| Pages per search | 6 (300 postings) | keeps requests bounded; a warning says if more matched |
| Thin data warning | under 15 postings | too few to trust |
| Confidence tags | High: 50 or more, Medium: 15 or more, else Low | 15 matches the thin data limit |
| Pay under 500 | treated as hourly (x2080), the rest as yearly | Adzuna has no period field, so monthly pay is read as yearly or dropped as an outlier |
| Pay outliers | dropped if 5 times above or below the median (needs 5 or more figures) | monthly pay mixed in with yearly |
| Predicted salaries | ignored | they are Adzuna's guess, not the employer's figure |
| Still under the target after broadening | the brief says so in its warnings | the assessment asks for it |
| Search the first title; the other two are only used to widen, one per round | the brief is about the asked role unless results are short | widened figures include other roles; the plan and the brief say so |
| With no extra titles, the search does not widen | simpler; the brief says it fell short | removing the extra titles means one round only |
| Code fixes each round's titles and area | the same request searches the same things | the model chooses little in the tool call |

## The LLM

| Decision | Why | Cost |
|---|---|---|
| The LLM reads and writes text; code does the maths | numbers can be traced to postings | |
| Demand figures and top skills in the brief come from code counts | the model could drop or reorder them | spelling variants can appear twice |
| Capitals are ignored when counting skills; other spelling variants are merged by the prompt | chosen over an alias table in code | not guaranteed; an unusual spelling can still be counted apart |
| `gpt-4o-mini` at temperature 0 | cheap and steady | it misreads some wordings |
| `gpt-4o` as fallback, no separate retry step | a retry may repeat the same mistake | up to 6 requests before failing |
| Pydantic structured output for every answer except the search call | answers have a fixed shape | |
| The search is a tool bound to the model | required by the assessment | the plan is used if both models fail to call it |

## Understanding the request

| Decision | Why |
|---|---|
| Only role and location are ever asked about | everything else is optional |
| Bare roles (engineer, developer, manager, analyst, consultant, designer) are checked in code | the model sometimes guessed the kind |
| A large state or country is questioned: all of it, or one city? | the pay and demand differ |
| Plan changes get the same checks as the first request | a change must not slip past them |
| A search starts only on a yes with nothing changed | a change can never start a search unseen |
| An unsupported country asks for another location | keeps the role, instead of ending the run |

## Countries and money

| Decision | Why | Cost |
|---|---|---|
| Support the 19 countries in Adzuna's API spec | that is what the jobs API covers | another API would need a new list |
| Salaries are shown in the country's currency unless the user asks otherwise | Adzuna pays in local currency | |
| Exchange rates are fixed, approximate values in `nodes.py` | simple, no second API | check them before submitting |
| Currency is remembered with a LangGraph `InMemoryStore` | stretch goal: long-term memory | lost on restart or page refresh |
| Only currency is remembered | it is about the user; role and seniority change with each search | |
| No username or login | a hidden id per browser visit is enough | |

## Seniority and work mode

**Accept them, show them, do not filter by them.** Left this way for simplicity.

- Why: Adzuna has no filter for seniority or remote/on-site.
- The user is told on the search plan ("Adzuna cannot filter by this") and in the brief's run notes.
- Cost: a senior request gets salaries for all levels.
- Later, if wanted: search with the word "Senior", and fall back to all levels with a warning.

## Errors

| Decision | Why |
|---|---|
| Timeouts, rate limits and server errors from the jobs API are retried | they are usually temporary |
| If data still cannot be fetched, a message says so and no brief is written | no guessing |
| With zero postings, code writes the brief | the LLM cannot invent numbers |
| Zero postings is reported as "Hard to fill" | the outlook must be one of three values; the reason says there is no evidence |
| If the search failed and nothing was fetched, no brief is written | nothing was measured, so no outlook can be given |
| Numbers in the summary and insights are checked against the data: one retry, then removed | every number must trace to postings |
| An insight's posting count comes from code | the model only says what it is about; for several skills or employers, the smallest count is used |
| Any other error shows a short message | no crash or long traceback; the search must be started again |

## Web app

| Decision | Why |
|---|---|
| Streamlit, deployed from GitHub | smallest amount of web code |
| `thread_id` per search, `user_id` per visit | one holds a run, the other the preferences |
| API keys go in `.env` locally and in Streamlit Secrets | never in the repo |

## Still open

- The free Adzuna plan limits calls; one brief can use many of them.
- Decide about the 50 real postings in the public repo.
- The number check confirms a number exists in the data, not that the sentence uses it correctly.
- README, `.env.example`, `samples/`, one-page write-up, demo video.
