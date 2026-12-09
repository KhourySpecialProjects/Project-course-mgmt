"""Filling in students from Linear, Coolify, and GitHub (app/teams/roster.py)."""

import pytest
from sqlalchemy.orm import Session

from app.teams import roster
from app.teams.models import Team, TeamMember
from app.teams.roster import Person


def person(name: str, email: str = "", github: str = "", *sources: str) -> Person:
    return Person(name=name, email=email, github=github, sources=set(sources) or {"linear"})


def test_loose_matches_join_the_same_student() -> None:
    people = [
        person("Lauren Li", "li.laure@northeastern.edu", "", "linear"),
        person("Vince Schacknies", "schacknies.v@northeastern.edu", "", "linear"),
        person("Kylan Chen", "chen.kyl@northeastern.edu", "", "linear"),
        person("naik.abh", "naik.abh@northeastern.edu", "", "coolify"),
        # From GitHub: a nickname login, a longer first name, a personal email.
        person("KylanZzz", "kylan@gmail.com", "KylanZzz", "github"),
        person("Vincent Schacknies", "", "vschac", "github"),
        person("Abhir Naik", "abhir@gmail.com", "Beer146", "github"),
        person("Lauren Li", "", "xiao-mao88", "github"),
    ]
    merged = {p.name: p for p in roster._merge_loose(people)}
    assert set(merged) == {"Lauren Li", "Vince Schacknies", "Kylan Chen", "Abhir Naik"}
    assert merged["Kylan Chen"].github == "KylanZzz"
    assert merged["Kylan Chen"].email == "chen.kyl@northeastern.edu"
    assert merged["Vince Schacknies"].github == "vschac"
    # The username was replaced by the real name from GitHub.
    assert merged["Abhir Naik"].email == "naik.abh@northeastern.edu"


def test_an_ambiguous_match_is_left_alone() -> None:
    people = [
        person("Sean May", "may.se@northeastern.edu"),
        person("Sean Mayer", "mayer.se@northeastern.edu"),
        person("seanm", "", "seanm", "github"),
    ]
    assert len(roster._merge_loose(people)) == 3


def test_ai_and_bot_commit_authors_are_not_people() -> None:
    assert not roster._is_person(person("Claude", "noreply@anthropic.com", "claude", "github"))
    assert not roster._is_person(person("dependabot", "", "dependabot[bot]", "github"))
    assert roster._is_person(person("Sean Behan", "", "swbehan", "github"))


def test_apply_adds_and_fills_in_but_never_overwrites(db: Session) -> None:
    team = Team(name="Before Dawn", links=[], members=[])
    team.members.append(TeamMember(name="Alison Ye", email="", github_username="ali-typed"))
    db.add(team)
    db.commit()

    changes = roster.apply(
        db,
        team,
        [
            person("Alison Ye", "ye.ali@northeastern.edu", "alisony755"),
            person("Kelly Chan", "chan.kelly@northeastern.edu", "kwc88"),
        ],
    )
    assert changes == ["Alison Ye: added email ye.ali@northeastern.edu", "Added Kelly Chan"]
    alison = next(m for m in team.members if m.name == "Alison Ye")
    assert alison.github_username == "ali-typed"  # typed by hand: kept
    assert roster.apply(db, team, [person("Kelly Chan", "chan.kelly@northeastern.edu")]) == []


def test_only_the_course_orgs_repos_and_never_github_alone(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.credentials.service import save
    from app.users.models import User

    admin = User(email="ta@example.com", full_name="TA", is_superuser=True, password_hash="x")
    db.add(admin)
    db.commit()
    save(db, user_id=None, key="github_org", value="KhourySpecialProjects", updated_by=admin)
    db.commit()
    repos = ["KhourySpecialProjects/ssa-portal", "coollabsio/coolify-examples"]
    assert roster.course_repos(db, repos) == ["KhourySpecialProjects/ssa-portal"]

    # A contributor found only on GitHub isn't added; one also in Linear gets a username.
    team = Team(name="Nimbus", links=[], members=[])
    db.add(team)
    db.commit()
    monkeypatch.setattr(
        roster,
        "_linear",
        lambda *a: ([person("Vince Schacknies", "schacknies.v@northeastern.edu")], set()),
    )
    monkeypatch.setattr(roster, "_coolify", lambda *a: [])
    monkeypatch.setattr(
        roster,
        "_github",
        lambda *a: [
            person("Vince Schacknies", "", "vschac", "github"),
            person("Andras Bacsai", "andras@example.com", "andrasbacsai", "github"),
        ],
    )
    [found] = roster.discover(db, admin, [team]).values()
    assert [(p.name, p.github) for p in found] == [("Vince Schacknies", "vschac")]
