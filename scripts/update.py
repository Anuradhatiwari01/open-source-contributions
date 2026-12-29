"""Rebuild CONTRIBUTIONS.md and the README statistics from GitHub. Needs the `gh` CLI with GH_TOKEN or a login."""
import collections
import datetime
import json
import pathlib
import re
import subprocess
import sys

USER = "Anuradhatiwari01"
AUTHOR = "Anuradha Tiwari"
ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = ROOT / "CONTRIBUTIONS.md"
README = ROOT / "README.md"
DATE_LINE = r"Star counts and statuses as of (\d+ \w+ \d{4})\."
KINDS = {"fix": "Bug fix", "feat": "Feature", "docs": "Docs", "test": "Tests",
         "refactor": "Refactor", "ci": "CI / Tests", "chore": "Chore"}
RANK = {"Merged": 0, "Open": 1, "Closed, not merged": 2}

QUERY = """query($q:String!,$after:String){search(query:$q,type:ISSUE,first:50,after:$after){
 issueCount pageInfo{hasNextPage endCursor}
 nodes{... on PullRequest{number title state
  repository{nameWithOwner stargazerCount isPrivate}
  closingIssuesReferences(first:10){nodes{number url repository{isPrivate}}}}}}}"""


def gh(*args):
    out = subprocess.run(["gh", "api", *args], capture_output=True, text=True, encoding="utf-8")
    if out.returncode:
        sys.exit(f"GitHub request failed: {out.stderr.strip()}")
    return json.loads(out.stdout)


def fetch_pulls():
    pulls, after = [], None
    while True:
        args = ["graphql", "-f", f"query={QUERY}", "-f", f"q=author:{USER} is:pr is:public"]
        if after:
            args += ["-f", f"after={after}"]
        data = gh(*args)["data"]["search"]
        pulls += data["nodes"]
        if not data["pageInfo"]["hasNextPage"]:
            break
        after = data["pageInfo"]["endCursor"]
    if len(pulls) != data["issueCount"]:
        sys.exit(f"Got {len(pulls)} of {data['issueCount']} pull requests; not updating.")
    return [p for p in pulls if not p["repository"]["isPrivate"]]


def status(pull):
    return {"MERGED": "Merged", "OPEN": "Open", "CLOSED": "Closed, not merged"}[pull["state"]]


def cell(text):
    return text.replace("|", "\\|").replace("<", "&lt;")


def describe(title):
    """Type and description for a pull request that has no hand-written note."""
    title = re.sub(r"^(\s*\[[^\]]*\])+\s*", "", title)
    match = re.match(r"(\w+)(?:\([^)]*\))?!?:\s*(.+)", title)
    kind, text = "Other", title
    if match and match[1].lower() in KINDS:
        kind, text = KINDS[match[1].lower()], match[2]
    text = text[:1].upper() + text[1:]
    return kind, cell(text if text.endswith((".", "?", "!")) else text + ".")


def number_link(repo, kind, number):
    return f"[#{number}](https://github.com/{repo}/{kind}/{number})"


def issue_links(repo, pull, notes):
    extra = notes["extra_issue_links"].get(repo, {}).get(str(pull["number"]))
    if extra:
        return ", ".join(number_link(repo, "issues", n) for n in extra)
    refs = pull["closingIssuesReferences"]["nodes"]
    return ", ".join(f"[#{r['number']}]({r['url']})" for r in refs
                     if not r["repository"]["isPrivate"]) or "—"


def pull_table(repo, pulls, notes):
    rows = ["| PR | Issue | Status | Type | Change |", "|---|---|---|---|---|"]
    for p in sorted(pulls, key=lambda p: (RANK[status(p)], p["number"])):
        kind, text = notes["pulls"].get(repo, {}).get(str(p["number"])) or describe(p["title"])
        rows.append(f"| {number_link(repo, 'pull', p['number'])} | {issue_links(repo, p, notes)} "
                    f"| {status(p)} | {kind} | {text} |")
    return rows


def commit_table(repo, commits):
    rows = ["Direct commits (no pull request or issue):", "",
            "| Commit | Type | Change |", "|---|---|---|"]
    rows += [f"| [`{sha}`](https://github.com/{repo}/commit/{sha}) | {kind} | {text} |"
             for sha, kind, text in commits]
    return rows


def issue_table(repo, pulls, reported):
    """Reported issues that no pull request of mine closes yet."""
    fixed = {r["url"] for p in pulls for r in p["closingIssuesReferences"]["nodes"]}
    rows = []
    for number, text in reported.items():
        url = f"https://github.com/{repo}/issues/{number}"
        if url not in fixed:
            state = gh(f"repos/{repo}/issues/{number}")["state"].capitalize()
            rows.append(f"| [#{number}]({url}) | {state} | {text} |")
    if not rows:
        return []
    return ["Issues reported, no pull request yet:", "",
            "| Issue | Status | Report |", "|---|---|---|", *rows]


def anchor(index, repo):
    return f"{index}-" + "".join(c for c in repo.lower() if c.isalnum() or c in "-_")


def plural(count, word):
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def stats_table(external, today):
    """The "At a glance" table in the README."""
    total = collections.Counter(status(p) for v in external.values() for p in v)
    merged_in = sum(any(status(p) == "Merged" for p in v) for v in external.values())
    return ("| PRs | Merged | Open | Repos |\n"
            "|:-:|:-:|:-:|:-:|\n"
            f"| **{sum(total.values())}** | **{total['Merged']}** | **{total['Open']}** | **{merged_in}** |\n\n"
            f"Public repositories owned by others; Repos counts those with merged work. As of {today.day} {today:%B %Y}.\n")


def render(notes, today):
    by_repo = collections.defaultdict(list)
    for p in fetch_pulls():
        by_repo[p["repository"]["nameWithOwner"]].append(p)
    external = {r: v for r, v in by_repo.items() if not r.startswith(f"{USER}/")}

    stars = {r: v[0]["repository"]["stargazerCount"] for r, v in external.items()}
    for repo in [*notes["commits"], *notes["reported_issues"]]:
        if repo not in stars:
            stars[repo] = gh(f"repos/{repo}")["stargazers_count"]
    order = sorted(stars, key=lambda r: (-stars[r], r.lower()))

    pulls = [p for v in external.values() for p in v]
    total = collections.Counter(status(p) for p in pulls)
    others = len(order) - len(external)
    summary = (f"**{plural(len(pulls), 'pull request')}** to {len(external)} public repositories "
               f"owned by others: **{total['Merged']} merged**, {total['Open']} open and "
               f"{total['Closed, not merged']} closed.")
    if others:
        noun = "repository" if others == 1 else "repositories"
        summary += f" Direct commits or bug reports cover {others} more {noun}."

    out = ["# Open Source Contributions", "",
           f"**{AUTHOR}** · [@{USER}](https://github.com/{USER})", "",
           summary, "",
           f"Star counts and statuses as of {today.day} {today:%B %Y}.", "",
           "## Contents", "",
           "| # | Repository | Stars | Merged | Open |", "|--:|---|--:|--:|--:|"]
    for i, repo in enumerate(order, 1):
        count = collections.Counter(status(p) for p in external.get(repo, []))
        out.append(f"| {i} | [{repo}](#{anchor(i, repo)}) | {stars[repo]:,} "
                   f"| {count['Merged']} | {count['Open']} |")

    for i, repo in enumerate(order, 1):
        out += ["", f"## {i}. {repo}", "",
                f"**Repository:** https://github.com/{repo} · **Stars:** {stars[repo]:,}"]
        mine = external.get(repo, [])
        blocks = [
            pull_table(repo, mine, notes) if mine else [],
            commit_table(repo, notes["commits"][repo]) if repo in notes["commits"] else [],
            issue_table(repo, mine, notes["reported_issues"].get(repo, {})),
        ]
        for block in filter(None, blocks):
            out += ["", *block]

    out += ["", "## My own projects", "", "Not counted in the totals above."]
    for name, texts in notes["own_projects"].items():
        repo = f"{USER}/{name}"
        listed = [p for p in by_repo.get(repo, []) if str(p["number"]) in texts]
        if not listed:
            continue
        out += ["", f"### {name}", "",
                f"**Repository:** https://github.com/{repo} · "
                f"**Stars:** {listed[0]['repository']['stargazerCount']:,}", "",
                "| PR | Issue | Status | Change |", "|---|---|---|---|"]
        for p in sorted(listed, key=lambda p: p["number"]):
            out.append(f"| {number_link(repo, 'pull', p['number'])} | {issue_links(repo, p, notes)} "
                       f"| {status(p)} | {texts[str(p['number'])]} |")
    return "\n".join(out) + "\n", stats_table(external, today)


def without_stars(text):
    text = re.sub(DATE_LINE, "", text)
    text = re.sub(r"\*\*Stars:\*\* [\d,]+", "", text)
    return re.sub(r"(?m)^(\| \d+ \| \[[^\]]+\]\(#[^)]*\) \| )[\d,]+", r"\1", text)


def should_write(old, new, today):
    """Real changes are written at once; star-only changes at most weekly."""
    if re.sub(DATE_LINE, "", old) == re.sub(DATE_LINE, "", new):
        return False
    if without_stars(old) != without_stars(new):
        return True
    last = re.search(DATE_LINE, old)
    return not last or (today - datetime.datetime.strptime(last[1], "%d %B %Y").date()).days >= 7


def pull_links(text):
    return set(re.findall(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+", text))


def main():
    notes = json.loads((ROOT / "data" / "notes.json").read_text(encoding="utf-8"))
    today = datetime.datetime.now(datetime.timezone.utc).date()
    old = DOC.read_text(encoding="utf-8") if DOC.exists() else ""
    new, stats = render(notes, today)
    # A large drop means GitHub returned partial data; never wipe the record with it.
    if len(pull_links(new)) < 0.9 * len(pull_links(old)):
        sys.exit(f"Only {len(pull_links(new))} of {len(pull_links(old))} pull requests found; not updating.")
    if should_write(old, new, today):
        DOC.write_text(new, encoding="utf-8", newline="\n")
        readme = re.sub(r"(?s)(<!-- stats:start -->\n).*?(<!-- stats:end -->)",
                        lambda m: m[1] + stats + m[2], README.read_text(encoding="utf-8"))
        README.write_text(readme, encoding="utf-8", newline="\n")
        print("Record and statistics updated")
    else:
        print("No changes")


if __name__ == "__main__":
    main()
