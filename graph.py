"""Talent Market Scout: graph wiring. Node logic is in nodes.py."""

import json
from typing import cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

import nodes
from schemas import State

MIN_POSTINGS = 200
MAX_RETRIES = 2


def route_after_check(state: State):
    return "ask_user" if state["questions"] else "generate_search_plan"


def route_after_collect(state: State):
    too_few = len(state["postings"]) < MIN_POSTINGS
    retries_left = state["attempts"] <= MAX_RETRIES  # first search + 2 retries
    return "search_jobs" if too_few and retries_left else "analyze_results"


builder = StateGraph(State)

for node in (
    nodes.input_request,
    nodes.check_input,
    nodes.ask_user,
    nodes.generate_search_plan,
    nodes.search_jobs,
    nodes.collect_results,
    nodes.analyze_results,
    nodes.validate_brief,
    nodes.generate_output,
):
    builder.add_node(node.__name__, node)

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
    config: RunnableConfig = {"configurable": {"thread_id": "1"}}
    # Only `request` is known at the start; the nodes fill in the rest.
    start = cast(State, {"request": input("What are you hiring for? ")})
    result = graph.invoke(start, config)

    while "__interrupt__" in result:
        answers = [input(f"{question} ") for question in result["__interrupt__"][0].value]
        result = graph.invoke(Command(resume=answers), config)

    print(json.dumps(result["brief"], indent=2))
    print(result["markdown"])
