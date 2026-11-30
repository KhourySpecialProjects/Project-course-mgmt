"""Calls to Linear's GraphQL API (https://linear.app/developers/graphql).

The only file in this module that talks to Linear. Every function takes the
API key to use; read it with ``get_user_credential(db, user, "linear_api_key")``.
"""

from dataclasses import dataclass, replace
from typing import Any

from app.core import http
from app.core.cache import TtlCache, token_key
from app.core.http import ExternalServiceError
from app.core.naming import best_match

API_URL = "https://api.linear.app/graphql"
# The workspace's teams, searched on every keystroke of the Add team form. Creating or
# joining a team clears these.
_visible_teams = TtlCache(60)
_hidden = TtlCache(60)
APP_URL = "https://linear.app"
MAX_PAGES = 10


class NotAMemberError(ExternalServiceError):
    """A private team the API key's owner isn't in; ``join_team`` can fix it."""


def not_a_member(name: str) -> str:
    return (
        f"{name} is a private Linear team and you're not a member, so Linear hides its "
        "issues from your API key. Join the team (here, or in Linear) and this fills in."
    )


@dataclass(frozen=True)
class LinearTeam:
    id: str
    key: str
    name: str
    url: str
    # False for a private team the key's owner isn't in: it can be linked (so nobody
    # creates a duplicate), but its issues stay hidden until they join it.
    member: bool = True


def _first_error(errors: Any) -> str:
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        first = errors[0]
        extensions = first.get("extensions") or {}
        return str(extensions.get("userPresentableMessage") or first.get("message") or first)
    return str(errors)


def _graphql(api_key: str, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    # Personal API keys go in the Authorization header as-is (no "Bearer").
    try:
        data = http.request_json(
            "POST",
            API_URL,
            headers={"Authorization": api_key},
            body={"query": query, "variables": variables or {}},
        )
    except http.HttpError as err:
        if err.status == 0:
            raise ExternalServiceError(f"Couldn't reach Linear: {err.reason}") from None
        if err.status == 401:
            raise ExternalServiceError(
                "Linear rejected your API key. Replace it with a valid one."
            ) from None
        body = err.body if isinstance(err.body, dict) else {}
        message = _first_error(body["errors"]) if body.get("errors") else err.detail()
        raise ExternalServiceError(f"Linear error: {message}") from None
    if not isinstance(data, dict):
        raise ExternalServiceError("Linear sent an unexpected response.")
    if data.get("errors"):
        raise ExternalServiceError(f"Linear error: {_first_error(data['errors'])}")
    result: dict[str, Any] = data.get("data") or {}
    return result


_FIND_TEAMS = """
query WorkbenchTeams {
  organization { urlKey }
  teams(first: 250) { nodes { id key name } }
}
"""

# Linear leaves private teams you're not in out of ``teams``, but every team's
# workflow states still name it, so this finds them too.
_ALL_TEAMS = """
query WorkbenchAllTeams($after: String) {
  workflowStates(first: 250, after: $after) {
    nodes { team { id key name } }
    pageInfo { hasNextPage endCursor }
  }
}
"""

_CREATE_TEAM = """
mutation WorkbenchCreateTeam($input: TeamCreateInput!) {
  teamCreate(input: $input) { success team { id key name } }
}
"""


def _to_team(node: dict[str, Any], url_key: str) -> LinearTeam:
    return LinearTeam(
        id=str(node["id"]),
        key=str(node["key"]),
        name=str(node["name"]),
        url=f"{APP_URL}/{url_key}/team/{node['key']}",
    )


def _hidden_teams(api_key: str, url_key: str, visible: set[str]) -> list[LinearTeam]:
    """Private teams the key's owner isn't in (``member=False``)."""
    hidden: dict[str, LinearTeam] = {}
    after = None
    for _ in range(MAX_PAGES):
        data = _graphql(api_key, _ALL_TEAMS, {"after": after})
        states = data.get("workflowStates") or {}
        for node in states.get("nodes") or []:
            team = node.get("team") if isinstance(node, dict) else None
            if isinstance(team, dict) and team.get("id") and str(team["id"]) not in visible:
                hidden[str(team["id"])] = replace(_to_team(team, url_key), member=False)
        page = states.get("pageInfo") or {}
        if not page.get("hasNextPage") or not page.get("endCursor"):
            break
        after = page["endCursor"]
    return list(hidden.values())


def find_team(api_key: str, name: str) -> tuple[LinearTeam | None, str]:
    """The workspace's team matching ``name`` (see ``best_match``), or None.

    Includes private teams the key's owner isn't in (``member=False``), so a team that
    exists is never created twice. Also returns the workspace's URL key (the ``acme``
    in linear.app/acme/...), which ``create_team`` needs.
    """
    found = _visible_teams.get(token_key(api_key), lambda: _graphql(api_key, _FIND_TEAMS))
    url_key = str((found.get("organization") or {}).get("urlKey") or "")
    nodes = (found.get("teams") or {}).get("nodes") or []
    teams = [_to_team(n, url_key) for n in nodes if isinstance(n, dict)]
    team = best_match(name, teams, names=lambda t: [t.name])
    if team is None:
        visible = {t.id for t in teams}
        teams += _hidden.get(
            (token_key(api_key), url_key), lambda: _hidden_teams(api_key, url_key, visible)
        )
        team = best_match(name, teams, names=lambda t: [t.name])
    return team, url_key


def create_team(api_key: str, name: str, url_key: str) -> LinearTeam:
    # Linear picks the team's short key (used in issue ids, e.g. TEA-12) from the name.
    _visible_teams.clear()
    _hidden.clear()
    created = _graphql(api_key, _CREATE_TEAM, {"input": {"name": name}})
    payload = created.get("teamCreate") or {}
    if not payload.get("success") or not payload.get("team"):
        raise ExternalServiceError("Linear didn't create the team.")
    return _to_team(payload["team"], url_key)


_VIEWER = "query WorkbenchViewer { viewer { id } }"

_MEMBERSHIP = """
query WorkbenchMembership($id: String!) {
  viewer { teams(first: 250) { nodes { id } } }
  team(id: $id) { private }
}
"""


def needs_joining(api_key: str, team_id: str) -> bool:
    """True if the team is private and the API key's owner isn't in it."""
    data = _graphql(api_key, _MEMBERSHIP, {"id": team_id})
    team = data.get("team")
    if not isinstance(team, dict) or not team.get("private"):
        return False
    mine = ((data.get("viewer") or {}).get("teams") or {}).get("nodes") or []
    return team_id not in {str(t.get("id")) for t in mine if isinstance(t, dict)}


_JOIN_TEAM = """
mutation WorkbenchJoinTeam($team: String!, $user: String!) {
  teamMembershipCreate(input: { teamId: $team, userId: $user }) { success }
}
"""


def join_team(api_key: str, team_id: str) -> None:
    """Add the API key's owner to the team, as a regular member. Nothing else changes."""
    _visible_teams.clear()
    _hidden.clear()
    try:
        viewer = (_graphql(api_key, _VIEWER).get("viewer") or {}).get("id")
        if not viewer:
            raise ExternalServiceError("Linear didn't say whose API key this is.")
        done = _graphql(api_key, _JOIN_TEAM, {"team": team_id, "user": str(viewer)})
    except ExternalServiceError as err:
        raise ExternalServiceError(
            f"{str(err).rstrip('.')}. To join a private team, you need to be a Linear "
            "workspace admin (or be added by one of its members), and your API key needs "
            "write access."
        ) from None
    if not (done.get("teamMembershipCreate") or {}).get("success"):
        raise ExternalServiceError("Linear didn't add you to the team.")


_TEAM_ACTIVITY = """
query WorkbenchTeamActivity($id: String!) {
  viewer { teams(first: 250) { nodes { id } } }
  team(id: $id) {
    name
    key
    private
    issues(first: 50, orderBy: updatedAt) {
      nodes {
        identifier title url updatedAt completedAt
        state { name type }
        assignee { name }
      }
    }
  }
}
"""


def team_activity(api_key: str, team_id: str) -> dict[str, Any]:
    """The team's 50 most recently updated issues, and how many are in each kind of state."""
    data = _graphql(api_key, _TEAM_ACTIVITY, {"id": team_id})
    team = data.get("team")
    if not isinstance(team, dict):
        raise ExternalServiceError(
            "Linear didn't return this team. Your API key may be from a different Linear "
            "workspace, or you may not be a member of a private team."
        )
    my_teams = ((data.get("viewer") or {}).get("teams") or {}).get("nodes") or []
    if team.get("private") and team_id not in {str(t.get("id")) for t in my_teams}:
        # Linear answers with the team but none of its issues.
        raise NotAMemberError(not_a_member(str(team.get("name") or "This team")))
    issues = [i for i in (team.get("issues") or {}).get("nodes") or [] if isinstance(i, dict)]
    counts: dict[str, int] = {}
    for i in issues:
        kind = str((i.get("state") or {}).get("type") or "unknown")
        counts[kind] = counts.get(kind, 0) + 1
    return {
        "name": team.get("name", ""),
        "key": team.get("key", ""),
        "counts": counts,
        "issues": [
            {
                "identifier": i.get("identifier", ""),
                "title": i.get("title", ""),
                "url": i.get("url", ""),
                "updated_at": i.get("updatedAt", ""),
                "completed_at": i.get("completedAt"),
                "state": (i.get("state") or {}).get("name", ""),
                "state_type": (i.get("state") or {}).get("type", ""),
                "assignee": (i.get("assignee") or {}).get("name"),
            }
            for i in issues
        ],
    }


_TEAM_MEMBERS = """
query WorkbenchTeamMembers($id: String!) {
  team(id: $id) { members(first: 250) { nodes { name displayName email admin active } } }
}
"""


def team_members(api_key: str, team_id: str) -> list[dict[str, Any]]:
    """The team's active members: name, displayName, email, and admin (workspace admin)."""
    data = _graphql(api_key, _TEAM_MEMBERS, {"id": team_id})
    nodes = (((data.get("team") or {}).get("members") or {}).get("nodes")) or []
    return [m for m in nodes if isinstance(m, dict) and m.get("active", True)]
