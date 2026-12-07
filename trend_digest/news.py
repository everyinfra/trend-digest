"""One short news post a day, made from the digest's own numbers.

`news_body(message, llm, date)` returns one Telegram `sendMessage` body, or None.
It is a separate post from the digest: one event, 80 to 150 English words, and
at most one link (the web archive) on the last line. Feeds show only the first
lines of a post, so the first sentence states the event with one number.

The subject is the GitHub repository whose stars grew fastest today relative to
its size, leaving out the repository the digest already opens with and any
repository that came without a description. With no such repository there is
no post. The model writes the text from the facts in
`facts_for`; `usable` drops a text that is too short or too long, has a link,
or has a number that is not in those facts. No model, or two bad answers in a
row, also means no post: a missing post is better than a wrong one.

It is off unless TREND_DIGEST_NEWS=1 is set, and only `--emit` carries it
(key `telegram_news`); callers send it after `telegram_parts`.
"""

import html
import json
import os
import re

from .fmt import full_number
from .why import numbers_in

MIN_WORDS, MAX_WORDS = 80, 150
ATTEMPTS = 4   # a thin repository description often comes back too short the first time
URL = re.compile(r"https?://|www\.", re.I)
META = re.compile(r"provided (data|facts)|does not (state|say|specify)|not (stated|specified)|no information", re.I)
WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’/.,%+-]*")


def stars(item):
    """(total, gained today) for a repository, or (0, 0)."""
    for m in item.get("metrics") or []:
        if m["label"] == "stars" and m.get("value") and (m.get("delta") or 0) > 0:
            return m["value"], m["delta"]
    return 0, 0


def gaining(message):
    return [item for section in message["sections"] for item in section["items"]
            if (item.get("extra") or {}).get("platform") == "github" and stars(item)[1]]


def pick(message):
    """The fastest-growing repository by share of its stars, not the one with the largest gain."""
    repos = gaining(message)
    if len(repos) < 2:
        return None, repos
    lead = max(repos, key=lambda item: stars(item)[1])
    rest = [item for item in repos if item is not lead and (item.get("summary") or "").strip()]
    if not rest:   # with no description to work from, the model fills the gap from memory
        return None, repos
    return max(rest, key=lambda item: stars(item)[1] / stars(item)[0]), repos


def described(item):
    """What the data says about one repository, without its star counts."""
    extra = item.get("extra") or {}
    facts = {"repository": item["title"], "what_it_is": item.get("summary") or ""}
    if extra.get("language"):
        facts["main_language"] = extra["language"]
    if extra.get("rank"):
        facts["position_on_todays_trending_list"] = str(extra["rank"])
    return facts


def counted(item):
    total, gained = stars(item)
    return {"stars_gained_today": full_number(gained), "stars_total": full_number(total),
            "share_of_its_stars_gained_today": f"{gained / total:.1%}"}


def facts_for(item, repos):
    return {
        **described(item),
        "why_it_matters_hint": item.get("why") or "",
        **counted(item),
        "other_trending_repositories_today": [
            {**described(other), **counted(other)} for other in repos if other is not item],
    }


def build_prompt(facts):
    return (
        "Write one short news post in English for a Telegram channel that developers read. "
        "It reports one event from today's GitHub trending data.\n"
        "Structure, as plain text with a blank line between paragraphs:\n"
        "1. First sentence: the event, with the repository name and exactly one number. "
        "Start with the repository name, not with 'The repository'.\n"
        "2. Three sentences. First, what the repository does, in your own words, from `what_it_is`, "
        "and the language it is written in. Second, where it sits on today's list and its total "
        "stars. Third, one comparison with one other repository listed: name it, say in a few "
        "words what that one does if `what_it_is` says so, and give the two numbers compared.\n"
        "3. A last sentence that starts with 'Why it matters:' and says what a reader could do "
        "with this repository or what kind of work it changes. Base it on what the repository "
        "does. 'People who track trending repositories' is not a reason.\n"
        "Rules:\n"
        "- 85 to 120 words in total. A post under 80 words is thrown away, so write all three parts in full.\n"
        "- Use only the facts below. Every number you write must appear in them exactly. "
        "Add nothing from memory, and do not guess why the repository is growing.\n"
        "- No links, no hashtags, no emoji, no markdown, no headline, no exclamation marks.\n"
        "- Never mention the data, the facts list or what it lacks; write only about the repositories.\n"
        "- Plain verbs. Do not write 'best', 'the only', 'revolutionary' or similar praise.\n"
        "Answer with the post text and nothing else.\n\n"
        + json.dumps(facts, ensure_ascii=False, indent=1)
    )


def word_count(text):
    return len(WORD.findall(text or ""))


def usable(text, facts, tail_words=0):
    """The cleaned text, or None when it breaks a rule."""
    if not isinstance(text, str):
        return None
    paragraphs = [" ".join(p.split()) for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    text = "\n\n".join(paragraphs).strip("`").strip()
    words = word_count(text) + tail_words
    if not text or words < MIN_WORDS or words > MAX_WORDS:
        return None
    if URL.search(text) or META.search(text) or facts["repository"] not in text:
        return None
    if not numbers_in(text) <= numbers_in(json.dumps(facts, ensure_ascii=False)):
        return None
    return text


def tail_line(message, date):
    """Plain text and HTML of the closing line: where the numbers are from, and the one link."""
    plain = f"Numbers from GitHub trending, {date}."
    site = message.get("site_url") or ""
    if not site:
        return plain, html.escape(plain)
    shown = re.sub(r"^https?://", "", site).rstrip("/")
    return (f"{plain} Full list: {shown}",
            f'{html.escape(plain)} Full list: <a href="{html.escape(site, quote=True)}">{html.escape(shown)}</a>')


def news_body(message, llm, date, environ=None):
    environ = os.environ if environ is None else environ
    if (environ.get("TREND_DIGEST_NEWS") or "").strip() != "1" or not llm or message.get("lang") != "en":
        return None
    item, repos = pick(message)
    if not item:
        return None
    facts = facts_for(item, repos)
    plain_tail, html_tail = tail_line(message, date)
    for _ in range(ATTEMPTS):
        try:
            text = usable(llm(build_prompt(facts)), facts, word_count(plain_tail))
        except Exception:  # the post is optional; never fail the digest over it
            text = None
        if text:
            first, _, rest = text.partition("\n\n")
            body = f"<b>{html.escape(first, quote=False)}</b>" + (f"\n\n{html.escape(rest, quote=False)}" if rest else "")
            return {"text": f"{body}\n\n{html_tail}", "parse_mode": "HTML",
                    "link_preview_options": {"is_disabled": True}, "news_item_id": item["id"]}
    return None
