import os
os.chdir(os.path.dirname(os.path.abspath(__file__)))

from pathlib import Path

from dotenv import load_dotenv
load_dotenv() # load environment variables from .env

from typing import Literal
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph, MessagesState

from langsmith import Client
from langsmith.utils import LangSmithError

from langchain_openai import ChatOpenAI
#llm = ChatOpenAI( model='simonbb', max_tokens=8192, temperature=0.7, extra_body={"chat_template_kwargs": {"enable_thinking": False}},)
llm = ChatOpenAI( model="gpt-6.2-sol", max_tokens=4096, temperature=1)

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

#%%

generation_prompt = SystemMessage(
    "You are an essay assistant tasked with writing excellent 3-paragraph essays. Generate the best essay possible for the user's request."
    " If critiques are provided, respond with a revised version of your previous attempts." )

reflection_prompt = SystemMessage(
    "You are a teacher grading an essay submission. Generate critique and recommendations for the user's submission."
    " Provide detailed recommendations, including requests for length, depth, style, etc." )

#%%
    
def generate(state: MessagesState) -> MessagesState:
    answer = llm.invoke( [generation_prompt] + state["messages"] )
    return {"messages": [answer]}

"""
Invert the messages to get the LLM to reflect on its own output.
A sequence of many messages from the same participant results in poor performance because dialogue-tuned LLMs are trained on pairs of human-AI messages.
"""
def reflect(state: MessagesState) -> MessagesState:    
    cls_map = {AIMessage: HumanMessage, HumanMessage: AIMessage}    
    inverted = [reflection_prompt, state["messages"][0]] + [ # 1st message is the original user request. Hold it the same for all nodes
        cls_map[msg.__class__](content=msg.content) for msg in state["messages"][1:]
    ]
    res = llm.invoke(inverted)    
    return {"messages": [HumanMessage(content=res.content)]} # Treat the output as human feedback to trick the generator

def should_continue(state: MessagesState) -> Literal['reflect', END]:
    if len(state["messages"]) > 2:       
        return END  # End after 2 iterations, each with 2 messages
    else:
        return "reflect"

builder = StateGraph(MessagesState)
builder.add_node("generate", generate)
builder.add_node("reflect", reflect)
builder.add_edge(START, "generate")
builder.add_conditional_edges("generate", should_continue)
builder.add_edge("reflect", "generate")

graph = builder.compile()
   
from IPython.display import Image, display
display( Image(graph.get_graph().draw_mermaid_png()) )

#%%

topic = "the obesity epidemic in the U.S."
topic = "the digestive system cancer risk factors"
topic = "the 2026 midterm election"

initial_state = {
    "messages": [
        HumanMessage(
            content=f"Write an essay about {topic}"
        )
    ]
}  

#%%

result = graph.invoke( initial_state )
_ = [ message.pretty_print() for message in result["messages"] ]

#%% stream_mode="updates": Emit only the node or task names and updates returned by the nodes or tasks after each step.
for event in graph.stream(initial_state, stream_mode="updates"):
    message_type = "generate" if "generate" in event else "reflect"
    event[message_type]["messages"][-1].pretty_print()
    
#%% stream_mode="values": Emit all values in the state after each step

for event in graph.stream( initial_state, stream_mode="values" ):
    event["messages"][-1].pretty_print()    
    
final_state = event["messages"]