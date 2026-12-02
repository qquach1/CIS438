"""Styles for the app's own HTML: the banner, the photo cards and the answer postcards.

Colors and fonts for Streamlit's widgets come from .streamlit/config.toml; this only styles our elements.
"""

CSS = """
<style>
.co-hero { position: relative; display: flex; align-items: flex-end; min-height: 16rem; border-radius: 1.25rem;
  overflow: hidden; box-shadow: 0 14px 30px -14px rgba(150, 60, 0, .55); }
.co-hero img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; object-position: center 35%; }
.co-hero-shade { position: absolute; inset: 0;
  background: linear-gradient(180deg, rgba(58, 22, 0, 0) 20%, rgba(58, 22, 0, .78) 100%),
              linear-gradient(90deg, rgba(232, 89, 12, .45), rgba(232, 89, 12, 0) 60%); }
.co-hero::after { content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 8px;
  background: linear-gradient(90deg, #FCD116 0 50%, #003893 50% 75%, #CE1126 75%); }
.co-hero-text { position: relative; padding: 1.5rem 1.75rem 1.9rem; color: #fff;
  text-shadow: 0 2px 14px rgba(40, 12, 0, .55); }
.co-hero-kicker { display: inline-block; padding: .2rem .8rem; border-radius: 999px; background: #FCD116;
  color: #3A2618; font-size: .85rem; font-weight: 800; text-shadow: none; }
.co-hero h1 { margin: .55rem 0 .35rem; padding: 0; color: #fff; font-family: Poppins, sans-serif;
  font-size: 2.4rem; font-weight: 800; line-height: 1.1; }
.co-hero p { max-width: 32rem; margin: 0; font-size: 1.05rem; font-weight: 700; }

.co-card { position: relative; margin: 0; aspect-ratio: 4 / 3; border-radius: 1rem; overflow: hidden;
  box-shadow: 0 10px 20px -12px rgba(120, 45, 0, .6); }
.co-card img { display: block; width: 100%; height: 100%; object-fit: cover; transition: transform .5s ease; }
.co-card:hover img { transform: scale(1.07); }
.co-card figcaption { position: absolute; left: 0; right: 0; bottom: 0; padding: 1.6rem .8rem .6rem; color: #fff;
  line-height: 1.25; background: linear-gradient(180deg, rgba(58, 22, 0, 0), rgba(58, 22, 0, .82)); }
.co-card b { display: block; font-family: Poppins, sans-serif; font-size: 1.05rem; }
.co-card span { font-size: .8rem; }

.co-postcard { position: relative; margin: 0 0 .4rem; height: 10.5rem; border-radius: 1rem; overflow: hidden;
  box-shadow: 0 10px 20px -12px rgba(120, 45, 0, .6); }
.co-postcard img { display: block; width: 100%; height: 100%; object-fit: cover; }
.co-postcard figcaption { position: absolute; left: .75rem; bottom: .65rem; padding: .2rem .75rem; border-radius: 999px;
  background: rgba(255, 248, 238, .92); color: #3A2618; font-size: .85rem; font-weight: 800; }
</style>
"""
