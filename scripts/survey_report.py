"""
What the "Have your say" survey says so far: a count for every choice, then the
feature ideas in people's own words. Read-only. Email addresses are left out
unless --emails is given, and are only there for people who ticked the box
agreeing to one email when paid features open. Send that one email, then delete
the addresses: they were given for nothing else.

On the live machine:
  fly ssh console --app blockchain-research-platform -C "sh -c 'cd /app && python scripts/survey_report.py'"
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
from dashboards.views import survey  # noqa: E402


def summarise(rows):
    """{question: [(choice, count)]} in the order the survey asks, every choice listed."""
    single = {"Who": ("role", survey.ROLES), "Pay a month": ("price_band", survey.PRICES)}
    multi = {"Use it for": ("uses", survey.USES), "Would pay for": ("features", survey.FEATURES),
             "Would pay with": ("payment_methods", survey.PAYMENTS)}
    out = {}
    for title, (key, choices) in single.items():
        counts = Counter(r[key] for r in rows)
        out[title] = [(c, counts[c]) for c in choices]
    for title, (key, choices) in multi.items():
        counts = Counter(c for r in rows for c in r[key])
        out[title] = [(c, counts[c]) for c in choices]
    return out


def main(argv):
    rows = db.survey_rows()
    if not rows:
        print("No survey answers yet.")
        return 0
    print(f"{len(rows)} answer(s), {rows[0]['created_at']:%d %b %Y} to {rows[-1]['created_at']:%d %b %Y}\n")
    for title, counts in summarise(rows).items():
        print(title)
        for choice, n in counts:
            print(f"  {n:>4}  {choice}")
        print()
    ideas = [r["feature_idea"] for r in rows if r["feature_idea"]]
    print(f"Feature ideas ({len(ideas)})")
    for idea in ideas:
        print(f"  - {idea}")
    if "--emails" in argv:
        emails = sorted({r["email"].lower() for r in rows if r["email"]})
        print(f"\nConsented email addresses ({len(emails)})")
        for email in emails:
            print(f"  {email}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
