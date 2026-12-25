import json

from rulecheck.check import FIELDS, to_markdown, verify_quotes


def test_verify_quotes_accepts_exact_and_whitespace_variants():
    pages = {"rules": "Participants must be at least   18 years old.\nStudents only."}
    v = verify_quotes({"eligible": "Students only", "deadline": "must be at least 18 years old",
                       "video_required": "a video is required"}, pages)
    assert v == {"eligible": True, "deadline": True, "video_required": False}


def test_markdown_flags_unverified_quotes_and_unread_pages():
    r = {"contest": "X", "model": "m", "raw": "", "unread_pages": ["registration"],
         "answer": {"eligible": "yes", "evidence": {"eligible": "Everyone."}, "questions_for_organizer": ["Q?"]},
         "quote_verified": {"eligible": False},
         "stats": {"model_calls": 2, "tool_calls": 1, "input_tokens": 10, "output_tokens": 5, "seconds": 1.0}}
    md = to_markdown(r)
    assert "UNVERIFIED" in md and "never opened: registration" in md and "- Q?" in md
    for k in FIELDS:
        assert f"| {k} |" in md


def test_markdown_handles_unparseable_reply():
    r = {"contest": "X", "model": "m", "raw": "sorry", "unread_pages": [], "answer": None,
         "quote_verified": {}, "stats": {}}
    assert "did not return a readable checklist" in to_markdown(r)


def test_combine_sources_flags_conflict():
    from rulecheck.agent import combine_sources
    assert combine_sources({"overview": "yes", "rules": "yes", "registration": "no"}) == "conflict"
    assert combine_sources({"overview": "yes", "rules": "unknown", "registration": "yes"}) == "yes"
    assert combine_sources({"overview": "no", "rules": "no", "registration": "unknown"}) == "no"
    assert combine_sources({}) == "unknown"


def test_judge_quote_rules():
    from rulecheck.agent import judge_quote
    page = "Eligibility requirements: Ages 13+ only; Students only; All countries."
    assert judge_quote("Ages 13+ only; Students only", page) == "no"
    assert judge_quote("Anyone between the ages of 13-18 is eligible", "Anyone between the ages of 13-18 is eligible to join.") == "no"
    assert judge_quote("Participants must be at least 18 years old.", "Participants must be at least 18 years old.") == "yes"
    assert judge_quote("made-up sentence", page) == "unknown"   # not in the page -> ignored
    assert judge_quote("anything", None) == "unknown"           # section not captured


def test_a_quote_with_no_words_is_not_verified():
    v = verify_quotes({"eligible": '""', "deadline": " ", "video_required": "."}, {"rules": 'Say "hi". Done.'})
    assert v == {"eligible": False, "deadline": False, "video_required": False}


def test_a_quote_must_stand_on_one_page_as_whole_words():
    pages = {"overview": "Open to everyone", "rules": "in the United States. No cashback."}
    v = verify_quotes({"eligible": "everyone in the United States", "top_prize_cash": "cash"}, pages)
    assert v == {"eligible": False, "top_prize_cash": False}


def test_curly_quotes_and_dashes_do_not_hide_a_real_quote():
    pages = {"rules": "Entrants must follow the Sponsor\u2019s rules. Ages 13\u201318."}
    v = verify_quotes({"eligible": "Ages 13-18", "new_work_only": "the Sponsor's rules"}, pages)
    assert v == {"eligible": True, "new_work_only": True}


class FakeClient:
    """Reads one page per step, then sends `final`."""

    def __init__(self, page_names, final):
        from types import SimpleNamespace as NS
        replies = [NS(content="", tool_calls=[NS(id=str(i), function=NS(name="read_page", arguments=json.dumps({"page": p})))])
                   for i, p in enumerate(page_names)] + [NS(content=final, tool_calls=None)]
        self.chat = NS(completions=NS(create=lambda **_: NS(usage=None, choices=[NS(message=replies.pop(0))])))


def test_reads_more_pages_than_the_default_step_limit():
    from rulecheck.check import run_check
    pages = {f"p{i}": "Open to everyone." for i in range(10)}
    r = run_check(FakeClient(pages, '{"eligible": "yes", "evidence": {"eligible": "Open to everyone."}}'), "m", "X", pages, "me")
    assert r["answer"] and r["unread_pages"] == [] and r["quote_verified"] == {"eligible": True}


def test_evidence_in_the_wrong_shape_is_no_evidence():
    from rulecheck.check import run_check
    pages = {"rules": "Open to everyone."}
    for bad in ('["Open to everyone."]', '"Open to everyone."', "null"):
        r = run_check(FakeClient(pages, '{"eligible": "yes", "evidence": %s}' % bad), "m", "X", pages, "me")
        assert r["quote_verified"] == {} and "| eligible | yes |  |" in to_markdown(r)


def test_a_quote_over_two_lines_stays_in_its_table_row():
    r = {"contest": "X", "model": "m", "raw": "", "unread_pages": [],
         "answer": {"eligible": "yes", "evidence": {"eligible": "Open to\neveryone"}, "questions_for_organizer": "Is it?"},
         "quote_verified": {"eligible": True},
         "stats": {"model_calls": 1, "tool_calls": 1, "input_tokens": 1, "output_tokens": 1, "seconds": 1.0}}
    md = to_markdown(r)
    assert "| eligible | yes | Open to everyone (verified) |" in md and "\n- Is it?\n" in md
