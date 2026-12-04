import os
os.chdir(os.path.dirname(os.path.abspath(__file__)))

from pathlib import Path

from dotenv import load_dotenv
load_dotenv() # load environment variables from .env

from langchain_openai import ChatOpenAI

from langchain.agents import create_agent
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.tools import Tool

from langchain_core.messages import HumanMessage, ChatMessage
from langgraph.graph import StateGraph, START, END, MessagesState

from langsmith import Client
from langsmith.utils import LangSmithError

from pydantic import BaseModel, Field
from typing import Annotated, Literal, Optional
from langchain_core.runnables.config import RunnableConfig
from langgraph.prebuilt import ToolNode
import operator

#%% Initialize tracing on LangSmith. 

def trace( project, drop_if_exists=False):    
    os.environ['LANGSMITH_PROJECT'] = project
    os.environ['LANGSMITH_TRACING'] = "true"    
    client = Client()
    if drop_if_exists:
        try:
            client.delete_project(project_name=project_name)
            print(f"Project '{project}' deleted successfully.")
        except LangSmithError:
            print(f"Project '{project}' does not exist or could not be deleted.")        
    if not client.has_project(project):
        try:
            client.create_project(project_name=project)
            print(f"Project '{project}' created successfully.")
        except LangSmithError:
            print(f"Project '{project}' couldn't be created.")
            
project_name = "cis438_" + Path(__file__).stem
trace( project_name )

#%% Serp

from langchain_community.utilities import SerpAPIWrapper
serp = SerpAPIWrapper() # pip install google-search-results
def safe_search(query: str) -> str:
    try:
        return serp.run(query)
    except Exception as e:
        return f"Search failed for '{query}': {e}. Try a different or broader query."

search_tool = Tool.from_function( func=safe_search, name="Search", description="useful for when you need to answer questions about current events" )

#%% Wikipedia
    
from langchain_community.utilities import WikipediaAPIWrapper
from langchain_community.tools import WikipediaQueryRun
user_agent = "CIS438/1.0 (huaxia.rui@simon.rochester.edu)"
api_wrapper = WikipediaAPIWrapper( user_agent=user_agent, lang="en", load_max_docs=2 )
wiki_tool = WikipediaQueryRun(api_wrapper=api_wrapper)

#%% other community tools

from langchain_community.agent_toolkits.load_tools import load_tools
community_tools = load_tools( tool_names=["arxiv", "pubmed"] )

tools = [ search_tool, wiki_tool, *community_tools] # wiki_tool_with_retry,

#%%

class Report(BaseModel):
    """A final report to the user."""
    recommendation: Optional[str] = Field(
        description="The recommendation, either 'accept' or 'revise', in lower case. It should be 'revise' if critique has been provided.",
        default=None,
    )
    critique: Optional[str] = Field(
        description="A critique of the initial essay. If you think it needs to be revised, provide an actitonable feedback",
        default=None,
    )

class SystemState(MessagesState):
  topic: str
  article: str    
  report: Report
  rounds: Annotated[int, operator.add]

#%% Step 1: Submission
   
#author_llm = ChatOpenAI( model='simonbb', temperature=0.7, extra_body={"chat_template_kwargs": {"enable_thinking": False}},)
author_llm = ChatOpenAI( model="gpt-6.2-sol", max_tokens=4096, temperature=1)

author_prompt_template = "You are a hard-working student with access to multiple tools for an essay assignment."

author_agent = create_agent(author_llm, tools=tools, system_prompt=author_prompt_template )

def submission(state: SystemState):
  res = author_agent.invoke(state)
  article = res["messages"][-1].content
  author_message = ChatMessage( role="author", content=article )
  return { "article": article, "messages": author_message }

#%% Step 2: Review

#reviewer_llm = ChatOpenAI( model='simonbb', max_tokens=4096, temperature=0.7, extra_body={"chat_template_kwargs": {"enable_thinking": False}},)
reviewer_llm = ChatOpenAI( model="gpt-6.2-sol", max_tokens=4096, temperature=1)

reviewer_prompt_template = ChatPromptTemplate.from_messages( [
    ('system', "You are an AI assistant reviewing an article written by a student on the topic of {topic}. If you think the final article is ready to be published, simply reply with a recommendation of 'accept' without comment. On the other hand, if you think there are reasoning flaws or the facts used in the article might be incorrect, incomplete, or out of date, reply with a recommendation of 'revise' and provide a critique on how to improve the article."),
    ('human', "HERE IS THE ARTICLE:\n\n{article}\n")
    ])

review_chain = reviewer_prompt_template | reviewer_llm.with_structured_output(Report)

def review(state: SystemState):
    res = review_chain.invoke(state)
    feedback = ''
    if res.critique:
        feedback = res.critique
    reviewer_message = ChatMessage( role="reviewer", content=feedback )
    return { "report": res, "rounds": 1, "messages": reviewer_message }

#%% Step 3: Revise

"""
revision_prompt_template = (
    "You tried to write an excellent article on the topic of {topic} and you get feedback from an expert. Work on improving your article and incorporating the feedback. "
    "\nINITIAL ARTICLE:\n{article}\n\nFEEDBACK:\n{report}"
)
"""

revision_prompt_template = ("You are an AI assistant trying to improve an article based on feedback from a human expert. Work on improving the article and incorporating the feedback.")

revisor_agent = create_agent(author_llm, tools=tools, system_prompt=revision_prompt_template)

def revise(state: SystemState):
    messages = [ {"role": "user", "content": state['report'].critique}, {"role": "user", "content": state['article']} ]
    res = revisor_agent.invoke( {"messages": messages} )
    article = res["messages"][-1].content
    author_message = ChatMessage( role="author", content=article )
    return { "article": article, "messages": author_message }

#%%

def _should_end(state: SystemState, config: RunnableConfig) -> Literal["revise", END]:
    max_rounds = config["configurable"].get("max_rounds", 2)
    if state.get("report"):
        if state["report"].recommendation=='accept':
            return END
    if state.get("rounds", 1) >= max_rounds:
        return END
    return "revise"

builder = StateGraph(SystemState)
builder.add_node("submission", submission)
builder.add_node("revise", revise)
builder.add_node("review", review)

builder.add_edge(START, "submission")
builder.add_edge("submission", "review")
builder.add_conditional_edges("review", _should_end)
builder.add_edge("revise", "review")
graph = builder.compile()

from IPython.display import Image, display
display( Image(graph.get_graph().draw_mermaid_png()) )


def stream_values(initial_state):    
    for event in graph.stream( initial_state, stream_mode="values" ):
        event["messages"][-1].pretty_print()
    return event


def stream_updates(initial_state: str):
    for event in graph.stream(initial_state, stream_mode="updates"):        
        if "submission" in event:
            print("\n\n[Submission]\n\n")
            print( event["submission"]["article"] )
        elif "review" in event:
            print("\n\n[Review]\n\n")
            print( event["review"]["report"] )
        elif "revise" in event:
            print("\n\n[Revision]\n\n")
            print( event["revise"]["article"] )
    return event

#%%

topic = "current war in Iran"
topic = "metabolic flexibility"
topic = "history of Thailand"
topic = "latest findings about ozempic drug"
topic = "the data center buildout"
topic = "the 2026 midterm election"


initial_state = {
    "rounds": 0,
    "topic": topic,
    "messages": [
        HumanMessage(
            content=f"Write an essay about {topic}"
        )
    ]
}   

#%%
        
# final_state = stream_updates( initial_state)

final_state = stream_values( initial_state )