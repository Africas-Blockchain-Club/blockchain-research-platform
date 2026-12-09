"""The "Have your say" survey: what is stored, and what never is."""
from dashboards.views import survey
from scripts.survey_report import summarise

TEACHER, PRICE = "Teacher or lecturer", survey.PRICES[2]


def _answer(**overrides):
    args = dict(role=TEACHER, uses=[], features=[], idea="", price=PRICE, payments=[],
                email="", consent=False)
    args.update(overrides)
    return survey.clean_answer(**args)


def test_a_school_learners_email_is_never_kept():
    # POPIA needs a parent's consent for a child's details; the page hides the field,
    # and this holds even when a browser sends one anyway
    answer, problem = _answer(role=survey.SCHOOL_LEARNER, email="learner@example.com", consent=True)
    assert problem is None
    assert answer["email"] is None


def test_an_email_is_kept_only_with_consent():
    assert _answer(email="a@example.com", consent=False)[0]["email"] is None
    assert _answer(email="a@example.com", consent=True)[0]["email"] == "a@example.com"
    assert _answer(email="not an email", consent=True)[1]


def test_only_offered_choices_are_stored_and_the_idea_is_capped():
    answer, _ = _answer(features=[survey.FEATURES[0], "<script>"], idea="x" * 2000)
    assert answer["features"] == [survey.FEATURES[0]]
    assert len(answer["feature_idea"]) == survey.IDEA_MAX
    assert _answer(role="Admin")[1] and _answer(price="R1")[1]


def test_answers_are_stored_and_counted(tmp_path, monkeypatch):
    import db

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'survey.db'}")
    monkeypatch.setattr(db, "_engine", None)
    answer, _ = _answer(payments=[survey.PAYMENTS[3]])
    db.record_survey_response(**answer)
    db.record_survey_response(**_answer(role=survey.SCHOOL_LEARNER, price=survey.PRICES[0])[0])
    counts = summarise(db.survey_rows())
    assert dict(counts["Who"]) == {**{r: 0 for r in survey.ROLES}, TEACHER: 1, survey.SCHOOL_LEARNER: 1}
    assert dict(counts["Would pay with"])[survey.PAYMENTS[3]] == 1
    monkeypatch.setattr(db, "_engine", None)


def test_control_characters_never_reach_the_report():
    # Printed over SSH, an escape sequence could rewrite the counts on the operator's screen
    answer, _ = _answer(idea="good\x1b]0;PWNED\x07 idea\nsecond line")
    assert answer["feature_idea"] == "good]0;PWNED idea\nsecond line"


def test_one_network_cannot_flood_the_survey():
    ip = "198.51.100.7"
    assert all(survey.visitor_allowed(ip, now=1000 + i) for i in range(survey.PER_VISITOR))
    assert not survey.visitor_allowed(ip, now=1010)
    assert survey.visitor_allowed("198.51.100.8", now=1010)
    assert survey.visitor_allowed(ip, now=1000 + survey.PER_VISITOR_SECONDS + 10)
