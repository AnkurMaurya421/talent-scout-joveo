"""Talent Market Scout: graph wiring. Node logic is in nodes.py."""

import json
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

import nodes
from schemas import State

MIN_POSTINGS = 200
MAX_RETRIES = 2


# Routing functions return the name of the next node.
def route_after_check(state: State):
    if state["questions"]:
        return "ask_user"
    return "generate_search_plan"


def route_after_collect(state: State):
    too_few = len(state["postings"]) < MIN_POSTINGS
    retries_left = state["attempts"] <= MAX_RETRIES  # first search + 2 retries
    if too_few and retries_left:
        return "search_jobs"
    return "analyze_results"


builder = StateGraph(State)

builder.add_node("input_request", nodes.input_request)
builder.add_node("check_input", nodes.check_input)
builder.add_node("ask_user", nodes.ask_user)
builder.add_node("generate_search_plan", nodes.generate_search_plan)
builder.add_node("search_jobs", nodes.search_jobs)
builder.add_node("collect_results", nodes.collect_results)
builder.add_node("analyze_results", nodes.analyze_results)
builder.add_node("validate_brief", nodes.validate_brief)
builder.add_node("generate_output", nodes.generate_output)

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

# The checkpointer saves the state, so a paused run can continue.
graph = builder.compile(checkpointer=MemorySaver())


if __name__ == "__main__":
    config: RunnableConfig = {"configurable": {"thread_id": "1"}}  # which saved run to use

    # Only `request` is known at the start; the nodes fill in the rest.
    start: Any = {"request": input("What are you hiring for? ")}
    result = graph.invoke(start, config)

    while "__interrupt__" in result:  # the graph is paused
        questions = result["__interrupt__"][0].value
        for question in questions:
            print(question)
        reply = input("> ")
        result = graph.invoke(Command(resume=reply), config)  # continue with the answer

    print(json.dumps(result["brief"], indent=2))
    print(result["markdown"])
