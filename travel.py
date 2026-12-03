import os
os.chdir(os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv( override=True ) # load environment variables from .env

from pathlib import Path
import uuid

import asyncio
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from typing import Annotated, TypedDict, Any, List, Dict
from enum import Enum
from pydantic import BaseModel, Field

from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langchain_core.tools import tool
from langchain.agents import create_agent

from langchain.messages import AnyMessage

from langgraph.graph.message import add_messages
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from langchain_community.document_loaders import AsyncHtmlLoader
from langchain_community.utilities.sql_database import SQLDatabase
from langchain_community.agent_toolkits import SQLDatabaseToolkit

#%% llm & chroma

from langchain_openai import ChatOpenAI
#llm = ChatOpenAI( model='simonbb', temperature=0.7, extra_body={"chat_template_kwargs": {"enable_thinking": False}},)
llm = ChatOpenAI( model="gpt-6.2-sol", max_tokens=4096, temperature=1)

import torch
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

from langchain_huggingface import HuggingFaceEmbeddings
embedding_model = HuggingFaceEmbeddings( model_name="BAAI/bge-large-en-v1.5", model_kwargs = {'device': device}, encode_kwargs = {'normalize_embeddings': False} )

from langchain_chroma import Chroma
import chromadb

store_path = Path.cwd() / 'chroma'
print (store_path)
chroma_client = chromadb.PersistentClient( path=store_path )

#%% travel info tool

collection_name = 'hawaii'
destinations = [ "Hilo", "Kailua-Kona", "Waimea" ]

async def build_vstore( destinations, chroma_client, collection_name, drop_if_exists=False ):
    """Download WikiVoyage pages and create a Chroma vector store."""
    urls = [f"https://en.wikivoyage.org/wiki/{town}" for town in destinations]
    loader = AsyncHtmlLoader(urls)
    print("Downloading destination pages ...")
    docs = await loader.aload()
    splitter = RecursiveCharacterTextSplitter(chunk_size=1024, chunk_overlap=128)
    chunks = splitter.split_documents(docs)
    print(f"Embedding {len(chunks)} chunks ...")
    retriever = Chroma.from_documents(
        chunks,
        embedding=embedding_model,
        persist_directory=str(store_path),
        collection_name=collection_name
    ).as_retriever()
    return retriever
# build vector store once
try:
    collection = chroma_client.get_collection(name=collection_name)
    print(f'Use existing collection {collection_name}.')
    retriever = Chroma(
        client=chroma_client,
        collection_name=collection.name,
        embedding_function=embedding_model,
        create_collection_if_not_exists=False,  # Ensures it strictly uses the existing collection
    ).as_retriever()
except chromadb.errors.NotFoundError:
    print(f'Building collection {collection_name}...')
    retriever = asyncio.run( build_vstore( destinations, chroma_client, collection_name ) )    

@tool(description="Search travel information about destinations in the Island of Hawaii.")
def search_travel_info(query: str) -> str:
    """Search embedded WikiVoyage content for information about destinations in the Island of Hawaii."""
    print(f'search_travel_info() invoked() with query={query}')
    docs = retriever.invoke(query)
    top = docs[:4] if isinstance(docs, list) else docs
    return "\n---\n".join(d.page_content for d in top)

#%% Weather forecast tool

MCP_URL = "https://simonbb.com/app/weather/" # The trailing slash is needed because web servers and reverse proxies treat URLs with and without a trailing slash as two different types of resources
transport = StreamableHttpTransport( url=MCP_URL )
async def get_weather_async(location: str):   
    async with Client(transport) as client:
        result = await client.call_tool( "get_weather_conditions", {"location": location} )
        return result.data
@tool
def weather_forecast(location: str):
    """Get current weather conditions for a specified location."""
    print(f'weather_forecast() invoked() with location={location}')
    return asyncio.run(get_weather_async(location))

#%% Guardrail

GUARDRAIL_SYSTEM_PROMPT = ( 
    """You are a strict classifier. Given the user's last message, respond with whether it is travel-related. 
    Travel-related queries include destinations, attractions, lodging (hotels/BnBs), room availability, prices, or weather in the Big Island in Hawaii. 
    Only accept travel-related questions covering the Big Island of Hawaii,
    Reject any question not about the Big Island."""
)

GUARDRAIL_REFUSAL_PROMPT = ( 
    """You can only help with travel-related questions (destinations, attractions, lodging, prices, availability, or weather in the Big Island in Hawaii). 
    The user's request is not travel-related. Or it might be a travel related question but not focusing on the Big Island of Hawaii. 
    Politely refuse and briefly explain what topics you can help with."""
)
GUARDRAIL_REFUSAL_MESSAGE = "I can only help with travel-related questions about the Big Island of Hawaii, such as destinations, attractions, lodging, prices, availability, or weather there. Let me know if you need assistance with those!"

class GuardrailDecision(BaseModel):
    is_travel: bool = Field(...,
        description=("True if the user question is about travel information: destinations, attractions, lodging (hotels/BnBs), prices, availability, or weather in Kona/Hilo/Big Island/Hawaii.") )
    reason: str = Field(..., 
        description="Brief justification for the decision.")

llm_guardrail = llm.with_structured_output( GuardrailDecision )

#%% travel_info_agent with guardrail

from langchain.agents.middleware import before_model
# Use the @before_model decorator to dynamically register it as agent middleware
@before_model(can_jump_to=["end"])
def pre_model_guardrail(state: dict[str, Any], runtime: Any) -> dict[str, Any] | Command | None:
    messages = state.get("messages", [])
    last_msg = messages[-1] if messages else None    
    if not isinstance(last_msg, HumanMessage):
        return None
    user_input = last_msg.content
    classifier_messages = [
        SystemMessage(content=GUARDRAIL_SYSTEM_PROMPT),
        HumanMessage(content=user_input),
    ]    
    decision = llm_guardrail.invoke(classifier_messages)    
    if decision.is_travel: # guardrail test passed
        return None # Returning None or an empty dict leaves the existing state and LLM flow intact
   
    refusal = AIMessage( content=f'{decision.reason}\n{GUARDRAIL_REFUSAL_MESSAGE}' )
    return {        
        "messages": [refusal],
        "jump_to": "end",
    }

travel_info_agent = create_agent(
    model = llm,
    name="travel_info_agent",
    tools = [search_travel_info, weather_forecast],
    middleware=[pre_model_guardrail],
    system_prompt="You are a helpful assistant that can search travel information and get the weather forecast. Only use the tools to find the information you need (including town names).",
)

#%% accommodation_booking_agent

db_path = Path("_sql_db/hawaii_hotels.db").resolve()
print (db_path)
hotel_db = SQLDatabase.from_uri(f"sqlite:///{db_path.as_posix()}")
hotel_db_toolkit = SQLDatabaseToolkit( db=hotel_db, llm=llm ).get_tools() # SQLDatabaseToolkit for Hotel Booking (SQLite)

class BnBOffer(TypedDict): # Define the return type of the BnB availability tool
    bnb_id: int
    bnb_name: str
    town: str
    available_rooms: int
    price_per_room: float

class BnBBookingService: # Define the BnB availability tool
    @staticmethod
    def get_offers_near_town(town: str, num_rooms: int) -> List[BnBOffer]: # Call the BnB booking service to get the offers        
        mock_bnb_offers = [ # Mocked REST API response: multiple BnBs per destination
            # Kona
            {"bnb_id": 1, "bnb_name": "Seaside BnB", "town": "Kona", "available_rooms": 3, "price_per_room": 80.0},
            {"bnb_id": 2, "bnb_name": "Surfside Guesthouse", "town": "Kona", "available_rooms": 2, "price_per_room": 85.0},            
            {"bnb_id": 3, "bnb_name": "Harbour View BnB", "town": "Kona", "available_rooms": 4, "price_per_room": 78.0},
            {"bnb_id": 4, "bnb_name": "Seafarer's Rest", "town": "Kona", "available_rooms": 1, "price_per_room": 90.0},            
            {"bnb_id": 5, "bnb_name": "Garden Gate BnB", "town": "Kona", "available_rooms": 2, "price_per_room": 82.0},
            # Hilo
            {"bnb_id": 6, "bnb_name": "Coastal Cottage BnB", "town": "Hilo", "available_rooms": 3, "price_per_room": 88.0},
            {"bnb_id": 7, "bnb_name": "Penzance Pier BnB", "town": "Hilo", "available_rooms": 2, "price_per_room": 95.0},
            {"bnb_id": 8, "bnb_name": "Cornish Charm BnB", "town": "Hilo", "available_rooms": 3, "price_per_room": 87.0},
            {"bnb_id": 9, "bnb_name": "Camborne BnB", "town": "Hilo", "available_rooms": 2, "price_per_room": 75.0},
            {"bnb_id": 10, "bnb_name": "Rose Cottage BnB", "town": "Hilo", "available_rooms": 2, "price_per_room": 79.0},
        ]
        return [offer for offer in mock_bnb_offers if offer["town"].lower() == town.lower() and offer["available_rooms"] >= num_rooms]

@tool(description="Check BnB room availability and price for a destination in the Big Island.")
def check_bnb_availability(destination: str, num_rooms: int) -> List[Dict]:
    """Check BnB room availability and price for the requested destination and number of rooms."""
    print(f'check_bnb_availability() invoked() with destination={destination} and num_rooms={num_rooms}')
    offers = BnBBookingService.get_offers_near_town(destination, num_rooms)
    if not offers:
        return [{"error": f"No available BnBs found in {destination} for {num_rooms} rooms."}]
    return offers

accommodation_booking_agent = create_agent(
    model=llm,
    tools= hotel_db_toolkit + [check_bnb_availability],
    system_prompt="You are a helpful assistant that can check hotel and BnB room availability and price for a destination in the Big Island of Hawaii. You can use the tools to get the information you need. If the users does not specify the accommodation type, you should check both hotels and BnBs." )

#%% Router with guardrail

class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]

class AgentType(str, Enum):
    travel_info_agent = "travel_info_agent"
    accommodation_booking_agent = "accommodation_booking_agent"

class AgentTypeOutput(BaseModel): 
    agent: AgentType = Field(..., description="Which agent should handle the query?")

llm_router = llm.with_structured_output( AgentTypeOutput )

ROUTER_SYSTEM_PROMPT = (
    """You are a router. Given the following user message, decide if it is a travel information question (about destinations, attractions, or general travel info) 
    or an accommodation booking question (about hotels, BnBs, room availability, or prices).    
    - If it is a travel information question, respond with 'travel_info_agent'.
    - If it is an accommodation booking question, respond with 'accommodation_booking_agent'.
    """
)

def router_agent_node(state: AgentState) -> Command[AgentType]:
    """Router node: decides which agent should handle the user query."""
    messages = state["messages"] 
    last_msg = messages[-1] if messages else None 
    if isinstance(last_msg, HumanMessage):
        user_input = last_msg.content         
        classifier_messages = [ # Guardrail classification at routing time
            SystemMessage(content=GUARDRAIL_SYSTEM_PROMPT),
            HumanMessage(content=user_input),
        ]
        decision = llm_guardrail.invoke( classifier_messages )
        if not decision.is_travel:            
            refusal_text = "Sorry, I can only help with travel-related questions (destinations, attractions, lodging, prices, availability, or weather in Kona/Hilo/Big Island/Hawaii.)."
            return Command(
                update={"messages": [AIMessage(content=refusal_text)]},
                goto="guardrail_refusal",
            )
        router_messages = [ 
            SystemMessage(content=ROUTER_SYSTEM_PROMPT),
            HumanMessage(content=user_input)
        ]
        router_response = llm_router.invoke(router_messages) 
        agent_name = router_response.agent.value 
        return Command(update=state, goto=agent_name)     
    return Command(update=state, goto=AgentType.travel_info_agent) 


def guardrail_refusal_node(state: AgentState):
    return {} # The guardrail refusal node is a no-op node that is used to shortcut to END 

graph = StateGraph(AgentState) 
graph.add_node("router_agent", router_agent_node) 
graph.add_node("travel_info_agent", travel_info_agent) 
graph.add_node("accommodation_booking_agent", accommodation_booking_agent) 
graph.add_node("guardrail_refusal", guardrail_refusal_node)

graph.add_edge("travel_info_agent", END) 
graph.add_edge("accommodation_booking_agent", END) 
graph.add_edge("guardrail_refusal", END)
graph.set_entry_point("router_agent") 

checkpointer = InMemorySaver() 
travel_assistant = graph.compile( checkpointer=checkpointer )

def chat_loop():
    thread_id=uuid.uuid1()
    print(f'Thread ID: {thread_id}') 
    config={ "configurable": {"thread_id": thread_id} }
    print("Travel Assistant (type 'exit' to quit)")
    while True:
        user_input = input("You: ").strip()
        if user_input.lower() in {"exit", "quit", "bye"}:
            break
        state = { "messages": [HumanMessage(content=user_input)] }
        result = travel_assistant.invoke(state, config=config)
        response_msg = result["messages"][-1]
        print( f"Assistant: {response_msg.content}\n" )

#%%
if __name__ == "__main__":
    chat_loop()
else:
    #%%
    query = 'What is the current weather in Rochester?'
    query = 'Travel advice on Lisbon'
    response = travel_info_agent.invoke( {"messages": [("user", query)]} )
    messages = response['messages']
    messages[-1].pretty_print()