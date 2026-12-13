"""Talent Market Scout: graph skeleton. Node bodies are placeholders."""

from typing import TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

MIN_POSTINGS = 200
MAX_RETRIES = 2


class State(TypedDict, total=False):
    role: str
    location: str
    questions: list[str]  # empty means the request is clear
    search_plan: dict
    search_results: list  # raw output of the latest search
    postings: list  # everything collected so far
    attempts: int  # number of searches run
    analysis: dict
    brief: dict
    markdown: str


# ---------- nodes ----------

def input_request(state: State):
    return {"postings": [], "attempts": 0}


def check_input(state: State):
    # Placeholder rule. Later: the LLM decides if the request is ambiguous.
    questions = []
    if not state.get("role"):
        questions.append("Which role are you hiring for?")
    if not state.get("location"):
        questions.append("Which location?")
    return {"questions": questions}


def ask_user(state: State):
    answers = interrupt(state["questions"])  # pauses the graph here
    return answers  # e.g. {"role": "Data Analyst"}


def generate_search_plan(state: State):
    return {"search_plan": {"role": state["role"], "location": state["location"]}}


def search_jobs(state: State):
    # Later: the LLM calls the jobs API tool.
    return {"search_results": [], "attempts": state["attempts"] + 1}


def collect_results(state: State):
    # Later: remove duplicates.
    return {"postings": state["postings"] + state["search_results"]}


def analyze_results(state: State):
    return {"analysis": {"total_postings": len(state["postings"])}}


def validate_brief(state: State):
    # Later: build and validate a Pydantic MarketBrief.
    return {"brief": state["analysis"]}


def generate_output(state: State):
    # The JSON is state["brief"]; this adds the Markdown version.
    return {"markdown": f"# Market Brief\n\n{state['brief']}"}


# ---------- routing ----------

def route_after_check(state: State):
    return "ask_user" if state["questions"] else "generate_search_plan"


def route_after_collect(state: State):
    too_few = len(state["postings"]) < MIN_POSTINGS
    retries_left = state["attempts"] <= MAX_RETRIES  # first search + 2 retries
    return "search_jobs" if too_few and retries_left else "analyze_results"


# ---------- graph ----------

builder = StateGraph(State)

builder.add_node("input_request", input_request)
builder.add_node("check_input", check_input)
builder.add_node("ask_user", ask_user)
builder.add_node("generate_search_plan", generate_search_plan)
builder.add_node("search_jobs", search_jobs)
builder.add_node("collect_results", collect_results)
builder.add_node("analyze_results", analyze_results)
builder.add_node("validate_brief", validate_brief)
builder.add_node("generate_output", generate_output)

builder.add_edge(START, "input_request")
builder.add_edge("input_request", "check_input")
builder.add_conditional_edges("check_input", route_after_check, ["ask_user", "generate_search_plan"])
builder.add_edge("ask_user", "check_input")  # check again until clear
builder.add_edge("generate_search_plan", "search_jobs")
builder.add_edge("search_jobs", "collect_results")
builder.add_conditional_edges("collect_results", route_after_collect, ["search_jobs", "analyze_results"])
builder.add_edge("analyze_results", "validate_brief")
builder.add_edge("validate_brief", "generate_output")
builder.add_edge("generate_output", END)

graph = builder.compile(checkpointer=MemorySaver())


if __name__ == "__main__":
    config = {"configurable": {"thread_id": "1"}}
    result = graph.invoke(
        {"role": input("Role: "), "location": input("Location: ")}, config
    )

    while "__interrupt__" in result:
        questions = result["__interrupt__"][0].value
        print(questions)
        answers = {
            "role": input("Role: "),
            "location": input("Location: "),
        }
        result = graph.invoke(Command(resume=answers), config)

    print(result["markdown"])
