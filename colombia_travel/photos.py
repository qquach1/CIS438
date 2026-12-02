"""Photos of Colombia for the app: the banner, the places and food gallery, and a postcard on each answer.

Every photo is on Wikimedia Commons under a free license and loads straight from Wikimedia's servers,
so none are stored in the repo. The app credits each one under the gallery and under each postcard.
"""
import html
from dataclasses import dataclass
from functools import cache

THUMBS = "https://thumb.wikimedia.org/wikipedia/commons/thumb/"
FILES = "https://commons.wikimedia.org/wiki/File:"


@dataclass(frozen=True)
class Photo:
    key: str
    name: str              # big text on the card
    tagline: str           # small text on the card
    image: str             # thumbnail URL
    page: str              # Commons file page (source and full credits)
    artist: str
    license: str
    license_url: str       # empty for public domain
    alt: str
    question: str = ""     # what "Ask about ..." sends to the assistant
    destinations: tuple[str, ...] = ()  # knowledge-base destinations the photo shows
    keywords: tuple[str, ...] = ()      # other words that bring it up as an answer's postcard

    def credit_markdown(self) -> str:
        license = f"[{self.license}]({self.license_url})" if self.license_url else self.license.lower()
        return f"[{self.name}]({self.page}) by {self.artist}, {license}"


HERO = Photo(
    "hero", "Cartagena street", "", THUMBS + "0/00/Cartagena%2C_Colombia_Street_Scene_%2824315338256%29.jpg/"
    "1280px-Cartagena%2C_Colombia_Street_Scene_%2824315338256%29.jpg",
    FILES + "Cartagena,_Colombia_Street_Scene_(24315338256).jpg", "Joe Ross", "CC BY-SA 2.0",
    "https://creativecommons.org/licenses/by-sa/2.0",
    "Flower-covered balconies, yellow walls and a Colombian flag on a street in Cartagena's old town")

PLACES = [
    Photo("cartagena", "Cartagena", "Balconies of the walled city",
          THUMBS + "8/84/Calle_de_San_agustin.JPG/500px-Calle_de_San_agustin.JPG",
          FILES + "Calle_de_San_agustin.JPG", "Einer Rivera", "Public domain", "",
          "Wooden balconies with flowers on Calle San Agustín, with the cathedral tower behind",
          "What should I see and do in Cartagena's old town?", ("Cartagena",), ("getsemani", "walled city")),
    Photo("medellin", "Medellín", "Street art in Comuna 13",
          THUMBS + "e/e7/Graffiti_in_Comuna_13%2C_Medell%C3%ADn_06.jpg/500px-Graffiti_in_Comuna_13%2C_Medell%C3%ADn_06.jpg",
          FILES + "Graffiti_in_Comuna_13,_Medellín_06.jpg", "Bernard Gagnon", "CC BY-SA 4.0",
          "https://creativecommons.org/licenses/by-sa/4.0",
          "A bright mural of tropical birds in Medellín's Comuna 13",
          "What is there to do in Medellín? Is Comuna 13 worth a visit?", ("Medellín",),
          ("comuna 13", "el poblado", "laureles")),
    Photo("bogota", "Bogotá", "Colonial La Candelaria",
          THUMBS + "3/31/Bogot%C3%A1%2C_La_Candelaria%2C_2023-06_CN-01.jpg/500px-Bogot%C3%A1%2C_La_Candelaria%2C_2023-06_CN-01.jpg",
          FILES + "Bogotá,_La_Candelaria,_2023-06_CN-01.jpg", "Steffen Schmitz", "CC BY-SA 4.0",
          "https://creativecommons.org/licenses/by-sa/4.0",
          "Colorful colonial houses with red tile roofs in La Candelaria, Bogotá",
          "What should I do in Bogotá's La Candelaria?", ("Bogotá",), ("candelaria", "monserrate", "usaquen")),
    Photo("cocora", "Cocora Valley", "Wax palms near Salento",
          THUMBS + "d/d4/Palmas_de_cera_en_el_Eje_Cafetero.jpg/500px-Palmas_de_cera_en_el_Eje_Cafetero.jpg",
          FILES + "Palmas_de_cera_en_el_Eje_Cafetero.jpg", "Ferferic", "CC BY 4.0",
          "https://creativecommons.org/licenses/by/4.0",
          "Tall wax palms on green hills in the Cocora Valley",
          "How do I hike the Cocora Valley from Salento?", ("Salento", "Coffee Region"), ("wax palm", "wax palms")),
    Photo("tayrona", "Tayrona", "Cabo San Juan beach",
          THUMBS + "8/8c/116_Tayrona_Cabo_San_Juan_Colombia.JPG/500px-116_Tayrona_Cabo_San_Juan_Colombia.JPG",
          FILES + "116_Tayrona_Cabo_San_Juan_Colombia.JPG", "David Shankbone", "CC BY-SA 3.0",
          "https://creativecommons.org/licenses/by-sa/3.0",
          "Turquoise water, boulders and palm trees at Cabo San Juan in Tayrona National Park",
          "How do I visit Tayrona National Park, and where can I stay nearby?", ("Tayrona National Park",),
          ("cabo san juan",)),
    Photo("guatape", "Guatapé", "Painted zócalos",
          THUMBS + "7/73/Z%C3%B3calos_de_Guatap%C3%A9_3.jpg/500px-Z%C3%B3calos_de_Guatap%C3%A9_3.jpg",
          FILES + "Zócalos_de_Guatapé_3.jpg", "Alejandro Rojas (SajoR)", "CC BY-SA 4.0",
          "https://creativecommons.org/licenses/by-sa/4.0",
          "A yellow house front in Guatapé with painted zócalos and potted flowers",
          "Is Guatapé a good day trip from Medellín?", ("Guatapé",), ("zocalos",)),
]

FOODS = [
    Photo("bandeja", "Bandeja paisa", "The Antioquian feast",
          THUMBS + "4/41/Bandeja_paisa_del_Chocolos_30062011.jpg/500px-Bandeja_paisa_del_Chocolos_30062011.jpg",
          FILES + "Bandeja_paisa_del_Chocolos_30062011.jpg", "Dtarazona", "CC BY-SA 3.0",
          "https://creativecommons.org/licenses/by-sa/3.0",
          "A bandeja paisa: beans, rice, ground beef, chicharrón, chorizo, fried egg, avocado and arepa",
          "What is bandeja paisa, and where can I try it?", keywords=("bandeja paisa", "bandeja")),
    Photo("arepas", "Arepas", "Golden corn cakes from Boyacá",
          THUMBS + "b/bf/Arepas_boyacenses.jpg/500px-Arepas_boyacenses.jpg",
          FILES + "Arepas_boyacenses.jpg", "Edgar Zuniga Jr.", "CC BY 2.0", "https://creativecommons.org/licenses/by/2.0",
          "Golden arepas boyacenses on a plate", "What kinds of arepas should I try in Colombia?",
          keywords=("arepa", "arepas")),
    Photo("ajiaco", "Ajiaco", "Bogotá's chicken and potato soup",
          THUMBS + "a/a6/Ajiaco-santafere%C3%B1o.colombia.jpg/500px-Ajiaco-santafere%C3%B1o.colombia.jpg",
          FILES + "Ajiaco-santafereño.colombia.jpg", "Jeison Rodríguez Sandoval", "CC BY-SA 4.0",
          "https://creativecommons.org/licenses/by-sa/4.0",
          "A bowl of ajiaco with corn on the cob, guascas, avocado and rice", "Where can I eat ajiaco in Bogotá?",
          keywords=("ajiaco",)),
    Photo("empanadas", "Empanadas", "Crispy, with ají on the side",
          THUMBS + "5/5d/Empanada_colombiana.jpg/500px-Empanada_colombiana.jpg",
          FILES + "Empanada_colombiana.jpg", "Francesc Fort", "CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0",
          "Two golden Colombian empanadas with a bowl of ají", "What Colombian street food should I try?",
          keywords=("empanada", "empanadas", "street food")),
    Photo("fruit", "Tropical fruit", "A market stall in Medellín",
          THUMBS + "3/34/Mercado_Colombiano_secci%C3%B3n_de_frutas_dulces.JPG/"
          "500px-Mercado_Colombiano_secci%C3%B3n_de_frutas_dulces.JPG",
          FILES + "Mercado_Colombiano_sección_de_frutas_dulces.JPG", "Juanfernandovilla", "CC BY-SA 4.0",
          "https://creativecommons.org/licenses/by-sa/4.0",
          "Pineapples, papayas, oranges and other fruit piled up at a Colombian market",
          "Which tropical fruits should I try in Colombia?",
          keywords=("fruit", "fruits", "fruta", "frutas", "lulo", "maracuya", "guanabana", "papaya")),
    Photo("coffee", "Coffee", "Ripening cherries in Cauca",
          THUMBS + "6/6f/NP_2DU_colombia_16_lo_%285244849876%29.jpg/500px-NP_2DU_colombia_16_lo_%285244849876%29.jpg",
          FILES + "NP_2DU_colombia_16_lo_(5244849876).jpg", "Neil Palmer (CIAT)", "CC BY-SA 2.0",
          "https://creativecommons.org/licenses/by-sa/2.0",
          "Red, yellow and green coffee cherries on a branch in Cauca", "Can I visit a coffee farm near Salento?",
          keywords=("coffee", "cafe", "tinto", "coffee farm")),
]

ALL_PHOTOS = [HERO, *PLACES, *FOODS]
PHOTOS = {photo.key: photo for photo in ALL_PHOTOS}


@cache
def _word_tables():
    """Which photo an answer gets: dishes by name, places through every name the travel guides know them by
    (so a place without a photo, like Leticia, gets none rather than a wrong one). Built on first use, so
    importing this module doesn't wait for LangChain."""
    from tools import DESTINATION_ALIASES, normalize
    food_words = {word: photo for photo in FOODS for word in photo.keywords}
    place_words = {alias: dest for alias, dest in DESTINATION_ALIASES.items() if dest != "Colombia"}
    place_words.update({word: photo.destinations[0] for photo in PLACES for word in photo.keywords})
    place_photos = {dest: photo for photo in PLACES for dest in photo.destinations}
    return normalize, food_words, place_words, place_photos, {**place_words, **food_words}


def _first_mention(text: str, words: dict):
    """The value of the word that appears earliest in the text (longer words win ties)."""
    normalize = _word_tables()[0]
    padded, best = f" {normalize(text)} ", None
    for word, value in words.items():
        at = padded.find(f" {word} ") if len(word) >= 4 else -1
        if at >= 0 and (best is None or (at, -len(word)) < best[:2]):
            best = (at, -len(word), value)
    return best[2] if best else None


def photo_for(question: str, answer: str) -> Photo | None:
    """A postcard for an answer: a dish the question names, else the first place it names, else whichever
    place or dish the answer mentions first."""
    _, food_words, place_words, place_photos, all_words = _word_tables()
    if dish := _first_mention(question, food_words):
        return dish
    hit = _first_mention(question, place_words) or _first_mention(answer, all_words)
    return hit if isinstance(hit, Photo) else place_photos.get(hit)


# ---------------------------------------------------------------- HTML

def _e(text: str) -> str:
    return html.escape(text, quote=True)


def hero_html() -> str:
    return (f'<div class="co-hero"><img src="{_e(HERO.image)}" alt="{_e(HERO.alt)}"><div class="co-hero-shade"></div>'
            '<div class="co-hero-text"><span class="co-hero-kicker">☀️ ¡Bienvenidos a Colombia!</span>'
            '<h1>Colombia Travel Assistant</h1>'
            "<p>Sights, food, live weather and places to stay, from Cartagena's old town to the Amazon.</p>"
            '</div></div>')


def card_html(photo: Photo) -> str:
    return (f'<figure class="co-card" title="Photo: {_e(photo.artist)}, {_e(photo.license)}">'
            f'<img src="{_e(photo.image)}" alt="{_e(photo.alt)}" loading="lazy">'
            f'<figcaption><b>{_e(photo.name)}</b><span>{_e(photo.tagline)}</span></figcaption></figure>')


def postcard_html(photo: Photo) -> str:
    return (f'<figure class="co-postcard"><img src="{_e(photo.image)}" alt="{_e(photo.alt)}" loading="lazy">'
            f'<figcaption>{_e(photo.name)} · {_e(photo.tagline)}</figcaption></figure>')
