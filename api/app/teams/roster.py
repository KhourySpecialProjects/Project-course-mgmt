"""Filling in each team's students from what the services already know.

- **Linear:** the members of the team's Linear team, with names and emails. Workspace
  admins are staff (professors, TAs), not students.
- **Coolify:** the members of the team's Coolify team (often just a username and email).
- **GitHub:** the contributors to the team's project repository, matched to the people
  above by the email or name on their commits (or their GitHub profile's name), which
  gives each student's GitHub username.

Staff are left out: the workbench's own users, Linear workspace admins, and anyone who
shows up on most teams (professors and TAs are in every team's Coolify and Linear).
Students are only ever added, or have missing details filled in; nobody is removed and
nothing typed by hand is overwritten.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.http import ExternalServiceError
from app.credentials.service import get_user_credential
from app.teams.models import Team, TeamMember
from app.users.models import User


@dataclass
class Person:
    name: str
    email: str = ""
    github: str = ""
    # Where they were found, e.g. {"linear", "coolify"}.
    sources: set[str] = field(default_factory=set)


def _norm(name: str) -> str:
    return re.sub(r"[^a-z]", "", name.lower())


def _looks_like_username(name: str) -> bool:
    """ "naik.abh@northeastern.edu", "thati.a", "kwc88": not a real name."""
    return "@" in name or " " not in name.strip()


def _same(a: Person, b: Person) -> bool:
    if a.email and b.email and a.email.lower() == b.email.lower():
        return True
    if a.github and b.github and a.github.lower() == b.github.lower():
        return True
    return bool(_norm(a.name)) and _norm(a.name) == _norm(b.name)


# Commit authors that aren't people (AI assistants, bots).
_NOT_PEOPLE = {"claude", "copilot", "github-actions", "dependabot", "renovate", "devin-ai"}


def _is_person(p: Person) -> bool:
    login, email = p.github.lower(), p.email.lower()
    return not (
        login in _NOT_PEOPLE
        or login.endswith("[bot]")
        or email.endswith("@anthropic.com")
        or p.name.strip().lower() in _NOT_PEOPLE
    )


def _name_parts(p: Person) -> list[tuple[str, str]]:
    """Possible (first, last) for a person, in lower case letters only.

    From a real name ("Lauren Li" -> ("lauren", "li")), and from a Northeastern-style
    username or email, which is last.first ("li.laure@..." -> ("laure", "li")).
    """
    parts = []
    words = [w for w in re.split(r"[\s]+", p.name.strip()) if w]
    if len(words) >= 2 and "@" not in p.name:
        parts.append((_norm(words[0]), _norm(words[-1])))
    for handle in (p.email.split("@")[0], p.name.split("@")[0]):
        last, dot, first = handle.partition(".")
        if dot and _norm(last) and _norm(first):
            parts.append((_norm(first), _norm(last)))
    return [(f, last) for f, last in parts if f and last]


def _probably_same(a: Person, b: Person) -> bool:
    """A looser match: same last name and compatible first names ("Vince" / "Vincent",
    "laure" / "Lauren"), or a GitHub username that contains their first or last name."""
    for fa, la in _name_parts(a):
        for fb, lb in _name_parts(b):
            if la == lb and len(la) >= 2 and (fa.startswith(fb) or fb.startswith(fa)):
                return True
    for person, other in ((a, b), (b, a)):
        login = _norm(person.github)
        if login and not other.github:
            for first, last in _name_parts(other):
                if (len(first) >= 4 and first in login) or (len(last) >= 4 and last in login):
                    return True
    return False


def _combine(into: Person, other: Person) -> None:
    into.email = into.email or other.email
    into.github = into.github or other.github
    if _looks_like_username(into.name) and not _looks_like_username(other.name):
        into.name = other.name
    into.sources |= other.sources


def _merge(people: list[Person], new: Person) -> None:
    for p in people:
        if _same(p, new):
            _combine(p, new)
            return
    people.append(new)


def _rank(p: Person) -> int:
    """Linear first, then Coolify, then GitHub."""
    return 0 if "linear" in p.sources else 1 if "coolify" in p.sources else 2


def _merge_loose(people: list[Person]) -> list[Person]:
    """Combine people who are probably the same, when exactly one other person fits."""
    merged = list(people)
    changed = True
    while changed:
        changed = False

        def fits(p: Person) -> list[Person]:
            return [q for q in merged if q is not p and _probably_same(p, q)]

        for p in merged:
            mine = fits(p)
            # Only when each is the other's one and only match.
            if len(mine) == 1 and fits(mine[0]) == [p] and not (p.github and mine[0].github):
                # Keep the school-side record (its email is the student's own).
                keep, drop = sorted((p, mine[0]), key=_rank)
                _combine(keep, drop)
                merged.remove(drop)
                changed = True
                break
    return merged


# --- each service -------------------------------------------------------------------


def _linear(db: Session, user: User, team: Team) -> tuple[list[Person], set[str]]:
    """(students, staff emails) from the team's Linear team."""
    from app.modules.linear import client as linear

    link = next((x for x in team.links if x.service_id == "linear"), None)
    api_key = get_user_credential(db, user, "linear_api_key")
    if link is None or not link.external_id or api_key is None:
        return [], set()
    students, staff = [], set()
    for m in linear.team_members(api_key, link.external_id):
        email = str(m.get("email") or "").lower()
        if m.get("admin"):
            staff.add(email)
            continue
        name = str(m.get("name") or "")
        if "@" in name and m.get("displayName"):
            name = str(m["displayName"])
        students.append(Person(name=name or email, email=email, sources={"linear"}))
    return students, staff


def _coolify(db: Session, team: Team) -> list[Person]:
    from app.modules.coolify.service import CoolifyError, client_for

    try:
        client = client_for(db, team)
        status_code, members = client.raw("GET", "/teams/current/members")
    except (CoolifyError, ExternalServiceError):
        return []
    if status_code != 200 or not isinstance(members, list):
        return []
    return [
        Person(
            name=str(m.get("name") or m.get("email") or ""),
            email=str(m.get("email") or "").lower(),
            sources={"coolify"},
        )
        for m in members
        if isinstance(m, dict) and (m.get("name") or m.get("email"))
    ]


# GitHub login -> (commit email, commit name, profile name); saves calls on later runs.
_github_people: dict[str, tuple[str, str, str]] = {}


def course_repos(db: Session, repos: Iterable[str]) -> list[str]:
    """The "owner/name" repositories that belong to the course's GitHub organization."""
    from app.credentials.service import get_system_credential
    from app.modules.github.module import org_name

    org = get_system_credential(db, "github_org")
    if org is None:
        return []
    owner = org_name(org).lower()
    return [r for r in repos if r.split("/", 1)[0].lower() == owner]


def _github(db: Session, user: User, team: Team) -> list[Person]:
    """Contributors to the team's project repository (bots left out)."""
    from app.modules.coolify.service import deployed_repos, github_repo
    from app.modules.github import client as github

    token = get_user_credential(db, user, "github_token")
    if token is None:
        return []
    # Only the course organization's repositories: a team may also deploy a public
    # example or template, whose contributors aren't its students.
    repos = course_repos(db, deployed_repos(db, team))
    link = next((x for x in team.links if x.service_id == "github"), None)
    linked = github_repo(link.url.split("github.com/", 1)[-1]) if link else None
    if not repos and linked:
        repos = course_repos(db, [linked])
    people = []
    for full in repos[:2]:
        try:
            contributors = github.contributors(token, full)
        except ExternalServiceError:
            continue
        for c in contributors:
            login = str(c.get("login") or "")
            if not login or c.get("type") == "Bot" or login.endswith("[bot]"):
                continue
            if login not in _github_people:
                try:
                    _github_people[login] = github.person(token, full, login)
                except ExternalServiceError:
                    _github_people[login] = ("", "", "")
            email, commit_name, profile_name = _github_people[login]
            if email.endswith("noreply.github.com"):
                email = ""
            name = profile_name or commit_name or login
            people.append(Person(name=name, email=email.lower(), github=login, sources={"github"}))
    return people


# --- putting it together -------------------------------------------------------------


def discover(db: Session, user: User, teams: list[Team]) -> dict[int, list[Person]]:
    """Each team's students, as far as the services can tell (staff left out)."""
    staff_emails = {u.email.lower() for u in db.scalars(select(User)) if u.email}
    staff_names = {_norm(u.full_name) for u in db.scalars(select(User)) if u.full_name}
    found: dict[int, list[Person]] = {}
    seen_in: dict[str, set[int]] = {}
    for team in teams:
        people: list[Person] = []
        try:
            linear, admins = _linear(db, user, team)
        except ExternalServiceError:
            linear, admins = [], set()
        staff_emails |= admins
        coolify = _coolify(db, team)
        for p in linear + coolify:
            _merge(people, p)
            if p.email:
                seen_in.setdefault(p.email, set()).add(team.id)
        for p in _github(db, user, team):
            if _is_person(p):
                _merge(people, p)
        people = _merge_loose(people)
        # GitHub only fills in details: a contributor nobody else knows (not in the team's
        # Linear or Coolify) isn't added as a student.
        found[team.id] = [p for p in people if p.sources != {"github"}]
    # Professors and TAs are in (nearly) every team; students are in one.
    if len(teams) >= 3:
        cutoff = max(3, (len(teams) + 1) // 2)
        staff_emails |= {e for e, ids in seen_in.items() if len(ids) >= cutoff}
    for team_id, people in found.items():
        found[team_id] = [
            p
            for p in people
            if p.email not in staff_emails
            and _norm(p.name) not in staff_names
            and not (p.email and p.email in staff_emails)
        ]
    return found


def apply(db: Session, team: Team, people: list[Person]) -> list[str]:
    """Add the students who aren't on the team yet and fill in missing details.

    Returns what changed, e.g. ["Added Alison Ye", "Kylan Chen: added GitHub KylanZzz"].
    """
    changes = []
    for p in people:
        current = next(
            (
                m
                for m in team.members
                if _same(Person(name=m.name, email=m.email, github=m.github_username), p)
            ),
            None,
        )
        if current is None:
            team.members.append(
                TeamMember(name=p.name[:200], email=p.email[:320], github_username=p.github[:100])
            )
            changes.append(f"Added {p.name}")
            continue
        filled = []
        if p.email and not current.email:
            current.email = p.email[:320]
            filled.append(f"email {p.email}")
        if p.github and not current.github_username:
            current.github_username = p.github[:100]
            filled.append(f"GitHub {p.github}")
        if filled:
            changes.append(f"{current.name}: added {', '.join(filled)}")
    if changes:
        db.commit()
    return changes
