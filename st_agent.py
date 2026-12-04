from simonbb.cis438.rag import multiRagBuilder # rag_router needs simonbb>=0.0.12, which won't install on Python 3.14

from dotenv import load_dotenv
load_dotenv( override=True ) # load environment variables from .env

import streamlit as st

from typing import Literal, get_args

import torch
def get_best_device(min_free_gb: float = 4.0) -> torch.device:
    if torch.cuda.is_available():
        free_bytes, _ = torch.cuda.mem_get_info()
        free_gb = free_bytes / (1024 ** 3)
        if free_gb >= min_free_gb:
            return torch.device("cuda")
    return torch.device("cpu")
device = get_best_device(min_free_gb=2.0)

from langchain_huggingface import HuggingFaceEmbeddings
embedding_model = HuggingFaceEmbeddings( model_name="BAAI/bge-large-en-v1.5", model_kwargs = {'device': device}, encode_kwargs = {'normalize_embeddings': False} )

import os
from pathlib import Path
store_path = Path(__file__).parent / 'chroma' # has both cis433 and cis438; ~/chroma only has cis438

from langchain_core.messages import ToolMessage
from langchain_core.load import dumps, loads
from langchain_core.tools import tool, Tool
from langchain.agents import create_agent
from langchain_openai import ChatOpenAI

from langsmith import Client
from langsmith.utils import LangSmithError

#llm = ChatOpenAI( model='simonbb', max_tokens=8192, temperature=0.7, extra_body={"chat_template_kwargs": {"enable_thinking": False}},)
llm = ChatOpenAI( model="gpt-6.2-sol", max_tokens=4096, temperature=1)
#%% Initialize tracing on LangSmith. Use @st.cache_resource to prevent rerun each time a user interacts

@st.cache_resource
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

Domain = Literal["cis433", "cis438", "cis000"] # collection name must match domain name
router_prompt = """ You need to decide which of the following domain based on the user query.
- cis433: choose this if the user mentions cis433, or any topic relating to machine learning and deep learning.
- cis438: choose this if the user mentions cis438, or any topic relating to agentic AI, langchain, or web application.
- cis000: choose this if the user mentions neither of the above.

Output only the domain listed above"""

# multiRagBuilder creates one MultiQueryRerankRetriever per domain (collection) itself
builder = multiRagBuilder( store_path, Domain, router_prompt, llm, embedding_model, reranker=None, k=3 )
subgraph = builder.compile()

@tool(return_direct=True)
def rag(query: str):
    """
    answer questions that require specific information about course logistics or specific course topics. 
    """
    final_state = subgraph.invoke( {'query':query} )
    return dumps(final_state) # serialize: lanchain object -> json string

from langchain_community.utilities import SerpAPIWrapper
serp = SerpAPIWrapper() # pip install google-search-results
search = Tool.from_function( func=serp.run, name="search", description="useful for when you need to answer questions about current events." )    
agent = create_agent( llm, tools=[rag, search] )

#%%

st.title( "Simon AI Course Guide" )

if "messages" not in st.session_state: # initialize chat history
    st.session_state.messages = []

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"]) # display chat messages from history on app rerun

if query := st.chat_input('Ask a question about our AI courses'):
    st.session_state.messages.append({"role": "user", "content": query})
    with st.chat_message("user"):
        st.markdown(query)
    with st.chat_message("assistant"):
        result = agent.invoke( {"messages": [{"role": "user", "content": query}]} )
        final_message = result['messages'][-1]
        if isinstance(final_message, ToolMessage):
            if final_message.name == "rag":
                content = loads( final_message.content ) # deserialize: json string -> langchain object
                answer = content['answer']                
                st.markdown( answer )
                if citations := content.get("documents", False):
                    with st.expander("View Retrieved Source Snippets"):
                        for i, citation in enumerate(citations, 1):
                            source = citation.metadata.get('source', 'Unknown')
                            page = citation.metadata.get('page', 'N/A')
                            st.markdown(f"**Snippet {i}** | Source: {source} | Page: {page}")
                            st.text_area(f"Content {i}", citation.page_content, height=150, label_visibility="collapsed")
                            st.divider()                            
            else: # search tool
                answer = final_message.content
                st.markdown( answer )
        else:
            answer = final_message.content
            st.markdown( answer )
                
    st.session_state.messages.append( {"role": "assistant", "content": answer} )