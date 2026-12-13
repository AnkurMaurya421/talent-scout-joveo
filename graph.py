"""Talent Market Scout: graph wiring. Node logic is in nodes.py."""

import json
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command, Send

import nodes
from schemas import State

MIN_POSTINGS = 200
MAX_RETRIES = 2
MAX_QUESTION_ROUNDS = 3


# Routing functions return the name of the next node.
def route_after_check(state: State):
    if state.get("country") == "unsupported":
        return "stop_unsupported"
    if not state["questions"]:
        return "generate_search_plan"
    if len(state["qa"]) >= MAX_QUESTION_ROUNDS:  # never go ahead while unclear
        return "stop_unclear"
    return "ask_user"


def route_after_review(state: State):
    if state["country"] == "unsupported":  # the user changed to such a country
        return "stop_unsupported"
    if state["plan_approved"]:
        return "search_jobs"
    return "review_plan"  # show the changed plan again


def route_after_collect(state: State):
    too_few = len(state["postings"]) < MIN_POSTINGS
    retries_left = state["attempts"] <= MAX_RETRIES  # first search + 2 retries
    if too_few and retries_left:
        return "search_jobs"

    # One Send per batch: each starts its own copy of extract_skills, all at the same time.
    postings = state["postings"]
    batches = []
    for start in range(0, len(postings), nodes.BATCH_SIZE):
        batch = postings[start:start + nodes.BATCH_SIZE]
        batches.append(Send("extract_skills", {"batch": batch}))

    if not batches:  # no postings, so no skills to extract
        return "analyze_results"
    return batches


builder = StateGraph(State)

builder.add_node("input_request", nodes.input_request)
builder.add_node("check_input", nodes.check_input)
builder.add_node("ask_user", nodes.ask_user)
builder.add_node("stop_unclear", nodes.stop_unclear)
builder.add_node("stop_unsupported", nodes.stop_unsupported)
builder.add_node("generate_search_plan", nodes.generate_search_plan)
builder.add_node("review_plan", nodes.review_plan)
builder.add_node("search_jobs", nodes.search_jobs)
builder.add_node("collect_results", nodes.collect_results)
builder.add_node("extract_skills", nodes.extract_skills)
builder.add_node("analyze_results", nodes.analyze_results)
builder.add_node("validate_brief", nodes.validate_brief)
builder.add_node("generate_output", nodes.generate_output)

builder.add_edge(START, "input_request")
builder.add_edge("input_request", "check_input")
builder.add_conditional_edges("check_input", route_after_check, ["ask_user", "stop_unclear", "stop_unsupported", "generate_search_plan"])
builder.add_edge("ask_user", "check_input")  # check again until clear
builder.add_edge("stop_unclear", END)
builder.add_edge("stop_unsupported", END)
builder.add_edge("generate_search_plan", "review_plan")
builder.add_conditional_edges("review_plan", route_after_review, ["review_plan", "search_jobs", "stop_unsupported"])
builder.add_edge("search_jobs", "collect_results")
builder.add_conditional_edges("collect_results", route_after_collect,
                              ["search_jobs", "extract_skills", "analyze_results"])
builder.add_edge("extract_skills", "analyze_results")  # runs once, after every batch is done
builder.add_edge("analyze_results", "validate_brief")
builder.add_edge("validate_brief", "generate_output")
builder.add_edge("generate_output", END)

# The checkpointer saves the state of one run, so a paused run can continue.
# The store keeps user preferences across runs. Both are lost when the app restarts.
graph = builder.compile(checkpointer=MemorySaver(), store=InMemoryStore())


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

    if result["brief"]:  # empty when we stopped without a brief
        print(json.dumps(result["brief"], indent=2))
    print(result["markdown"])
