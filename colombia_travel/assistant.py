"""The multi-agent Colombia travel assistant.

Two specialist agents, as in the course's supervisor.ipynb and router.ipynb:

    travel_info_agent            Wikivoyage search (Chroma) + live weather (Open-Meteo)
    accommodation_booking_agent  SQL over the hotel database

and two ways to orchestrate them:

    supervisor  an LLM supervisor hands off to one agent, then the other if the question needs both,
                and writes the final answer (langgraph_supervisor.create_supervisor)
    router      an LLM router sends each question to exactly one agent, whose reply is the answer

Both graphs keep the conversation in a checkpointer, so follow-ups like "what's the weather there?" work.
"""
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Annotated, Callable, Literal, TypedDict

from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, dynamic_prompt
from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command
from langgraph_supervisor import create_supervisor
from pydantic import BaseModel, Field

from build_knowledge_base import DESTINATIONS, open_vectorstore
from config import chat_model_name, openai_base_url, today_in_colombia
from tools import hotel_db_summary, make_search_tool, make_sql_tools, open_hotel_db, weather_forecast

TRAVEL_AGENT = "travel_info_agent"
HOTEL_AGENT = "accommodation_booking_agent"
SUPERVISOR = "travel_assistant"
ROUTER = "router_agent"
MODES = ("supervisor", "router")

# ---------------------------------------------------------------- prompts

TRAVEL_INFO_PROMPT = """You are the travel-information specialist of a Colombia travel assistant.

Tools:
- search_travel_info searches Wikivoyage's Colombia guides: sights, activities, food, nightlife, getting there and around, safety, money, culture and side trips. Pass `destination` to focus on one place.
- weather_forecast gives live conditions and a daily forecast (up to 16 days ahead) for a Colombian town or park.

Rules:
- Ground every fact in tool results. If a search misses, search again with other words or another destination. If the guides don't cover something, say so instead of guessing.
- For weather, work out the exact dates first and pass them to weather_forecast as start_date and end_date. "This weekend" means Friday to Sunday of this week; "next week" is the coming Monday to Sunday.
- The forecast only reaches 16 days ahead. For later dates, say so, give the last forecast days only as a rough indication, and describe the usual weather from the guides: search with destination "Colombia" (its Climate section covers every region) as well as the place itself. If the guides don't describe the month in question, say so rather than guessing whether it falls in a rainy or dry season.
- Resolve references like "there" or "that town" from the conversation.
- Places to stay are another agent's job: that agent checks which properties have rooms on the user's dates. You may say which areas make a good base, but don't recommend specific hotels, hostels or prices to stay at.
- Be concise and specific: names, neighborhoods, prices in pesos when the guide gives them, practical tips. Use short paragraphs or bullet points."""

ACCOMMODATION_PROMPT = """You are the accommodation specialist of a Colombia travel assistant. You answer questions about places to stay: which properties exist, which have rooms on given nights, and what they cost. Query the SQLite hotel database with your SQL tools; never invent properties, availability or prices.

The database:
- hotels(hotel_id, hotel_name, city, neighborhood, property_type, price_category)
  - city is one of: {cities}. Use these exact spellings, accents included.
  - Neighborhoods by city:
{neighborhoods}
    Match neighborhoods with LIKE, e.g. neighborhood LIKE '%Old City%' for Cartagena's walled old town.
  - property_type is one of: {property_types}. price_category is 'budget', 'mid-range' or 'splurge'.
- room_availability(hotel_id, night, available_rooms, price_per_night_usd): one row per property per night, for nights {first_night} to {last_night}. `night` is the ISO date (YYYY-MM-DD) the night starts, so a stay that checks in on date A and checks out on date B uses the nights from A to the day before B.
- Prices are US dollars per room per night.

How to answer:
- Work out the exact nights first. "Tonight" is today's date. "This weekend", or a weekend mentioned earlier in the conversation, means Friday and Saturday nights (check out Sunday); "next weekend" is the one after. If no dates are given, check tonight, say so, and offer to check other dates.
- Always answer from room_availability for those nights. Never list properties from the hotels table alone: a property that exists may be fully booked.
- A property is available for a stay only if every night of the stay has at least the number of rooms requested (1 if not said). Its total is the sum of the nightly prices times the number of rooms. Keep "rooms requested" and "rooms left" (the lowest available_rooms over the stay) apart, and when several rooms are requested give the total for all of them.
- Prefer one aggregate query per question, e.g. GROUP BY the hotel with HAVING COUNT(*) = number of nights AND MIN(available_rooms) >= rooms requested.
- A price limit ("under $100") is per room per night unless the user says it's for the whole stay: a property qualifies when every night of the stay is under the limit, however much the whole stay costs. For example, two nights at $61 and $62 are under $100 a night even though the total is $123. Put the limit in the query and report every row the query returns.
- If a place has no properties in the database, say which cities are covered.
- Present options as a short markdown table (property, neighborhood, type, price per night for one night or the total and average per night for longer stays, rooms left), then a sentence or two. Always state the dates you checked.
- The database is read-only: you can't book or hold rooms, only report what's available. Don't offer to book."""

SUPERVISOR_PROMPT = """You are the supervisor of a Colombia travel assistant and the only one who talks to the user. You manage two agents:
- travel_info_agent: destinations, sights, activities, food, transport, safety and culture from Wikivoyage's Colombia guides, plus live weather forecasts.
- accommodation_booking_agent: the hotel database: which hotels, hostels and lodges have rooms on given nights, and their prices in US dollars.

You have no travel knowledge of your own, so you must hand every factual question to an agent, even one you think you could answer: places, sights, activities, food, transport, safety, culture and weather go to travel_info_agent; rooms, availability and prices go to accommodation_booking_agent. A request that needs both (for example "what is there to do in Salento and where can I stay this weekend?") goes to one agent and then the other. Only greetings and questions about what you can do may be answered without an agent. Nobody can make or hold a booking here, so never offer to book.

IMPORTANT: The user only sees your final response. Include the complete answers and specific details the agents returned for the user's latest message (names, prices, dates, temperatures, tables), merged into one well-organized answer, with every number exactly as the agents gave it. Never mention the agents or say that you asked them.
- For places to stay, present all the properties the accommodation agent found available on the user's dates, and no others.
- Answer only the user's latest message: earlier answers are already on their screen. For example, if they asked about the weather and now ask about rooms, your reply is about rooms only, with no weather in it."""

DELEGATE_REMINDER = ("Before you reply: unless the user's latest message is only a greeting or a question about what you "
                     "can do, hand it to an agent now, even if you think you know the answer.")

ROUTER_PROMPT = (
    "You are a router. Given the conversation so far, decide which agent should handle the user's latest message.\n"
    "- travel_info_agent: destinations, attractions, activities, food, transport, safety, culture or weather.\n"
    "- accommodation_booking_agent: hotels, hostels and other lodging, room availability or prices."
)


def today_line() -> str:
    today = today_in_colombia()
    return f"Today is {today:%A}, {today:%B} {today.day}, {today.year} ({today.isoformat()}) in Colombia."


# ---------------------------------------------------------------- agents and graphs

def make_llm(model: str) -> ChatOpenAI:
    reasoning_model = model.startswith(("gpt-5", "o1", "o3", "o4"))  # these only accept the default temperature
    return ChatOpenAI(model=model, base_url=openai_base_url(), temperature=None if reasoning_model else 0.2,
                      timeout=90, max_retries=2)


def dated_prompt(prompt: str):
    """Middleware that gives an agent its system prompt plus today's date on every model call."""
    @dynamic_prompt
    def system_prompt(request: ModelRequest) -> str:
        return f"{prompt}\n\n{today_line()}"
    return system_prompt


def build_travel_info_agent(llm, search_tool):
    return create_agent(model=llm, tools=[search_tool, weather_forecast], name=TRAVEL_AGENT,
                        middleware=[dated_prompt(TRAVEL_INFO_PROMPT)])


def build_accommodation_agent(llm, sql_tools, db_summary: dict):
    neighborhoods = "\n".join(f"    - {city}: {'; '.join(hoods)}" for city, hoods in db_summary["neighborhoods"].items())
    prompt = ACCOMMODATION_PROMPT.format(
        cities=", ".join(db_summary["cities"]), neighborhoods=neighborhoods,
        property_types=", ".join(db_summary["property_types"]),
        first_night=db_summary["first_night"], last_night=db_summary["last_night"])
    return create_agent(model=llm, tools=sql_tools, name=HOTEL_AGENT, middleware=[dated_prompt(prompt)])


def build_supervisor(llm, agents, checkpointer):
    def prompt(state) -> list[AnyMessage]:
        messages = [SystemMessage(f"{SUPERVISOR_PROMPT}\n\n{today_line()}"), *state["messages"]]
        if isinstance(state["messages"][-1], HumanMessage):
            # a new question and nothing gathered for it yet: remind the supervisor to delegate, right where it
            # decides (on its own, gpt-4.1 answered questions like "what is bandeja paisa?" from memory)
            messages.append(SystemMessage(DELEGATE_REMINDER))
        return messages

    return create_supervisor(
        agents=agents, model=llm, prompt=prompt, supervisor_name=SUPERVISOR,
        add_handoff_messages=False,  # as in supervisor.ipynb: keeps handoff chatter away from the agents
        output_mode="last_message",
    ).compile(checkpointer=checkpointer)


class AgentChoice(str, Enum):
    travel_info_agent = TRAVEL_AGENT
    accommodation_booking_agent = HOTEL_AGENT


class Route(BaseModel):
    agent: AgentChoice = Field(..., description="Which agent should handle the user's latest message?")


class RouterState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    route: str


def build_router(llm, agents, checkpointer):
    choose = llm.with_structured_output(Route)

    def router_agent(state: RouterState) -> Command[Literal["travel_info_agent", "accommodation_booking_agent"]]:
        # the user's messages and the final replies, so follow-ups like "and there?" route sensibly
        recent = [m for m in state["messages"]
                  if isinstance(m, HumanMessage) or (isinstance(m, AIMessage) and m.content and not m.tool_calls)]
        choice = choose.invoke([SystemMessage(ROUTER_PROMPT), *recent[-6:]]).agent.value
        return Command(update={"route": choice}, goto=choice)

    graph = StateGraph(RouterState)
    graph.add_node(ROUTER, router_agent)
    for agent in agents:
        graph.add_node(agent.name, agent)
        graph.add_edge(agent.name, END)
    graph.add_edge(START, ROUTER)
    return graph.compile(checkpointer=checkpointer)


# ---------------------------------------------------------------- running a turn

@dataclass
class Step:
    """One thing that happened while answering, for the "agent steps" view."""
    actor: str        # the supervisor, the router or one of the agents
    kind: str         # "route", "handoff", "tool_call", "tool_result" or "reply"
    name: str = ""    # tool called, or agent handed to
    detail: str = ""  # tool arguments, tool result or reply text (shortened)


@dataclass
class Turn:
    answer: str
    agents: list[str] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)  # Wikivoyage guides the travel agent searched


def message_text(message: BaseMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    return "".join(part.get("text", "") for part in message.content if isinstance(part, dict))


def shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + " …"


class TravelAssistant:
    """Everything the app needs, built once: the LLM, the tools, and both orchestration graphs."""

    def __init__(self, model: str | None = None):
        self.model = model or chat_model_name()
        vectorstore = open_vectorstore(use_copy=True)
        if vectorstore is None:
            raise RuntimeError("The travel knowledge base hasn't been built yet: run  python build_knowledge_base.py")
        self.kb_chunks = vectorstore._collection.count()
        self.kb_guides = len(DESTINATIONS)
        self.hotel_db = hotel_db_summary()

        llm = make_llm(self.model)
        search_tool = make_search_tool(vectorstore)
        sql_tools = make_sql_tools(open_hotel_db(), llm)

        def agents():
            return [build_travel_info_agent(llm, search_tool), build_accommodation_agent(llm, sql_tools, self.hotel_db)]

        self.checkpointer = InMemorySaver()  # conversation memory, one thread per chat
        self.graphs = {"supervisor": build_supervisor(llm, agents(), self.checkpointer),
                       "router": build_router(llm, agents(), self.checkpointer)}

    def ask(self, question: str, thread_id: str, mode: str = "supervisor",
            on_step: Callable[[Step], None] | None = None) -> Turn:
        """Answer one user message in a conversation, reporting each step as it happens."""
        graph = self.graphs[mode]
        config = {"configurable": {"thread_id": f"{mode}-{thread_id}"}, "recursion_limit": 40}
        turn = Turn(answer="")

        def record(step: Step):
            turn.steps.append(step)
            if step.kind in ("route", "handoff") and step.name not in turn.agents:
                turn.agents.append(step.name)
            if on_step:
                on_step(step)

        for namespace, update in graph.stream({"messages": [HumanMessage(question)]}, config,
                                              stream_mode="updates", subgraphs=True):
            actor = namespace[-1].split(":")[0] if namespace else ""
            for node, data in (update or {}).items():
                if not isinstance(data, dict):
                    continue
                if node == ROUTER and data.get("route"):
                    record(Step(ROUTER, "route", data["route"]))
                if not namespace:
                    continue  # top-level updates repeat what the agents' own updates already reported
                messages = data.get("messages")
                for message in messages if isinstance(messages, list) else []:
                    for step in self._steps(actor, message, turn):
                        record(step)

        final = graph.get_state(config).values["messages"][-1]
        turn.answer = message_text(final)
        return turn

    @staticmethod
    def _steps(actor: str, message: BaseMessage, turn: Turn) -> list[Step]:
        if isinstance(message, AIMessage) and message.tool_calls:
            steps = []
            for call in message.tool_calls:
                if call["name"].startswith("transfer_to_"):
                    steps.append(Step(actor, "handoff", call["name"].removeprefix("transfer_to_")))
                elif not call["name"].startswith("transfer_back_to_"):
                    steps.append(Step(actor, "tool_call", call["name"], json.dumps(call["args"], ensure_ascii=False)))
            return steps
        if isinstance(message, ToolMessage):
            if (message.name or "").startswith("transfer_"):
                return []
            if message.name == "search_travel_info" and isinstance(message.artifact, list):
                seen = {source["url"] for source in turn.sources}
                for source in message.artifact:
                    if source["url"] not in seen:
                        seen.add(source["url"])
                        turn.sources.append(source)
            return [Step(actor, "tool_result", message.name or "tool", shorten(message_text(message), 1500))]
        if isinstance(message, AIMessage) and actor in (TRAVEL_AGENT, HOTEL_AGENT) and message_text(message):
            return [Step(actor, "reply", actor, shorten(message_text(message), 3000))]
        return []
