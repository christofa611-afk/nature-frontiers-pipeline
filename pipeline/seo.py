"""Titles, descriptions, tags and localised metadata (Tier 1/2 Europe + Asia).

Owner rules enforced here and in quality.check_description:
 P1  exactly 3 titles under 55 characters (from the script, already gated against clickbait)
 P7  a natural 2-paragraph description whose first 2 lines carry the high-intent search terms
 N10 no comma-separated tag lists, no keyword blocks, at most 3 hashtags
 N2  synthetic_content_disclosure: TRUE in every metadata payload, disclosure as the first line
"""
from __future__ import annotations

from . import config, llm
from .assemble import chapters

LANG_NAMES = {"de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "nl": "Dutch", "ja": "Japanese",
              "ko": "Korean", "pt": "Portuguese", "pl": "Polish", "hi": "Hindi", "id": "Indonesian", "en": "English"}


def search_terms(script: dict) -> list[str]:
    sp = script.get("species", [])
    terms = [" vs ".join(sp[:2])] if len(sp) >= 2 else []
    return terms + sp[:2]


def intro_paragraphs(script: dict) -> str:
    o = script.get("outline", {})
    return llm.complete(
        "Write the first two paragraphs of a YouTube description for this wildlife documentary. "
        f"Paragraph 1 (2 sentences): naturally front-load these search terms in the first two lines: "
        f"{', '.join(search_terms(script))}; say what happens and the question it answers without spoiling the outcome. "
        "Paragraph 2 (2-3 sentences): the science the viewer will learn. Natural human prose only: no keyword lists, "
        "no hashtags, no emojis, no repeated phrases, no 'in this video'.\n"
        f"Logline: {o.get('logline')}\nQuestion: {o.get('question')}\nSetting: {o.get('setting')}\n"
        f"Framework: {o.get('framework', {}).get('name')}", temperature=0.6).strip()


def description(script: dict, playlist_url: str = "", next_url: str = "") -> str:
    ch = config.channel()
    chap = "\n".join(f"{t} {title}" for t, title in chapters(script))
    facts = "\n".join(f"- {f['claim']} ({f['source']}{', ' + f['url'] if f.get('url') else ''})"
                      for f in script.get("facts", [])[:8])
    sp = script.get("species", [])
    hashtags = " ".join("#" + s.replace(" ", "").lower() for s in sp[:2]) + " #wildlife"
    parts = [
        ch["policy"]["disclosure_line"],
        "",
        intro_paragraphs(script),
        "",
        f"This episode is part of {script['series_title']}" + (f": {playlist_url}" if playlist_url else "."),
        f"Watch next: {next_url}" if next_url else "",
        "",
        "Chapters",
        chap,
        "",
        "Sources",
        facts,
        "",
        "Script, narration and edit are original to Nature Frontiers. Any stock footage is CC0 or public "
        "domain, and the sound effects are CC0.",
        "",
        hashtags,
    ]
    return "\n".join(p for p in parts if p is not None)[:4900]


def tags(script: dict) -> list[str]:
    """API tags field only (never pasted into the description). Short, relevant, no padding."""
    sp = script.get("species", [])
    base = sp + ([" vs ".join(sp[:2])] if len(sp) > 1 else []) + [
        script["series_title"], "wildlife documentary", "animal behavior"]
    out = []
    for t in base:
        t = str(t).strip()
        if t and t.lower() not in {x.lower() for x in out}:
            out.append(t)
    return out[:12]


def localizations(title: str, desc: str, langs: list[str] | None = None) -> dict:
    langs = langs or config.channel()["markets"]["localized_metadata"]
    data = llm.complete_json(
        "Translate this YouTube title and description into each language: "
        + ", ".join(f"{l} ({LANG_NAMES.get(l, l)})" for l in langs)
        + ". Keep URLs, timestamps and hashtags unchanged; translate chapter titles. Titles must stay under "
        "55 characters where the language allows and read naturally to native speakers (not literal). "
        "Return JSON {lang_code: {\"title\": ..., \"description\": ...}}.\n\nTITLE: " + title + "\n\nDESCRIPTION:\n" + desc,
        temperature=0.3)
    return {k: {"title": v["title"][:100], "description": v["description"][:4900]} for k, v in data.items() if k in langs}


def build(script: dict) -> dict:
    titles = script["titles"][:3]
    desc = description(script)
    return {
        "title": titles[0], "test_titles": titles, "description": desc, "tags": tags(script),
        "thumbnail_briefs": script.get("thumbnail_concepts", []),
        "category_id": config.channel()["channel"]["category_id"],
        "default_language": "en", "localizations": localizations(titles[0], desc),
        "synthetic_content_disclosure": True,          # owner rule N2, always TRUE
        "contains_synthetic_media": True,              # the YouTube API field it maps to
        "made_for_kids": config.channel()["policy"]["made_for_kids"],
    }


def short_metadata(script: dict, long_title: str, index: int) -> dict:
    sp = script.get("species", ["wildlife"])
    title = llm.complete(
        f"Write ONE YouTube Shorts title under 55 characters (variant {index}) that creates suspense without "
        f"revealing the outcome of: {script['outline'].get('climax')}. Species: {', '.join(sp)}. Plain text only. "
        f"Only mention animals that appear in the clip.").strip().strip('"')[:54]
    return {
        "title": title,
        "description": f"{config.channel()['policy']['disclosure_line']}\n\nThe full story: \"{long_title}\" "
                       f"(linked above).\n\n#shorts #{sp[0].replace(' ', '').lower()}",
        "tags": sp + ["shorts", "wildlife"],
        "category_id": config.channel()["channel"]["category_id"],
        "synthetic_content_disclosure": True, "contains_synthetic_media": True, "made_for_kids": False,
    }
