# Talent Market Scout: write-up

## Architecture

One LangGraph `StateGraph` with a typed state and 11 nodes:

`check_input` (with `ask_user` and `stop`) → `generate_search_plan` → `review_plan` → `search_jobs` →
`collect_results` → `extract_skills` → `analyze_results` → `validate_brief` → `generate_output`

- **The LLM reads and writes text; code does the maths.** The model understands the request, plans,
  extracts skills and writes the brief. Salaries, counts, confidence tags and posting counts come
  from code, so they can be traced to postings.
- **The state is grouped by stage:** input, search, analysis, output. Each node returns only the
  fields it changes.
- **Routing lives in the graph:** ask, stop or plan; show the plan again or search; widen or analyse.
- **`Send` runs one skill extraction per 50 postings in parallel.** A reducer joins the results.
- **Pydantic schemas** define every structured answer. The job search is a LangChain `@tool`. Code
  fixes which titles each round searches, so the same request gives the same searches.

## Human-in-the-loop

The graph pauses in two places with `interrupt()` and resumes with `Command(resume=...)`. A
checkpointer keyed by `thread_id` keeps the run.

1. **Clarifying questions** when the role or location is unclear, such as a bare "engineer" or a
   whole state. After three rounds it stops instead of guessing. `ask_user` is a separate node, so
   resuming does not repeat the model call that wrote the question.
2. **Plan approval.** Nothing is searched until the user agrees. Replies are free text ("yes go
   ahead", "only the last 30 days", "move it to Pune"). A change gets the same checks as the first
   request, and a search starts only if the reply is a yes and nothing changed.

A LangGraph `Store` remembers the preferred currency across runs.

## Failure modes

**Handled:** API timeouts, rate limits and server errors are retried, then reported. Zero or few
postings give a warning, not invented findings. A backup model covers a failed model call. Unsupported
countries are asked about again. Any other error shows a short message.

**What it still gets wrong, and why:**

- **Skills are noisy.** Spellings are merged by a prompt, so some slip through, and broad terms such
  as "software engineering" rank as skills. Descriptions are cut at 500 characters.
- **Extra titles can be different jobs** ("Data Scientist" for "Data Analyst"), because the model
  suggests them. They are used only when results are short, and can be removed.
- **Pay is often thin.** In one sample, 11 of 107 postings state it. Adzuna gives no pay period, so
  monthly pay can be misread.
- **The number check is shallow.** It confirms a number exists in the data, not that the sentence
  uses it correctly. Insights often just repeat figures.
- **The hiring outlook is a judgement from job ads only**, with no data on how many candidates exist.
- **Seniority and remote work are not filtered**, since Adzuna has no such filter.

## What's next

1. **A proper evaluation set** to test and refine the prompts, and to catch regressions.
2. **Compare other models** on that set, to improve accuracy.
3. **Try other jobs APIs** that give fuller data, such as complete descriptions and more pay details.
4. **A product around the agent:** a React app with user authentication and a Postgres database, so
   each user's searches, briefs and preferences are stored.
