"""The daily news post: which repository it is about, and what a usable text is.

The rules checked here are the product rules for the post (80 to 150 English words,
at most one link and only on the last line, every number traceable to the day's
data), not a description of the code. The star counts are the ones the digest of
2026-12-06 carried.
"""

import re
import unittest

from trend_digest import news


def repo(name, total, gained, summary="", platform="github"):
    return {"id": f"{platform}:{name}", "title": name, "url": f"https://github.com/{name}", "summary": summary,
            "why": None, "metrics": [{"label": "rank", "value": 1, "delta": None},
                                     {"label": "stars", "value": total, "delta": gained}],
            "extra": {"platform": platform}}


def message(items, site="https://everyinfra.github.io/trend-digest/", lang="en"):
    return {"lang": lang, "site_url": site, "sections": [{"label": "GitHub trending", "items": items}]}


DAY = [repo("Niko1221/Strata", 52734, 1171, "A C++ storage engine."),
       repo("andrewyng/openworker", 21073, 423, "An AI coworker desktop app for everyday work."),
       repo("ChromeDevTools/chrome-devtools-mcp", 61181, 405, "Chrome DevTools for coding agents.")]
GOOD = ("andrewyng/openworker gained 423 GitHub stars today.\n\n"
        "It is an AI coworker desktop app for everyday work. The gain is 2.0% of its 21,073 stars. "
        "Niko1221/Strata added 1,171 stars, which is 2.2% of its total, and "
        "ChromeDevTools/chrome-devtools-mcp added 405, which is 0.7% of its total. Among the three "
        "repositories with a reported gain today it sits in the middle on both counts, and it is the "
        "smallest of the three by total stars.\n\n"
        "Why it matters: people who build desktop agents can compare how fast this one is growing "
        "with the tools they already use.")
ON = {"TREND_DIGEST_NEWS": "1"}


class PickTest(unittest.TestCase):
    def test_leaves_the_digest_lead_to_the_digest(self):
        item, repos = news.pick(message(DAY))
        self.assertEqual(item["title"], "andrewyng/openworker")   # 2.0% beats 0.7%; Strata opens the digest
        self.assertEqual(len(repos), 3)

    def test_a_repository_without_a_description_is_not_written_about(self):
        day = [DAY[0], dict(DAY[1], summary=""), DAY[2]]   # 2026-12-06: openworker came with no summary
        self.assertEqual(news.pick(message(day))[0]["title"], "ChromeDevTools/chrome-devtools-mcp")
        self.assertIsNone(news.pick(message(day[:2]))[0])

    def test_one_gaining_repository_is_not_enough(self):
        self.assertIsNone(news.pick(message(DAY[:1]))[0])

    def test_items_without_a_star_gain_do_not_count(self):
        ranked_only = [dict(DAY[1], metrics=[{"label": "rank", "value": 2, "delta": None}])]
        self.assertIsNone(news.pick(message(DAY[:1] + ranked_only))[0])


class BodyTest(unittest.TestCase):
    def body(self, answer, **kw):
        return news.news_body(message(DAY, **kw.pop("msg", {})), kw.pop("llm", lambda prompt: answer),
                              "2026-12-06", kw.pop("environ", ON))

    def test_good_text_becomes_one_post_with_one_link_at_the_end(self):
        body = self.body(GOOD)
        plain = re.sub(r"<[^>]+>", "", body["text"])
        self.assertTrue(80 <= news.word_count(plain) <= 150, news.word_count(plain))
        self.assertEqual(body["text"].count("<a "), 1)
        self.assertIn('<a href="https://everyinfra.github.io/trend-digest/">', body["text"].splitlines()[-1])
        self.assertTrue(body["text"].startswith("<b>andrewyng/openworker gained 423 GitHub stars today.</b>"))
        self.assertEqual(body["news_item_id"], "github:andrewyng/openworker")

    def test_a_number_that_is_not_in_the_days_data_stops_the_post(self):
        self.assertIsNone(self.body(GOOD.replace("21,073", "25,000")))

    def test_too_short_too_long_or_with_a_link_stops_the_post(self):
        self.assertIsNone(self.body("andrewyng/openworker gained 423 GitHub stars today."))
        self.assertIsNone(self.body(GOOD + " It is growing." * 30))
        self.assertIsNone(self.body(GOOD + " See https://example.com for more."))

    def test_talking_about_the_data_instead_of_the_event_stops_the_post(self):
        self.assertIsNone(self.body(GOOD.replace("It is an AI coworker desktop app for everyday work.",
                                                 "The provided data does not state what it is.")))

    def test_off_by_default_and_never_fails_the_digest(self):
        self.assertIsNone(self.body(GOOD, environ={}))
        self.assertIsNone(self.body(GOOD, llm=None))

        def broken(prompt):
            raise RuntimeError("model down")
        self.assertIsNone(self.body(GOOD, llm=broken))

    def test_a_second_answer_is_asked_for_once(self):
        answers = iter(["too short", GOOD])
        self.assertIsNotNone(self.body(None, llm=lambda prompt: next(answers)))


if __name__ == "__main__":
    unittest.main()
