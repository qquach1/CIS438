"""The employers whose job boards the feed reads, and the names they file H-1B petitions under.

Each employer posts its openings on a hiring platform with a public job-board API, which is how the
jobs feed stays legal and reliable without scraping LinkedIn or Indeed:

    greenhouse  https://boards-api.greenhouse.io/v1/boards/<token>/jobs
    lever       https://api.lever.co/v0/postings/<token>
    ashby       https://api.ashbyhq.com/posting-api/job-board/<token>
    amazon      amazon.jobs' own search (Amazon is the largest MBA and H-1B employer)

`h1b` lists the USCIS employer names to count, as written by build_h1b_data.employer_key():
"STRIPE" counts every employer name that starts with STRIPE; "=TOAST" counts only TOAST itself
(so Toast Wedding Films doesn't).
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Employer:
    name: str
    ats: str
    token: str
    industry: str
    h1b: tuple[str, ...] = field(default_factory=tuple)


TECH, FINTECH, CONSUMER, HEALTH, MOBILITY, FINANCE, CONSULTING, AI = (
    "Tech", "Fintech", "Consumer & Media", "Healthcare", "Mobility & Logistics", "Investing", "Consulting & Research",
    "AI")

EMPLOYERS: list[Employer] = [
    # big tech and platforms
    Employer("Amazon", "amazon", "amazon", TECH, ("AMAZON",)),
    Employer("Airbnb", "greenhouse", "airbnb", CONSUMER, ("AIRBNB",)),
    Employer("Pinterest", "greenhouse", "pinterest", TECH, ("PINTEREST",)),
    Employer("Reddit", "greenhouse", "reddit", TECH, ("REDDIT",)),
    Employer("Spotify", "lever", "spotify", TECH, ("SPOTIFY",)),
    Employer("Dropbox", "greenhouse", "dropbox", TECH, ("DROPBOX",)),
    Employer("Twilio", "greenhouse", "twilio", TECH, ("TWILIO",)),
    Employer("Datadog", "greenhouse", "datadog", TECH, ("DATADOG",)),
    Employer("Databricks", "greenhouse", "databricks", TECH, ("DATABRICKS",)),
    Employer("Snowflake", "ashby", "snowflake", TECH, ("SNOWFLAKE",)),
    Employer("MongoDB", "greenhouse", "mongodb", TECH, ("MONGODB",)),
    Employer("Cloudflare", "greenhouse", "cloudflare", TECH, ("CLOUDFLARE",)),
    Employer("Okta", "greenhouse", "okta", TECH, ("OKTA",)),
    Employer("Elastic", "greenhouse", "elastic", TECH, ("ELASTICSEARCH", "=ELASTIC")),
    Employer("GitLab", "greenhouse", "gitlab", TECH, ("GITLAB",)),
    Employer("Asana", "greenhouse", "asana", TECH, ("ASANA",)),
    Employer("Figma", "greenhouse", "figma", TECH, ("FIGMA",)),
    Employer("Notion", "ashby", "notion", TECH, ("NOTION LABS",)),
    Employer("Samsara", "greenhouse", "samsara", TECH, ("SAMSARA",)),
    Employer("Palantir", "lever", "palantir", TECH, ("PALANTIR",)),
    Employer("Vanta", "ashby", "vanta", TECH, ("VANTA",)),
    Employer("Roblox", "greenhouse", "roblox", TECH, ("ROBLOX",)),
    Employer("Epic Games", "greenhouse", "epicgames", TECH, ("EPIC GAMES",)),
    Employer("Twitch", "greenhouse", "twitch", TECH, ("TWITCH",)),
    Employer("Duolingo", "greenhouse", "duolingo", TECH, ("DUOLINGO",)),
    Employer("Klaviyo", "greenhouse", "klaviyo", TECH, ("KLAVIYO",)),
    Employer("Attentive", "greenhouse", "attentive", TECH, ("ATTENTIVE MOBILE",)),
    # AI
    Employer("Anthropic", "greenhouse", "anthropic", AI, ("ANTHROPIC",)),
    Employer("Scale AI", "greenhouse", "scaleai", AI, ("SCALE AI",)),
    # fintech
    Employer("Stripe", "greenhouse", "stripe", FINTECH, ("STRIPE",)),
    Employer("Ramp", "ashby", "ramp", FINTECH, ("RAMP BUSINESS",)),
    Employer("Brex", "greenhouse", "brex", FINTECH, ("BREX",)),
    Employer("Plaid", "ashby", "plaid", FINTECH, ("PLAID",)),
    Employer("Affirm", "greenhouse", "affirm", FINTECH, ("AFFIRM",)),
    Employer("Chime", "greenhouse", "chime", FINTECH, ("CHIME",)),
    Employer("Coinbase", "greenhouse", "coinbase", FINTECH, ("COINBASE",)),
    Employer("Robinhood", "greenhouse", "robinhood", FINTECH, ("ROBINHOOD",)),
    Employer("SoFi", "greenhouse", "sofi", FINTECH, ("SOCIAL FINANCE", "SOFI")),
    Employer("Mercury", "greenhouse", "mercury", FINTECH, ("MERCURY TECHNOLOGIES",)),
    Employer("Carta", "greenhouse", "carta", FINTECH, ("=CARTA", "ESHARES")),
    Employer("NerdWallet", "ashby", "nerdwallet", FINTECH, ("NERDWALLET",)),
    Employer("Toast", "greenhouse", "toast", FINTECH, ("=TOAST",)),
    Employer("Betterment", "greenhouse", "betterment", FINTECH, ("BETTERMENT",)),
    # investing, research and consulting
    Employer("Point72", "greenhouse", "point72", FINANCE, ("POINT72",)),
    Employer("Bridgewater Associates", "greenhouse", "bridgewater89", FINANCE, ("BRIDGEWATER ASSOCIATES",)),
    Employer("General Atlantic", "greenhouse", "generalatlantic", FINANCE, ("GENERAL ATLANTIC",)),
    Employer("Jane Street", "greenhouse", "janestreet", FINANCE, ("JANE STREET",)),
    Employer("AlphaSights", "greenhouse", "alphasights", CONSULTING, ("ALPHASIGHTS",)),
    Employer("Guidepoint", "greenhouse", "guidepoint", CONSULTING, ("GUIDEPOINT GLOBAL",)),
    Employer("Veeva Systems", "lever", "veeva", CONSULTING, ("VEEVA SYSTEMS",)),
    # media, marketplaces and sports
    Employer("The New York Times", "greenhouse", "thenewyorktimes", CONSUMER, ("NEW YORK TIMES",)),
    Employer("FanDuel", "greenhouse", "fanduel", CONSUMER, ("FANDUEL", "BETFAIR INTERACTIVE")),
    Employer("SeatGeek", "greenhouse", "seatgeek", CONSUMER, ("SEATGEEK",)),
    Employer("Thumbtack", "ashby", "thumbtack", CONSUMER, ("THUMBTACK",)),
    Employer("ClassPass", "ashby", "classpass", CONSUMER, ("CLASSPASS",)),
    Employer("Handshake", "ashby", "handshake", TECH, ("HANDSHAKE",)),
    Employer("Rubrik", "greenhouse", "rubrik", TECH, ("RUBRIK",)),
    # consumer and marketplaces
    Employer("DoorDash", "greenhouse", "doordashusa", CONSUMER, ("DOORDASH",)),
    Employer("Instacart", "greenhouse", "instacart", CONSUMER, ("MAPLEBEAR", "INSTACART")),
    Employer("Lyft", "greenhouse", "lyft", MOBILITY, ("LYFT",)),
    Employer("Faire", "greenhouse", "faire", CONSUMER, ("FAIRE WHOLESALE",)),
    Employer("HelloFresh", "greenhouse", "hellofresh", CONSUMER, ("HELLOFRESH", "HELLO FRESH")),
    Employer("Peloton", "greenhouse", "peloton", CONSUMER, ("PELOTON",)),
    Employer("Glossier", "greenhouse", "glossier", CONSUMER, ("GLOSSIER",)),
    Employer("WHOOP", "ashby", "whoop", CONSUMER, ("WHOOP",)),
    Employer("Squarespace", "greenhouse", "squarespace", TECH, ("SQUARESPACE",)),
    # mobility, logistics, aerospace
    Employer("Waymo", "greenhouse", "waymo", MOBILITY, ("WAYMO",)),
    Employer("Flexport", "greenhouse", "flexport", MOBILITY, ("FLEXPORT",)),
    Employer("SpaceX", "greenhouse", "spacex", MOBILITY, ("SPACE EXPLORATION TECHNOLOGIES",)),
    Employer("Anduril", "greenhouse", "andurilindustries", MOBILITY, ("ANDURIL",)),
    # healthcare
    Employer("Oscar Health", "greenhouse", "oscar", HEALTH, ("OSCAR HEALTH", "MULBERRY HEALTH")),
    Employer("Flatiron Health", "greenhouse", "flatironhealth", HEALTH, ("FLATIRON HEALTH",)),
    Employer("Zocdoc", "greenhouse", "zocdoc", HEALTH, ("ZOCDOC",)),
    Employer("Lyra Health", "lever", "lyrahealth", HEALTH, ("LYRA HEALTH",)),
    Employer("Omada Health", "greenhouse", "omadahealth", HEALTH, ("OMADA HEALTH",)),
    Employer("Benchling", "ashby", "benchling", HEALTH, ("BENCHLING",)),
    Employer("Oura", "greenhouse", "oura", HEALTH, ("OURA",)),
]

EMPLOYERS_BY_NAME = {employer.name: employer for employer in EMPLOYERS}
