"""Web version of the runner in graph.py. Run with: streamlit run app.py"""

import json
import logging
import uuid
from typing import Any

import streamlit as st
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from graph import graph
from tools import using_mock

st.title("Talent Market Scout")
if using_mock():
    st.caption("Demo: the job postings are mock data, not live Adzuna results.")
else:
    st.caption("Job data from [The Adzuna API](https://www.adzuna.co.uk/).")

# Streamlit reruns this whole file after every click, so we keep things in session_state.
if "user_id" not in st.session_state:
    st.session_state.user_id = str(uuid.uuid4())  # stays for the visit: saved preferences use it
if "thread_id" not in st.session_state:
    st.session_state.thread_id = str(uuid.uuid4())  # each visitor gets their own run
    st.session_state.messages = []  # the chat shown on the page
    st.session_state.result = None  # what the graph returned last

config: RunnableConfig = {"configurable": {
    "thread_id": st.session_state.thread_id,  # one search
    "user_id": st.session_state.user_id,  # all searches in this visit
}}
result = st.session_state.result

for message in st.session_state.messages:
    # Streamlit reads text between two $ signs as maths, so escape them.
    st.chat_message(message["who"]).markdown(message["text"].replace("$", "\\$"))

if result is not None and "__interrupt__" not in result:  # the run has finished
    if result["brief"]:  # empty when we stopped without a brief
        st.download_button("Download JSON", json.dumps(result["brief"], indent=2), "brief.json")
    if not result.get("failed"):  # after an error there is nothing to download
        st.download_button("Download Markdown", result["markdown"], "brief.md")
    if st.button("New search"):
        del st.session_state.thread_id  # a new run starts, user_id is kept
        st.rerun()
else:
    text = st.chat_input("What are you hiring for?" if result is None else "Your answer")
    if text:
        st.chat_message("user").markdown(text)

        # First message starts the graph; later messages answer its pause.
        if result is None:  # the request, plus empty starting values
            step: Any = {"request": text, "qa": [], "searches": [], "postings": [], "attempts": 0}
        else:
            step = Command(resume=text)
        try:
            with st.spinner("Working..."):
                result = graph.invoke(step, config)
        except Exception as error:  # safety net: anything the nodes did not handle
            logging.exception("The run failed")  # full details go to the server log
            message = f"Something went wrong ({type(error).__name__}). Please click New search and try again."
            result = {"brief": {}, "markdown": message, "failed": True}

        if "__interrupt__" in result:  # the graph is paused
            answer = "\n\n".join(result["__interrupt__"][0].value)
        else:
            answer = result["markdown"]

        st.session_state.result = result
        st.session_state.messages.append({"who": "user", "text": text})
        st.session_state.messages.append({"who": "assistant", "text": answer})
        st.rerun()
