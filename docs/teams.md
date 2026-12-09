# Teams

The **Teams** section of the dashboard has one card per student project team. Each card holds the team's links: its GitHub repository, Linear team, Coolify server, and RepoPulse page, plus anything else the team uses (a Figma file, a Slack channel, a docs site, ...).

```
┌──────────────────────────────────────────────┐
│ Before Dawn                              ⋯   │
│ [GitHub ↗] [Linear +] [Coolify ↗]            │
│ [RepoPulse ↗] [Figma ↗]                      │
└──────────────────────────────────────────────┘
```

## Adding a team

**Add team** opens one form with everything in it. Only the name is required.

1. **Type the team's name.** As you type, the workbench uses your API keys to look for the team's repository, Linear team, and server, and fills in the links it finds (see [how names are matched](#how-names-are-matched)). Searching never creates anything.
2. **Check each service's row.** It says what was found, or why it couldn't look (e.g. a missing API key, with what to add). You can type or paste a different link into any row, or clear it.
3. **Anything not found is ticked to be created** when you add the team ("Create a new repository when adding the team"), for services that create things (GitHub and Linear). Untick it to leave it for later; the team's card will show a dashed button for it.
4. **Other links** (optional): add any number of extra links, such as Figma or Slack, each with a name.

Clicking **Add team** saves the team and its links together, then creates whatever is ticked, one service at a time. If one of those fails (say GitHub refuses), the team is still added, you get a message saying what went wrong, and the dashed button on its card lets you try again.

Something already linked to a different team is shown with a warning and not filled in.

## The team cards

- **Solid button (↗):** opens the link in a new tab. Hover over it to see what it points to, e.g. `KhourySpecialProjects/ssa-portal` (the team's **project**, the repository its Coolify apps deploy from) or `BeforeDawn · 167.99.6.42`. The **Coolify** button opens the Coolify tab of the team's page instead.
- **Everything else on a card opens the team's page at the matching place:** its name opens the page, its students' initials open its students, and its status badges ("2/2 running", "1 update available") open its Coolify tab at its apps. Links into the page look like `/teams/<id>?tab=coolify&focus=apps`; `tab` is `overview`, `updates`, or `coolify`, and `focus` scrolls to `students`, `github`, `linear`, `servers`, or `apps`.
- **Dashed button (+):** the team doesn't have one yet. Click it to create (GitHub, Linear) or find (Coolify, RepoPulse) it. The dialog explains what will happen, and you can paste a link to an existing one instead.
- **⋯ menu:**
  - *Open Coolify panel*: see below.
  - *Find links* links everything that already exists for the team, in every service, without creating anything. Use it for teams added before their repo/team/server existed. The dashboard also does this **by itself for every team when it opens** (at most every ten minutes, quietly: the cards just update), so a repo or Linear team the students make later shows up without anyone clicking.
  - *Rename*, *Add link* (any other service), *Edit links* (change or remove links), and *Delete team*.

Any logged-in user can add, rename, and delete teams. Deleting a team, or removing a link, only changes the workbench. **Nothing is ever deleted in GitHub, Linear, Coolify, DigitalOcean, or RepoPulse.**

## What each button does

Each one acts **as you**, with your own API keys. If a key is missing, the dialog says which one and links to where to add it (see [API keys and tokens](api-keys.md)).

| Button | Links to | Creates, if missing | Needs |
| ------ | -------- | ------------------- | ----- |
| **GitHub** | The team's project repository: the one its Coolify apps deploy from, or else the organization's repo named after the team. | A **private repository** named after the team (*Team Alpha* → `team-alpha`), with a README so it isn't empty. | Your *GitHub personal access token*, and the *GitHub organization* (shared, set once by a superuser). To create repos, your token needs admin rights on the organization; a fine-grained token needs the organization as resource owner with **Administration: read and write**. |
| **Linear** | The team's Linear team. | A **Linear team** with the same name. Linear picks its short key (the `TEA` in `TEA-12`). | Your *Linear personal API key*. |
| **Coolify** | The course's Coolify dashboard, noting the team's server (its DigitalOcean droplet and IP address). | Nothing. Servers cost money, so the workbench only finds them. | Your *DigitalOcean API token* (**Tools → DigitalOcean**; read access to droplets is enough), and the *Coolify dashboard address* (shared, e.g. `https://coolify.cs4535.cloud`). |
| **RepoPulse** | The team's repository page in the course's RepoPulse (health, contributors, commit quality, pull requests). | Nothing. Repositories are added in RepoPulse. | Your *RepoPulse email* and *RepoPulse password*, and the *RepoPulse address* (shared, e.g. `https://repopulse.cs4535.cloud`). |

### Private Linear teams

Student teams are usually **private** in Linear, and Linear only shows a private team's issues to its members; no API key gets around that. So when the workbench links a team's Linear team (*Find links*, **Add team**, the card's button, or the dashboard's automatic check) and it's private and you're not in it, the workbench **joins it for you**, with your own key, as a regular member. Nothing else changes in Linear. Just typing a name in the **Add team** form never joins anything.

It also finds private teams you're not in (so the Linear button links the existing team rather than creating a duplicate). The dashboard's automatic check also joins private teams that were linked before you could join them. If joining isn't possible (Linear allows it for workspace admins, and the key needs write access), its updates say *"… is a private Linear team and you're not a member"* with a **Join team in Linear** button, and **Team activity** (`/activity`) has **Join N private Linear teams** to join them all at once.

### Coolify and DigitalOcean

The course runs **one Coolify dashboard** (the `coolify-control-plane-droplet`). Each student team is its own **Team in Coolify**, with its own DigitalOcean droplet (e.g. `BeforeDawn`) added as that team's server.

The workbench finds a team's droplet in DigitalOcean by its name or a tag, and links the team to the Coolify dashboard. **Coolify can't open a particular team from a link.** The current team is picked in Coolify's own team menu, and a link to a server page only works when that server's team is already the current one. So after clicking the button, switch to the team in Coolify. The Coolify tab's **Open Coolify** button copies the team's Coolify name (e.g. *Nimbus Practicum Team*) as it opens Coolify, and its tooltip says which team to pick.

Creating the team in Coolify isn't possible from the workbench: Coolify's API has no way to create teams.

If Coolify says it **refused this workbench's internet address**, add the address the message names to **Settings → Advanced → API and MCP → Allowed IPs**. A workbench running on a laptop gets a new address on each network (home, campus), so each one has to be allowed, or run the workbench on a server with a fixed address.

### RepoPulse

RepoPulse has no API keys, so the workbench signs in to it with your RepoPulse email and password (stored encrypted, like any key) and only reads. To find a team's page it looks for, in order:

1. a repository its **Coolify apps deploy from** (its project), then the **GitHub repository on its card**, matched by GitHub address;
2. a RepoPulse **collection** named after the team;
3. a RepoPulse **repository** named after the team.

If none matches, add the team's repository in RepoPulse, then use *Find links*, or paste the RepoPulse page with *Add link*.

## The team Coolify panel

Each team's page has a **Coolify** tab (`/teams/<id>?tab=coolify`, from the card's Coolify button or *⋯ → Open Coolify panel*; the old `/teams/<id>/coolify` still works) for doing in Coolify what you'd otherwise do there or through Coolify's MCP, without switching teams.

**Connecting a team (automatic).** Coolify API tokens only see their own team, so each team needs its own token, and Coolify's API has no way to create tokens. The workbench makes them itself:

1. Once, for the whole Coolify: turn on **Settings → Advanced → API and MCP → API access**.
2. Once, for you: add a **Coolify admin token** in your API keys (System settings → *Your API keys*). It must come from your main Coolify team, the one that owns the Coolify server, and have the **root** permission.

After that, every team connects itself: when its Coolify panel opens, when the Security page opens, and right after a team (or its Coolify link) is added. With the admin token, the workbench reads Coolify's SSH key for its own server, logs in to the Coolify server (the dashboard's address, as root), and runs Coolify's own token code (`createToken`, the same as its token page) for the team's Coolify team. The Coolify team is matched by the team's droplet IP, then by name, never the main team. The new token is called **course-workbench**, belongs to an owner or admin of that Coolify team, has **read, read:sensitive, write, deploy, and delete**, and is stored encrypted. Connecting again replaces it. If a token turns out to lack a permission the workbench now uses (Coolify 4.7 added a separate **delete** permission, for removing environment variables, apps, and projects), it's replaced the same way the first time an action needs it, and the action is retried. The token row on a team's Coolify tab only shows while there's something to do: the team has no token yet, or Coolify can't be read with it.

If a team can't be matched, or you'd rather not use an admin token, paste a token by hand on the team's panel: in Coolify, switch to the team, open **Keys & Tokens → API tokens**, and create one with those five permissions.

**What you can do**

| Area | Actions |
| ---- | ------- |
| Apps, databases, services | See status and where each runs (project / environment). **Redeploy** (apps: a fresh build without cache, pulling newer base images; services: pull the latest images), **restart**, **stop**, **start**. Coolify runs these in order, so **Stop** first cancels a deploy or restart that's still going (which would otherwise start the app again); pressing anything else while one is in progress says to wait. |
| Apps | **Logs** (last 500 lines), **deployments** with each one's log (and cancel a running one), **environment variables** (view, add, change, delete; locked values stay hidden). Redeploy afterwards for changes to take effect. |
| Security | Each resource's verdict from Coolify's image scans (*Update now*, *Update available*, *No fix yet*, *OK*) with critical/high/medium counts and known-exploited flags, and the full list of findings (package, version, fixed-in version, advisory). *Update now* on an app redeploys it, which is usually what fixes it. Problems in the team's own code or dependencies have to be fixed in their repository. |
| Anything else | **Advanced: Coolify API** at the bottom of the panel calls any route of the team's Coolify API with its token, the same routes Coolify's MCP uses: backups, rollbacks, scheduled tasks, domains, and so on, with examples that fill in the team's real ids. Reading is open to any logged-in user; anything other than GET needs a superuser and asks first. |
| Servers | **Auto image scans** on/off (Coolify then scans after each deploy and daily). **Check for updates** and **Install security updates** (or all updates) for the server's system packages. **Scan containers now** runs Grype, the scanner Coolify uses, on every running image. **Docker cleanup** frees disk space. **Proxy** views or changes the server's Traefik (see below). |

### New app (one team, or a whole class activity)

**New app** (on a team's Coolify tab for that team, or on the dashboard's Teams header with every Coolify-connected team ticked) asks for everything Coolify needs once: app name, repository (each team's **project**, the **repo on each card**, or **another repo**, e.g. `https://github.com/org/{team}-activity`), branch, build pack (Nixpacks, Railpack, Dockerfile, Docker Compose, static), port, domain (e.g. `https://{team}-act3.cs4535.cloud`), environment variables and build variables (`NAME=value` lines), and, under *Project and environment*, the Coolify project (default *Class activities*) and environment. `{team}` becomes each team's name in lower case with hyphens. Then, for each team in turn (each with its own result):

1. the project and environment are found or created in the team's Coolify, and the app goes on the team's server;
2. the app is created **through the team's GitHub App** in Coolify when that can read the repository (so private repos work), otherwise as a public repository (with a note);
3. the variables are set (build variables only at build time), a **DNS record** is added for the domain when [DNS](#dns) is set up, and it's **deployed** (untick *Deploy right away* to skip that).

Running it again for a team that already has an app with that name and repository doesn't make a second one.

### Setting up a team's server

**Set up server** (superusers; *Add a server* when the team already has one) does a whole new team server in one go, as a background job whose log the dialog shows:

1. the team's **Coolify team**: found on the course Coolify, or **created** there (named like the others, e.g. *Nimbus Practicum Team*, owned by Coolify's admin), and the team's own token, the same way [team tokens](#the-team-coolify-panel) are made;
2. an **SSH key** in that Coolify team: an existing server key, or a new ed25519 key the workbench makes and gives to Coolify;
3. a **DigitalOcean droplet** (region and size default to what the other team servers use, and the button shows the **monthly price**), Ubuntu with that key, monitoring on, tagged `course-workbench` and the team; or, with *A server that's already running*, its address, SSH port and user (and whether it's behind a **Cloudflare Tunnel**, whose hostname is then the address);
4. the server **added to the team's Coolify**, which validates it and installs Docker and its proxy;
5. a **DNS name** (`<team>.cs4535.cloud`, when DNS is set up) and the team card's Coolify link.

Anything that already exists is reused, so running it again after a problem picks up where it stopped. A team that already has a server is refused unless it's *Add a server*, so nobody pays for a second droplet by accident. Your DigitalOcean token needs **droplet:create, ssh_key:read, ssh_key:create** (and droplet:read) for this.

### Leftovers

*Find leftovers* (a server's ⋯ menu on the Coolify tab) scans the server over SSH, only reading, for what's taking space or clutter: **unused Docker networks**, **stopped containers and compose stacks** that aren't Coolify apps, **unused volumes**, **unused images** (the scanner's and those of Coolify apps that no longer exist are ticked; images Coolify keeps to roll back an existing app never are), and anything **Dokploy** left behind (its containers, swarm services, networks, volumes, and `/etc/dokploy`), plus Docker's disk use. Suggested items are ticked; anything that belongs to a Coolify app or service that still exists never is, and volumes (which may hold data) never are. Superusers can **Remove selected**: each item is checked again on the server first, so nothing the scan didn't find is ever removed. *Also remove unused networks in Coolify's daily cleanup* turns that on in Coolify's own scheduled cleanup. If Dokploy left Docker swarm mode on, the scan says so and how to turn it off.

Server updates and *Scan containers now* aren't available through Coolify's API, so the workbench logs in to the team's server over SSH **with the key Coolify keeps for it**. The key is read through the team's token (which is why that needs read:sensitive) and never stored. These run in the background and the page follows their progress. Only apt-based servers (Ubuntu/Debian) can be updated. If Docker is updated, the team's containers restart briefly. **Servers are never rebooted automatically**; the panel shows when one needs a reboot.

### Proxy (Traefik)

**Proxy** on a server card shows the server's proxy (the Traefik container Coolify runs in front of every app on it): whether it's running, the Traefik version in its configuration, the newest Traefik release, and the configuration itself. Superusers can edit it: **Use Traefik v3.x** switches the image to the newest version in one click, **Save** stores it (it takes effect on the next restart), **Save and restart** applies it, and **Restart proxy** restarts it as is. Every save keeps the configuration it replaced, so **Undo last change** puts it back and restarts (for example if a new Traefik version doesn't start). The dialog follows the restart until the proxy reports running again. A restart makes all of the team's apps on that server unreachable for a few seconds.

**Check sites** (also run automatically after a restart) lists the containers the proxy routes to, read over SSH: whether Traefik serves each (it leaves out containers that aren't running, whose health check is failing, or that aren't on one of the proxy's Docker networks), what each site answers (asked from the server, as a visitor would), whether it gets Traefik's default certificate (meaning Traefik has no route for it and Coolify's catch-all answers 503), and, from the proxy's access log, the site's last few answers and its **last good answer**, so you can tell whether a site worked before a change. Only the time, status and route are read from the access log, never visitors' addresses. **Proxy logs** shows Traefik's own log, which says why it can't route a site (for example `port is missing`, when an app sets no port). This goes through Coolify's API (the team token needs read:sensitive to see the configuration, and write to change it).

## Students and the team page

Click a team's name (on its card) to open **its page**, `/teams/<id>`, with three tabs:

- **Overview:** its links, its status line, and its **students**.
- **Updates:** its recent GitHub and Linear work (see below).
- **Coolify:** its Coolify panel.

**Students** have a name (required), email, GitHub username, and an optional role (e.g. "PM"). Add them one at a time, or **Paste a list**: one student per line, in the order *name, email, GitHub username, role*, separated by commas or tabs, so columns copied from a spreadsheet paste straight in. Emails, `@usernames`, and github.com links are recognized wherever they are. The same email or GitHub username can't be on a team twice; skipped lines are listed with the reason. The **Add team** form takes the same list. Team cards show students' initials.

**Students fill in by themselves.** The dashboard's automatic check (when it opens, at most every ten minutes), and **Find students** on a team's Students section, add each team's students from what the services know: the members of its **Linear** team (names and emails; workspace admins are staff), its **Coolify** team, and the **contributors to its project repository** on GitHub (only the course organization's repositories, so a public example or template a team deploys doesn't count), matched to those people by their commit email or name (or a Northeastern-style `last.first` username, or a GitHub username that contains their name), which fills in GitHub usernames. GitHub alone never adds a student: someone has to be in the team's Linear or Coolify too. Staff (the workbench's users, Linear admins, and anyone on most teams) and bots or AI assistants (e.g. Claude, dependabot) are left out. It only adds students or fills in missing details: nobody is removed, and nothing typed by hand is changed.

A student's GitHub username ties their commits and pull requests to them: the Updates page's **By student** table shows each one's last commit, recent commits, and open pull requests, and names anyone committing who isn't on the list.

## Needs attention

The bottom of the dashboard, under Teams and Tools, lists what's broken or urgent across every connected team, most urgent first, each linking to the team's Coolify panel:

- **Urgent:** a production app that's stopped; an app Coolify marks *Update now* or that has a **known-exploited** vulnerability (CISA KEV); a server that isn't reachable.
- **Check:** other stopped or unhealthy apps; a server with security updates waiting (from its last update check) or needing a reboot.
- **Setup:** a team that isn't connected to Coolify, or whose Coolify can't be read.
- From the last [weekly upkeep](#weekly-upkeep): databases without recent working backups, and people with access who aren't on the roster.

Each line opens the team's page at the right place. Each team card also shows a status line: how many of its apps are running and the worst security verdict.

These come from one read of every team's Coolify (`GET /api/tools/coolify/summary`), done in parallel and kept for a minute so the dashboard stays fast.

## Updates and Team activity

To check on teams' work without leaving the dashboard:

- **A team's Updates page** (*⋯ → Updates* on its card, `/teams/<id>/updates`): for each of its GitHub repositories, the latest commits, open and recently merged pull requests, and open issues; and its Linear team's most recently updated issues with progress (done this week, in progress, to do). The repositories are the one linked on the card **plus every repository its Coolify apps deploy from**, so the team's real project shows up even if the card links a different repo.
- **Team activity** (sidebar, `/activity`): every team in one table, with last commit, open and merged-this-week pull requests, and Linear progress. Teams that haven't committed in a week are marked, and *Can't see* lists what your keys can't read.

Both only read, and use your own keys:

- **GitHub:** private repositories need a token that can read them. Create a fine-grained token with the course organization as **resource owner** and **Contents, Pull requests, Issues: read** (the organization may need to approve it). A token without access gets "doesn't exist" from GitHub for private repos.
- **Linear:** an API key belongs to **one workspace**. Create it while in the workspace the course uses, and make sure you can see the teams (private teams are only visible to their members and admins).

Change either key on the tool's page (**Tools → GitHub / Linear → API keys → Replace**).

## The Security page

**Tools → Coolify** shows every connected team at once: all deployed apps, most urgent first, with their security verdict and what to do (with **Redeploy** for *Update now* / *Update available*), and every team server with its system-update status (with **Check** and **Install security updates**, and **Check all servers for updates** to look on every server at once; checking never installs anything). Teams without a Coolify token are listed with a link to connect them.

### Weekly upkeep

The Security page's **Weekly upkeep** card (superusers change it) runs, on the day and hour you pick (Eastern time), or now with **Run now**, for every team:

- **Servers:** an update check (counts of updates and security updates, and whether a reboot is needed). It only installs security updates if *Install security updates* is on (off by default; never reboots), and runs Coolify's Docker cleanup if that's on.
- **Backups:** every database should have a scheduled backup whose last run worked and is less than eight days old.
- **Access:** people in the team's Coolify team, Linear team, or (as outside collaborators) its GitHub project repository who aren't on its roster and aren't staff.

Results show under *Recent runs* (click one), on the dashboard's Needs attention, and in the report. It runs in the API process (`UPKEEP_SCHEDULER`, on by default), with the keys of the superuser who last saved its settings; a database claim makes sure only one API process runs each week's checks.

## DNS

The course domain's DNS (`cs4535.cloud`) is hosted at **DreamHost**. **Tools → DNS** lists its records, and superusers can add (name, type, value) and remove them; DreamHost can't edit a record, so change one by removing it and adding the new one. New apps' domains and new team servers get an A record automatically, but only for names that have no record yet: the workbench never changes or removes a record by itself. It needs the *DreamHost API key* (panel.dreamhost.com → Advanced → API, with `dns-list_records`, `dns-add_record`, and `dns-remove_record`) and the *Course domain*, both in System settings.

## Report

**Report** (sidebar) has **Run tool checks**, a live, read-only test of each integration with your keys (a team that simply isn't connected to Coolify yet is mentioned, not counted as a problem) (GitHub, including whether it can read private repos; Linear; Coolify's API and its **MCP** endpoint; DigitalOcean; RepoPulse; DNS), and **Write report**, a Markdown write-up of the whole course for professors: the tool checks, the last weekly upkeep, and for every team its students, links, apps and servers, GitHub activity, Linear progress, and upkeep findings. **Copy** or **Download .md** to share it.

## How names are matched

Case, spaces, and punctuation never matter, so *Before Dawn*, `before-dawn`, and `BeforeDawn` are the same name. For each service, the workbench picks, in order:

1. Something named exactly after the team.
2. Otherwise, the **only** thing whose name starts with the team's name: `BeforeDawnArchitecturePatterns` for *Before Dawn*.
3. Otherwise, the **only** thing whose name contains it: `cs4535-before-dawn`.

If two things are equally good, say `BeforeDawnFrontend` and `BeforeDawnBackend`, it picks **neither**, so the wrong thing is never linked; paste the right link instead. Names shorter than 4 letters are only matched exactly. For servers, a droplet's tags count as names too.

Each button also looks before creating, so clicking it after setting things up by hand links what's there rather than making a duplicate. Clicking a button twice, or two people clicking at once, never creates two.

## Adding more services

There are two ways:

1. **From the dashboard, for one team:** use *⋯ → Add link* with any name and address. These links don't create anything; they're shortcuts.
2. **In code, for every team:** any tool module can declare a `team_service`, with a `find` function (optionally `find_for_team`), a `create` function, or both. Its button then appears on every team card, it's searched when adding a team, and it joins *Find links*. See [Adding a tool module → A button on every team card](adding-a-tool-module.md#step-5-optional-a-button-on-every-team-card).

## How it works

| Piece | Where |
| ----- | ----- |
| Tables `teams` and `team_links` | [`api/app/teams/models.py`](../api/app/teams/models.py) |
| Endpoints under `/api/teams` | [`api/app/teams/router.py`](../api/app/teams/router.py) |
| Logic: lookup, *Find links*, creating things | [`api/app/teams/service.py`](../api/app/teams/service.py) |
| Name matching | [`api/app/core/naming.py`](../api/app/core/naming.py) |
| The `TeamService` contract a module implements | [`api/app/modules/base.py`](../api/app/modules/base.py) |
| GitHub / Linear / DigitalOcean / RepoPulse API calls | `api/app/modules/github/client.py`, `linear/client.py`, `digitalocean/client.py`, `repopulse/client.py` |
| Dashboard section, card, and dialogs | [`web/src/components/teams/`](../web/src/components/teams/) |

- A link with a `service_id` (`"github"`, ...) belongs to a built-in service; a team can have at most one per service. Its `label` says what it points to. A link with no `service_id` is a custom link; a team can have any number.
- `external_id` stores the thing's id in the outside service (repo id, Linear team id, droplet id) when the workbench found or created it. That's how it notices one repo being linked to two teams.
- Team names are unique, ignoring case.

### Endpoints

| Method & path | What |
| ------------- | ---- |
| `GET /api/teams` | All teams, with their links |
| `GET /api/teams/lookup?name=Team%20Alpha` | What each service already has for that name, and whether the name is taken. Creates nothing. |
| `POST /api/teams` | Create one, optionally with its links: `{"name": "Team Alpha", "links": [{"service_id": "github", "url": "...", "external_id": "...", "label": "org/repo"}, {"label": "Figma", "url": "..."}]}`. All or nothing. |
| `PATCH /api/teams/{id}` | Rename: `{"name": "..."}` |
| `DELETE /api/teams/{id}` | Delete it and its links |
| `POST /api/teams/{id}/links` | Add a custom link `{"label", "url"}`, or link an existing repo/... `{"service_id": "github", "url"}` |
| `PATCH /api/teams/{id}/links/{link_id}` | Change a link's `label` or `url` |
| `DELETE /api/teams/{id}/links/{link_id}` | Remove a link |
| `GET /api/teams/services` | The services that put a button on team cards, whether each can create things, and whether you have the keys for each |
| `POST /api/teams/{id}/connect` | *Find links*: link whatever already exists in each service. Creates nothing. |
| `POST /api/teams/{id}/members/find` | Fill in the team's students from its Linear, Coolify, and GitHub. Only adds or fills in. |
| `POST /api/tools/coolify/teams/{id}/apps` | New app (one team; the dashboard calls it once per team for a class activity) |
| `GET /api/tools/coolify/server-options` | Regions and sizes (with prices) for a new team server (superusers) |
| `POST /api/tools/coolify/teams/{id}/setup-server` | Set up the team's server (background job; superusers) |
| `POST /api/tools/coolify/teams/{id}/servers/{uuid}/jobs` `{"kind": "leftovers_scan"}` | Find leftovers (background job) |
| `POST /api/tools/coolify/teams/{id}/servers/{uuid}/leftovers/remove` | Remove picked leftovers (superusers) |
| `GET/PUT /api/tools/coolify/teams/{id}/servers/{uuid}/proxy`, `POST .../proxy/restart`, `POST .../proxy/undo` | The server's proxy (Traefik): view; save (optionally restarting), restart, undo the last change (changes: superusers) |
| `GET .../proxy/sites`, `GET .../proxy/logs` | What the proxy routes and whether each site answers (with access-log history); the proxy's own log (read over SSH) |
| `GET/POST /api/tools/dns/records`, `POST /api/tools/dns/records/remove` | DNS records (changes: superusers) |
| `GET/PUT /api/upkeep`, `POST /api/upkeep/run`, `GET /api/upkeep/runs/{id}`, `GET /api/upkeep/latest` | Weekly upkeep (changes: superusers) |
| `GET /api/reports/checks`, `GET /api/reports/course` | Tool checks and the course report |
| `POST /api/teams/sync` | *Find links* for every team, and each service's follow-up for existing links (joining private Linear teams). The dashboard calls it when it opens; it runs at most every ten minutes per user. Creates nothing. |
| `POST /api/teams/{id}/services/{service_id}` | The dashed button: create (or find) the team's repo/team/server and link it |
