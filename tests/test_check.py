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
