#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the Chroma knowledge base the travel-info agent searches.

    python build_knowledge_base.py            # build it if it isn't there yet
    python build_knowledge_base.py --rebuild  # drop the collection and build it again
    python build_knowledge_base.py --refresh  # same, but download the guides again first

Downloads the Wikivoyage guides for Colombian destinations as plain text through the MediaWiki API
(cached in .wikivoyage_cache), splits every guide by section (See, Do, Eat, Sleep, Stay safe, ...),
and stores the chunks in ./chroma with OpenAI embeddings. Each chunk starts with
"<destination> › <section>" so a search hit says where it came from. Wikivoyage text is CC BY-SA.
"""
import argparse
import atexit
import re
import shutil
import tempfile
import time
import unicodedata
from functools import cache
from pathlib import Path
from urllib.parse import quote

import requests
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from config import APP_DIR, CHROMA_DIR, COLLECTION_NAME, EMBEDDING_MODEL, load_settings, openai_base_url

USER_AGENT = "ColombiaTravelAssistant/1.0 (educational project)"
API_URL = "https://en.wikivoyage.org/w/api.php"

# (Wikivoyage page title, destination used to filter searches, label shown at the top of each chunk)
DESTINATIONS = [
    ("Colombia", "Colombia", "Colombia (country overview)"),
    ("Bogotá", "Bogotá", "Bogotá"),
    ("Bogotá/La Candelaria", "Bogotá", "Bogotá – La Candelaria"),
    ("Bogotá/Santa Fé", "Bogotá", "Bogotá – Santa Fé"),
    ("Bogotá/Chapinero-Zona G", "Bogotá", "Bogotá – Chapinero and Zona G"),
    ("Bogotá/Zona Rosa", "Bogotá", "Bogotá – Zona Rosa"),
    ("Bogotá/Parque 93", "Bogotá", "Bogotá – Parque 93"),
    ("Bogotá/Usaquén", "Bogotá", "Bogotá – Usaquén"),
    ("Bogotá/Teusaquillo-Salitre", "Bogotá", "Bogotá – Teusaquillo and Salitre"),
    ("Zipaquirá", "Zipaquirá", "Zipaquirá"),
    ("Villa de Leyva", "Villa de Leyva", "Villa de Leyva"),
    ("Medellín", "Medellín", "Medellín"),
    ("Guatape", "Guatapé", "Guatapé"),
    ("Jardín", "Jardín", "Jardín"),
    ("Zona Cafetera", "Coffee Region", "Coffee Region (Zona Cafetera)"),
    ("Salento", "Salento", "Salento"),
    ("Manizales", "Manizales", "Manizales"),
    ("Pereira", "Pereira", "Pereira"),
    ("Armenia (Colombia)", "Armenia", "Armenia"),
    ("Cali", "Cali", "Cali"),
    ("Popayán", "Popayán", "Popayán"),
    ("San Agustin", "San Agustín", "San Agustín"),
    ("Villavieja", "Tatacoa Desert", "Tatacoa Desert (Villavieja)"),
    ("Cartagena (Colombia)", "Cartagena", "Cartagena"),
    ("Islas del Rosario", "Rosario Islands", "Rosario Islands (Islas del Rosario)"),
    ("Santa Cruz de Mompox", "Mompox", "Mompox (Santa Cruz de Mompox)"),
    ("Barranquilla", "Barranquilla", "Barranquilla"),
    ("Santa Marta", "Santa Marta", "Santa Marta"),
    ("Taganga", "Taganga", "Taganga"),
    ("Minca", "Minca", "Minca"),
    ("Tayrona National Park", "Tayrona National Park", "Tayrona National Park"),
    ("Ciudad Perdida de Teyuna", "Ciudad Perdida", "Ciudad Perdida (Lost City)"),
    ("Palomino", "Palomino", "Palomino"),
    ("Cabo de la Vela", "Cabo de la Vela", "Cabo de la Vela"),
    ("Punta Gallinas", "Punta Gallinas", "Punta Gallinas"),
    ("Barichara", "Barichara", "Barichara"),
    ("San Gil", "San Gil", "San Gil"),
    ("Bucaramanga", "Bucaramanga", "Bucaramanga"),
    ("La Macarena", "Caño Cristales", "Caño Cristales (La Macarena)"),
    ("Leticia", "Leticia", "Leticia (Amazon)"),
    ("San Andrés", "San Andrés", "San Andrés"),
    ("Providencia", "Providencia", "Providencia"),
    ("Capurganá", "Capurganá", "Capurganá"),
]

HEADING = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$")
CACHE_DIR = APP_DIR / ".wikivoyage_cache"


def slug(title: str) -> str:
    """'Bogotá/La Candelaria' -> 'Bogota-La-Candelaria'"""
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"[^0-9A-Za-z]+", "-", ascii_title).strip("-")


def page_url(title: str) -> str:
    return "https://en.wikivoyage.org/wiki/" + quote(title.replace(" ", "_"), safe="/()")


def fetch_plain_text(title: str, session: requests.Session, refresh: bool = False, attempts: int = 6) -> str:
    """A guide's plain text. Downloads are cached in .wikivoyage_cache so a rebuild doesn't fetch them again."""
    cache_file = CACHE_DIR / f"{slug(title)}.txt"
    if cache_file.exists() and not refresh:
        return cache_file.read_text(encoding="utf-8")

    params = {"action": "query", "titles": title, "redirects": 1, "prop": "extracts", "explaintext": 1,
              "exsectionformat": "wiki", "format": "json", "formatversion": 2}
    for attempt in range(1, attempts + 1):
        try:
            resp = session.get(API_URL, params=params, timeout=30)
            if resp.status_code == 429 and attempt < attempts:  # rate limited: wait as long as the server asks
                time.sleep(float(resp.headers.get("Retry-After") or 15 * attempt))
                continue
            resp.raise_for_status()
            break
        except requests.ConnectionError:
            if attempt == attempts:
                raise
            time.sleep(5 * attempt)
    page = resp.json()["query"]["pages"][0]
    if page.get("missing"):
        raise ValueError(f"Wikivoyage has no page called {title!r}")
    text = page.get("extract", "")
    CACHE_DIR.mkdir(exist_ok=True)
    cache_file.write_text(text, encoding="utf-8")
    time.sleep(1.0)  # be gentle with the Wikimedia API
    return text


def split_sections(text: str) -> list[tuple[str, str]]:
    """[(section path, body)] in page order; the text before the first heading is the 'Overview'."""
    sections, path, body = [], ["Overview"], []

    def flush():
        content = re.sub(r"\n{3,}", "\n\n", "\n".join(body)).strip()
        if len(content) >= 40:  # skip headings with nothing but a sub-heading under them
            sections.append((" › ".join(path), content))

    for line in text.splitlines():
        match = HEADING.match(line.strip())
        if match:
            flush()
            body = []
            depth = len(match.group(1)) - 2  # "==" is a top-level section, "===" one level down, ...
            path = path[:depth] + [match.group(2)]
        else:
            body.append(line.rstrip())
    flush()
    return sections


def guide_documents(title: str, destination: str, label: str, text: str) -> list[Document]:
    splitter = RecursiveCharacterTextSplitter(chunk_size=1200, chunk_overlap=150)
    docs = []
    for section, body in split_sections(text):
        for chunk in splitter.split_text(body):
            docs.append(Document(
                page_content=f"{label} › {section}\n{chunk}",
                metadata={"destination": destination, "label": label, "section": section,
                          "title": title, "source": page_url(title)},
            ))
    return docs


@cache
def working_copy() -> Path:
    """A private copy of the store for this process. Chroma writes bookkeeping rows to chroma.sqlite3 even when
    it only reads, so the app searches a copy and the committed files in chroma/ stay unchanged."""
    copy = Path(tempfile.mkdtemp(prefix="colombia-chroma-"))
    shutil.copytree(CHROMA_DIR, copy, dirs_exist_ok=True)
    atexit.register(shutil.rmtree, copy, ignore_errors=True)
    return copy


def open_vectorstore(create: bool = False, use_copy: bool = False):
    """The Chroma collection, or None when it hasn't been built (and create is False).

    use_copy opens working_copy() instead of chroma/ itself, for searching without touching the committed files.
    """
    import chromadb
    from chromadb.config import Settings
    from langchain_chroma import Chroma
    from langchain_openai import OpenAIEmbeddings

    if not (CHROMA_DIR / "chroma.sqlite3").exists() and not create:
        return None
    path = working_copy() if use_copy and not create else CHROMA_DIR
    client = chromadb.PersistentClient(path=str(path), settings=Settings(anonymized_telemetry=False))
    exists = COLLECTION_NAME in [c.name for c in client.list_collections()]
    if not exists and not create:
        return None
    return Chroma(client=client, collection_name=COLLECTION_NAME,
                  embedding_function=OpenAIEmbeddings(model=EMBEDDING_MODEL, base_url=openai_base_url()),
                  create_collection_if_not_exists=create)


def build_knowledge_base(rebuild: bool = False, refresh: bool = False, progress=print) -> int:
    """Download, chunk and embed every guide. Returns the number of chunks stored."""
    if not rebuild and (store := open_vectorstore()) is not None and store._collection.count():
        progress(f"Collection '{COLLECTION_NAME}' already has {store._collection.count()} chunks (use --rebuild).")
        return store._collection.count()

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    docs = []
    for title, destination, label in DESTINATIONS:
        text = fetch_plain_text(title, session, refresh=refresh)
        page_docs = guide_documents(title, destination, label, text)
        docs.extend(page_docs)
        progress(f"  {title}: {len(text):,} characters -> {len(page_docs)} chunks")

    store = open_vectorstore(create=True)
    if rebuild:
        store.reset_collection()
    ids = [f"{slug(d.metadata['title'])}-{i:04d}" for i, d in enumerate(docs)]
    for start in range(0, len(docs), 500):
        store.add_documents(docs[start:start + 500], ids=ids[start:start + 500])
    progress(f"Stored {len(docs)} chunks from {len(DESTINATIONS)} guides in {CHROMA_DIR} "
             f"(collection '{COLLECTION_NAME}', {EMBEDDING_MODEL}).")
    return len(docs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rebuild", action="store_true", help="drop the collection and build it again")
    parser.add_argument("--refresh", action="store_true", help="download the guides again instead of using the cache")
    args = parser.parse_args()
    if not load_settings():
        raise SystemExit("OPENAI_API_KEY is not set: add it to a .env file (see README.md).")
    build_knowledge_base(rebuild=args.rebuild or args.refresh, refresh=args.refresh)
