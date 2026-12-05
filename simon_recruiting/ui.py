"""Shared look and helpers: the page banner, cards, badges and small formatting functions."""
import html
import inspect
import re
from datetime import datetime, timezone

import pandas as pd

from sponsorship import STATUSES, explain, label as visa_label

NAVY, BLUE, YELLOW, INK = "#0B1F4D", "#1E40AF", "#FFD82B", "#0F1B3D"
STAGE_COLORS = {"Saved": "#64748B", "Applied": "#2563EB", "Assessment": "#7C3AED", "Interview": "#D97706",
                "Offer": "#059669", "Rejected": "#DC2626"}
STAGE_ICONS = {"Saved": "🔖", "Applied": "📨", "Assessment": "📝", "Interview": "🎤", "Offer": "🎉", "Rejected": "✖️"}
FUNCTION_COLORS = {"Product": "#2563EB", "Strategy & Ops": "#0B1F4D", "Corp Dev & Finance": "#059669",
                   "Consulting": "#7C3AED", "Marketing": "#DB2777", "Biz Dev & Partnerships": "#D97706",
                   "General Management": "#0891B2", "Operations": "#64748B", "Analytics": "#9333EA",
                   "Other MBA role": "#94A3B8"}

CSS = """
<style>
.block-container { padding-top: 4.9rem; max-width: 1320px; }  /* clears the 60px top navigation bar */
.sch-hero { position: relative; overflow: hidden; border-radius: 1.1rem; padding: 1.35rem 1.6rem 1.25rem;
  background: radial-gradient(1200px 300px at 85% -40%, rgba(255,216,43,.28), transparent 60%),
              linear-gradient(120deg, #0B1F4D 0%, #1E3A8A 58%, #2747B3 100%);
  color: #fff; box-shadow: 0 18px 36px -22px rgba(11,31,77,.75); margin-bottom: .4rem; }
.sch-hero::after { content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 5px;
  background: linear-gradient(90deg, #FFD82B 0 62%, #FFFFFF 62% 64%, #FFD82B 64%); }
.sch-kicker { display: inline-flex; gap: .45rem; align-items: center; font-size: .78rem; font-weight: 700;
  letter-spacing: .08em; text-transform: uppercase; color: #FFD82B; }
.sch-hero h1 { color: #fff; margin: .25rem 0 .2rem; padding: 0; font-size: 1.9rem; line-height: 1.15; }
.sch-hero p { margin: 0; max-width: 54rem; color: #DCE6FF; font-size: .98rem; }
.sch-stats { display: flex; flex-wrap: wrap; gap: .55rem; margin-top: .9rem; }
.sch-stat { background: rgba(255,255,255,.1); border: 1px solid rgba(255,255,255,.18); border-radius: .75rem;
  padding: .45rem .8rem; min-width: 8.5rem; }
.sch-stat b { display: block; font-size: 1.35rem; line-height: 1.2; color: #fff; }
.sch-stat span { font-size: .76rem; color: #C9D6FA; }

.sch-card { background: #fff; border: 1px solid #D6DEEE; border-radius: .9rem; padding: .85rem .95rem .7rem;
  height: 100%; box-shadow: 0 8px 18px -16px rgba(15,27,61,.5); }
.sch-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1rem; }
.sch-grid.four { grid-template-columns: repeat(4, minmax(0, 1fr)); }
@media (max-width: 640px) { .sch-grid, .sch-grid.four { grid-template-columns: 1fr; } }
.sch-card.job .ti { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.sch-card.job .meta { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sch-card .co { font-size: .78rem; font-weight: 700; color: #1E40AF; text-transform: uppercase; letter-spacing: .04em; }
.sch-card .ti { font-weight: 700; font-size: 1.0rem; color: #0F1B3D; margin: .15rem 0 .35rem; line-height: 1.3; }
.sch-card .meta { font-size: .8rem; color: #4B587C; }
.sch-chip { display: inline-block; padding: .08rem .5rem; margin: .3rem .25rem 0 0; border-radius: 999px;
  font-size: .72rem; font-weight: 600; background: #EEF2FA; color: #1E3A8A; border: 1px solid #D6DEEE; }
.sch-chip.gold { background: #FFF6CC; color: #6B5200; border-color: #F3DD7A; }
.sch-chip.green { background: #E7F7EF; color: #065F46; border-color: #B7E4CD; }
.sch-chip.violet { background: #F1EBFF; color: #5B21B6; border-color: #DCCEFF; }
.sch-chip.red { background: #FDECEC; color: #991B1B; border-color: #F6C7C7; }
.sch-chip.gray { background: #F1F4F9; color: #475569; border-color: #DDE3EE; }
.sch-card .says { font-size: .74rem; color: #475569; font-style: italic; margin-top: .4rem; line-height: 1.35;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }

.sch-brief { background: linear-gradient(180deg, #FFFDF2, #FFFFFF); border: 1px solid #F1DE8A;
  border-left: 5px solid #FFD82B; border-radius: .9rem; padding: .8rem 1rem .4rem; }
.sch-brief h4 { margin: 0 0 .3rem; padding: 0; font-size: .95rem; color: #6B5200; }

.sch-col-head { display: flex; justify-content: space-between; align-items: center; font-weight: 700;
  font-size: .85rem; padding: .45rem .65rem; border-radius: .6rem; color: #fff; margin-bottom: .45rem; }
.sch-app { background: #fff; border: 1px solid #D6DEEE; border-left: 4px solid var(--stage); border-radius: .7rem;
  padding: .55rem .65rem; margin-bottom: .45rem; font-size: .82rem; }
.sch-app b { display: block; font-size: .9rem; color: #0F1B3D; }
.sch-app .role { color: #334155; }
.sch-app .when { color: #64748B; font-size: .74rem; margin-top: .2rem; }
.sch-app .next { margin-top: .3rem; padding: .25rem .4rem; background: #F5F7FB; border-radius: .4rem; color: #1E3A8A;
  font-size: .74rem; }

.sch-rule { background: #fff; border: 1px solid #D6DEEE; border-radius: .8rem; padding: .7rem .85rem; margin-bottom: .5rem; }
.sch-rule a { font-weight: 700; color: #0F1B3D; text-decoration: none; }
.sch-rule a:hover { text-decoration: underline; }
.sch-rule .meta { font-size: .78rem; color: #4B587C; margin-top: .2rem; }
.sch-news { padding: .45rem 0; border-bottom: 1px solid #E3E8F3; font-size: .9rem; }
.sch-news a { color: #0F1B3D; font-weight: 600; text-decoration: none; }
.sch-news a:hover { text-decoration: underline; }
.sch-news .meta { font-size: .76rem; color: #64748B; }
.sch-foot { margin-top: 2.5rem; padding-top: .8rem; border-top: 1px solid #D6DEEE; font-size: .78rem; color: #64748B; }
</style>
"""


def esc(text) -> str:
    return html.escape(str(text if text is not None else ""))


def hero(kicker: str, title: str, subtitle: str, stats: list[tuple[str, str]] = ()) -> str:
    pills = "".join(f'<div class="sch-stat"><b>{esc(v)}</b><span>{esc(k)}</span></div>' for k, v in stats)
    return (f'<div class="sch-hero"><div class="sch-kicker">🎓 Simon Career Hub · {esc(kicker)}</div>'
            f'<h1>{esc(title)}</h1><p>{esc(subtitle)}</p>'
            + (f'<div class="sch-stats">{pills}</div>' if pills else "") + "</div>")


def chip(text: str, tone: str = "", tip: str = "") -> str:
    hover = f' title="{esc(tip)}"' if tip else ""
    return f'<span class="sch-chip {tone}"{hover}>{esc(text)}</span>'


def ago(when) -> str:
    """'3h ago', '2d ago' or 'Nov 4'."""
    if when is None or pd.isna(when):
        return ""
    when = pd.Timestamp(when)
    when = when.tz_localize("UTC") if when.tzinfo is None else when
    delta = datetime.now(timezone.utc) - when.to_pydatetime()
    if delta.days >= 14:
        local = when.tz_convert("America/New_York")
        return f"{local:%b} {local.day}"
    if delta.days >= 1:
        return f"{delta.days}d ago"
    hours = int(delta.total_seconds() // 3600)
    return f"{hours}h ago" if hours >= 1 else "just now"


def visa_chip(state: str, verdict: str, approvals: int, quote: str = "", note: str = "") -> str:
    """A posting's sponsorship status; hovering shows why, in the posting's own words when it has some."""
    tip = explain(state, verdict, approvals, note) + (f" The posting says: “{quote}”" if quote else "")
    return chip(visa_label(state, approvals), STATUSES.get(state, ("", "gray"))[1], tip)


def visa_words(quote: str, note: str) -> str:
    """For tables: the posting's sentence about visas or, if it has none, what the employer's other postings say."""
    return quote or (f"(Doesn't say; {note}.)" if note else "")


def short_location(location: str) -> str:
    """'Bellevue, WA, United States; New York, NY; Austin, TX +2 more' -> 'Bellevue, WA +4 more'."""
    location = location or ""
    more = re.search(r"\s*\+(\d+) more$", location)
    extra = int(more.group(1)) if more else 0
    places = [p.strip() for p in re.split(r";|\s\|\s", location[:more.start()] if more else location) if p.strip()]
    if not places:
        return location
    first = re.sub(r",\s*(United States|USA|US)$", "", places[0])
    extra += len(places) - 1
    return first + (f" +{extra} more" if extra else "")


def escape_dollars(text: str) -> str:
    """Streamlit renders $...$ as LaTeX, which garbles answers with two prices on a line."""
    return (text or "").replace("$", r"\$")


def supported(element, **options) -> dict:
    """Only the options this Streamlit version has (the class server runs 1.57, Community Cloud the latest)."""
    parameters = inspect.signature(element).parameters
    return {name: value for name, value in options.items() if name in parameters}


# System fonts for charts: Vega sizes axis labels when it draws, and the theme's web font (Inter) may not have
# loaded yet, which clips labels once it swaps in.
CHART_FONT = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"


def show_chart(chart) -> None:
    """An Altair chart at full width, on old and new Streamlit versions."""
    import streamlit as st
    chart = chart.configure(font=CHART_FONT)
    st.altair_chart(chart, **(supported(st.altair_chart, width="stretch") or {"use_container_width": True}))


FOOTER = ('<div class="sch-foot">Simon Career Hub is a CIS438 student project, not an official University of '
          'Rochester or Simon Business School service. Jobs come from employers\' public job boards; H-1B records '
          'from USCIS; news from Google News and the Federal Register. Visa information is general, not legal '
          'advice: check with your international student office before acting.</div>')
