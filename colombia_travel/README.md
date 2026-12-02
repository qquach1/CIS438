# Colombia Travel Assistant

A Streamlit chat app for planning a trip around Colombia. It follows the same design as the course's
`supervisor.ipynb` and `router.ipynb`, but for Colombia instead of Hawaii: two LangChain agents, coordinated
by LangGraph.

| Agent | Tools | Data |
|---|---|---|
| `travel_info_agent` | `search_travel_info`, `weather_forecast` | 43 Wikivoyage guides in Chroma (1,090 sections); live forecasts from Open-Meteo |
| `accommodation_booking_agent` | SQL toolkit (list tables, schema, query, query checker) | `_sql_db/colombia_hotels.db`: 61 places to stay in 12 destinations, with nightly availability and prices from Dec 2026 to Dec 2027 |

Pick how the agents work together in the sidebar:

- **Supervisor** (default): a supervisor LLM hands the question to one agent, then the other if it needs both
  ("what is there to do in Salento, and where can I stay?"), and writes the answer.
- **Router**: a router LLM sends each question to exactly one agent, whose reply is the answer.

Both remember the conversation, so follow-ups like "what's the weather there?" work. Turn on
**Show agent steps** to watch the handoffs, tool calls and SQL queries.

The look is warm and bright: a cream, mango and sunflower theme (`.streamlit/config.toml`), a banner photo of
Cartagena, a **Discover Colombia** gallery of places and dishes whose cards ask about that place or dish, and a
postcard photo on each answer that names a pictured place or dish.

## Run it locally

From this folder:

```
pip install -r requirements.txt
streamlit run st_colombia.py
```

It needs Streamlit 1.57 or newer; the class JupyterHub server has 1.57, and the app was tested on 1.57 and 1.66.
The app reads `OPENAI_API_KEY` from the nearest `.env` file in this folder or any folder above it, so the
repository's `.env` works. It uses `gpt-4.1`; set `OPENAI_MODEL` in `.env` to try another model.
`gpt-4.1-mini` is cheaper, but in testing it dropped matching hotels when applying per-night price limits
(it compared the limit with the total for the whole stay). The sidebar shows the model and the server the
app sends questions to.

## Run it on the class JupyterHub server

The `.env` in your home folder on the class server points at the class LLM server (the one serving `simonbb`
for the notebooks), which doesn't have `gpt-4.1` or OpenAI's embeddings. Questions then fail with a 404
(`NotFoundError ... {'detail': 'Not Found'}`). Give the app its own settings:

1. Upload this folder to your home folder, for example as a zip, and unzip it.
2. In the `colombia_travel` folder, create a file named `.env` with your own OpenAI key:
   ```
   OPENAI_API_KEY=sk-...
   OPENAI_BASE_URL=https://api.openai.com/v1
   ```
   The app reads the `.env` nearest to it, so this one wins over the home folder's.
3. In a terminal, from that folder: `streamlit run st_colombia.py`

The class server is shared, and its administrators can read files in your home folder. Make the file readable
only by you (`chmod 600 .env`), and consider a separate OpenAI key with a spending limit.

## Deploy on Streamlit Community Cloud

1. Push the repository to GitHub. `.env` is gitignored, so your key stays local.
2. On [share.streamlit.io](https://share.streamlit.io), choose **Create app**, pick the repository and branch, and
   set the main file path to `colombia_travel/st_colombia.py`.
3. Under **Advanced settings**, choose Python 3.12 and paste this into **Secrets**:
   ```
   OPENAI_API_KEY = "sk-..."
   ```
4. Deploy. Packages come from `colombia_travel/requirements.txt`. The hotel database and the knowledge base ship
   in this folder; if either is missing, the app builds it on first start (the knowledge base takes a few minutes).

## Rebuild the data

```
python build_hotels_db.py                    # nights 2026-12-01 to 2027-12-31
python build_hotels_db.py --start 2027-06-01 --end 2028-06-30
python build_knowledge_base.py --rebuild     # re-embed the downloaded guides
python build_knowledge_base.py --refresh     # download the guides from Wikivoyage again, then re-embed
```

To cover another destination, add its Wikivoyage page to `DESTINATIONS` in `build_knowledge_base.py`, and its
places to stay to `HOTELS` in `build_hotels_db.py`.

## Files

| File | What it does |
|---|---|
| `st_colombia.py` | Streamlit front end: banner, chat, example questions, photo gallery, sidebar, agent steps |
| `photos.py` | The photos (with credits), which photo goes with an answer, and the banner and card HTML |
| `css.py` | Styles for the banner, photo cards and postcards |
| `.streamlit/config.toml` | The warm Colombian theme: colors, fonts and rounded corners |
| `assistant.py` | The two agents, the supervisor and router graphs, and the prompts |
| `tools.py` | Wikivoyage search, Open-Meteo weather, and the read-only SQL tools |
| `config.py` | API key loading (`.env` or Streamlit secrets), model names, data paths |
| `build_hotels_db.py` | Builds `_sql_db/colombia_hotels.db` |
| `build_knowledge_base.py` | Downloads the Wikivoyage guides and builds the Chroma store in `chroma/` |

## Notes

- The places to stay are real ones listed in the Wikivoyage guides' Sleep sections. Their availability and
  prices are generated demo data (higher over Christmas and New Year, Holy Week, the mid-year school break and
  weekends), not live rates, and nothing can be booked.
- The hotel database is opened read-only, so no SQL an agent writes can change it.
- Unlike the notebooks, the knowledge base uses OpenAI embeddings (`text-embedding-3-small`) instead of
  `BAAI/bge-large-en-v1.5`, so the app doesn't need PyTorch and fits on Streamlit Community Cloud.
- On Streamlit 1.57 the terminal may show `RuntimeError: Expected ASGI message 'http.response.start', but got
  'http.response.body'` while the page loads. It comes from Streamlit's own web server (a one-line app logs it
  too) and doesn't affect the app.
- Travel guide text © Wikivoyage contributors, CC BY-SA 4.0.
- The photos are on Wikimedia Commons under free licenses (public domain, CC BY or CC BY-SA). They load from
  Wikimedia's servers rather than being stored here, and the app credits each one (**Photo credits** under the
  gallery, and a credit line under each postcard). The fonts load from Google Fonts.
