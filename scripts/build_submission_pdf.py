"""Build docs/SetuHaul-Submission.pdf - the single file handed to the reviewer.

The PDF was being produced by a script that lived only in a scratchpad, so the one
deliverable a grader opens first could not be rebuilt from the repository. It is here now.

It needs `markdown` and `weasyprint`, neither of which the service needs, so they are not in
requirements.txt:

    pip install markdown weasyprint && python scripts/build_submission_pdf.py

The demo passwords are read at build time from credentials.local.md, which is gitignored and
stays that way. This script contains no secret; running it without that file fails loudly
rather than writing a PDF with the login page missing.
"""
import markdown, pathlib, html, re
from weasyprint import HTML

ROOT = pathlib.Path("/Users/code_rambo/Documents/FDE/Mini Project 2/setuhaul-dock-agent")
OUT  = ROOT / "docs" / "SetuHaul-Submission.pdf"

REPO = "https://github.com/shivam-25/setuhaul-dock-agent"
APP  = "https://setuhaul-dock-desk.vercel.app"
VID  = "https://youtu.be/-l4loTwABTo"
BLOB = REPO + "/blob/master/"

def L(path, label=None):
    return f'<a href="{BLOB}{path}">{BLOB}{path}</a>'

# (file, section title, the deliverable it serves)
DOCS = [
 ("README.md",                     "The repository README",          "Deliverable 3 - prototype, how to run it, library versions"),
 ("docs/00-PROBLEM-DEFINITION.md", "Problem Definition Sheet",        "Deliverable 1a"),
 ("docs/AUDIT.md",                 "Data audit",                      "Deliverable 1b - 17 findings, 57 evidence rows, each proven by a query"),
 ("docs/02-DECISIONS-AND-EDGE-CASES.md", "Decision register",         "Deliverable 2 - the brief's 13 decisions, with reason and evidence"),
 ("docs/01-SUCCESS-METRICS.md",    "Success metrics",                 None),
 ("docs/04-ARCHITECTURE.md",       "Architecture",                    None),
 ("docs/05-WORKFLOWS.md",          "Workflows",                       None),
 ("docs/03-PERFORMANCE-AND-SCALE.md", "Performance and scale",        None),
 ("docs/TRANSCRIPTS.md",           "Scenario run",                    "Deliverable 4 - the ladder, ending in one escalation"),
 ("docs/07-EVALUATION.md",         "Evaluation",                      None),
 ("docs/08-TESTING-STEPS.md",      "Testing steps",                   None),
 ("docs/06-AWS-RUNBOOK.md",        "AWS runbook",                     None),
 ("docs/CLIENT_READOUT.md",        "Client readout",                  "Deliverable 6 - policy, limits and risks"),
]

CSS = """
@page { size: A4; margin: 18mm 16mm 20mm 16mm;
  @bottom-center { content: counter(page); font: 9pt "Helvetica Neue", sans-serif; color: #8a8a8a } }
@page :first { @bottom-center { content: "" } }
body { font: 10pt/1.55 "Helvetica Neue", Helvetica, Arial, sans-serif; color: #1b1b1b }
h1 { font-size: 20pt; margin: 0 0 4pt; color: #11304a; break-after: avoid }
h2 { font-size: 14pt; margin: 18pt 0 5pt; color: #11304a; border-bottom: .6pt solid #c9d4de;
     padding-bottom: 3pt; break-after: avoid }
h3 { font-size: 11.5pt; margin: 13pt 0 3pt; color: #1d4a6e; break-after: avoid }
h4 { font-size: 10pt; margin: 10pt 0 2pt; break-after: avoid }
p, li { orphans: 2; widows: 2 }
code { font: 8.6pt "SF Mono", Menlo, monospace; background: #f1f3f5; padding: .5pt 2pt; border-radius: 2pt }
pre { background: #f6f8fa; border: .5pt solid #dfe3e8; border-left: 2.5pt solid #11304a;
      padding: 7pt 9pt; font: 8pt/1.4 "SF Mono", Menlo, monospace; white-space: pre-wrap;
      word-wrap: break-word; border-radius: 3pt }
pre code { background: none; padding: 0; font-size: 8pt }
table { border-collapse: collapse; width: 100%; margin: 8pt 0; font-size: 8.6pt }
th { background: #eef2f6; text-align: left; font-weight: 600; color: #11304a }
th, td { border: .5pt solid #ccd5dd; padding: 3.5pt 5pt; vertical-align: top }
blockquote { margin: 8pt 0; padding: 4pt 0 4pt 10pt; border-left: 2.5pt solid #9fb3c4; color: #3f4a54 }
a { color: #10527d; text-decoration: none; word-break: break-all }
hr { border: 0; border-top: .5pt solid #d5dde4; margin: 14pt 0 }
.cover { padding-top: 14mm }
.cover h1 { font-size: 27pt; letter-spacing: -.4pt; margin-bottom: 2pt }
.sub { font-size: 12pt; color: #4d5c69; margin: 0 0 16pt }
.meta { font-size: 10pt; margin: 0 0 16pt }
.meta b { display: inline-block; width: 34mm; color: #11304a }
.deliv { background: #f4f7fa; border: .5pt solid #d2dce5; border-radius: 4pt; padding: 9pt 12pt; margin: 10pt 0 }
.deliv h3 { margin-top: 9pt }
.deliv h3:first-child { margin-top: 0 }
.tag { display: inline-block; font-size: 7.6pt; letter-spacing: .4pt; text-transform: uppercase;
       background: #11304a; color: #fff; padding: 1.6pt 6pt; border-radius: 2.5pt; margin-bottom: 6pt }
.sec { break-before: page }
.lk { font-size: 8.4pt; font-family: "SF Mono", Menlo, monospace;
      margin: 0 0 5pt; line-height: 1.45 }
.secnote { font-size: 8.8pt; color: #5d6b78; font-style: italic; margin: 0 0 10pt }
"""

def md(text):
    return markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists", "toc"])

cover = f"""
<div class="cover">
<h1>SetuHaul Logistics</h1>
<p class="sub">A dock exception service for drivers who run late &mdash; FDE Academy challenge submission</p>
<p class="meta">
<b>Name</b> Shivam Dixit<br>
<b>Repo link</b> <a href="{REPO}">{REPO}</a><br>
<b>Live demo link</b> <a href="{APP}">{APP}</a><br>
<b>Stack used</b> Next.js on Vercel &middot; AWS Lambda (ap-southeast-2) &middot; Amazon Bedrock
Nova Micro / Nova Pro &middot; Postgres &middot; SQLite snapshot for the offline audit &middot; Python 3.14
</p>

<p><b>The one rule the design turns on:</b> a language model reads text and writes text. It never
decides feasibility, never ranks two drivers against each other, and never commits a booking.</p>

<div class="deliv">
<span class="tag">Submission summary</span>

<h3>1. Problem Definition Sheet and data audit</h3>
<p class="lk">{L("docs/00-PROBLEM-DEFINITION.md")}<br>{L("docs/AUDIT.md")}</p>
<p>17 findings, 57 evidence rows, every one reproducible with <code>python3 scripts/audit.py</code>.</p>
<p><b>Top data issue you found:</b> D02 &mdash; the system of record holds commitments its own rules
forbid. The database enforces one active appointment per slot, yet rows exist that violate the business
rules the schedule is meant to express. Treating the snapshot as truth would have propagated a promise
that was already broken.</p>

<h3>2. Decision register</h3>
<p class="lk">{L("docs/02-DECISIONS-AND-EDGE-CASES.md")}</p>
<p>All 13 decisions, each with a reason and evidence.</p>
<p><b>How you order competing requests:</b> I don't sort a batch. Requests arrive one at a time, seconds
apart, so a ranking function is the wrong shape for an online service &mdash; I wrote one, found it was
never called once, and deleted it rather than leave it contradicting this document. The real question is
narrower: may <i>this</i> driver take <i>this</i> slot, given who else is waiting? The policy: a
lower-priority truck may not take the <b>last</b> slot a higher-priority truck could use,
<b>while the lower-priority truck still has an alternative of its own.</b> Both halves carry weight.
It runs in <code>priority_gate()</code>, which filters the feasible set <i>before anything is shown</i>
&mdash; the only moment priority can be honoured without taking a booking back. Every withheld slot is
written to <code>decision_audit</code> with both priorities, so &ldquo;why did driver B not get
18:00?&rdquo; is answerable weeks later.</p>

<h3>3. Prototype: how to run it (one command)</h3>
<p class="lk">{REPO}</p>
<p><code>python3 scripts/audit.py</code></p>
<p>The audit, the working database and the integrity proof all run offline with no AWS. That is
deliberate: the part that must be correct does not depend on a model being up.</p>

<h3>4. Scenario run video</h3>
<p class="lk"><a href="{VID}">{VID}</a><br>{L("docs/TRANSCRIPTS.md")}</p>
<p><b>Which case escalates and why:</b> the reefer load at 16:30. The only refrigerated dock is under
maintenance and no legal slot remains, so there is no honest answer to give and it routes to a human. The
hand-off record carries its own blocker: the previous escalation for that shipment went to an address
matching no contact on file (audit D10), so it must be routed to a named person.</p>

<h3>5. Integrity test</h3>
<p class="lk">{L("scripts/race_test.py")}<br>{L("docs/INTEGRITY_PROOF.json")}</p>
<p><b>Result:</b> 200 requests sent (20 concurrent claims on one slot, repeated 10 times). Per run:
<b>1 booking made</b>, 19 lost cleanly, 0 errors. <b>0 double bookings. PASS.</b></p>

<h3>6. Client readout</h3>
<p class="lk">{L("docs/CLIENT_READOUT.md")}</p>
<p><b>Optional scheduling tool:</b> attempted &mdash; {L("docs/SCHEDULING_TOOL.json")}</p>
<p><b>What does not work yet:</b> extraction accuracy and cost per conversation are not yet measured as
numbers; both are stated as open rather than estimated. And the real limit is not software &mdash; Jaipur
has one refrigerated dock and one heavy dock. Lose either and that category has no capacity at all. The
service says so clearly and early, which is the most honest thing it can do.</p>
</div>
</div>
"""


# --- demo logins, read from the gitignored notes file and the live must_change_pw flags ---
import re as _re
MUSTCHANGE = {"drv006":0,"drv012":0,"ops":0,"wh-jai":0}   # every other account: 1
_rows = []
for _line in (ROOT / "credentials.local.md").read_text().splitlines():
    _m = _re.match(r"\|\s*`([^`]+)`\s*\|\s*(\w+)\s*\|\s*([^|]+?)\s*\|\s*`([^`]+)`", _line)
    if _m:
        _u, _role, _who, _pw = _m.groups()
        _flag = "change on first sign-in" if MUSTCHANGE.get(_u, 1) else "ready to use"
        _rows.append(f"<tr><td><code>{_u}</code></td><td>{_role}</td><td>{_who}</td>"
                     f"<td><code>{_pw}</code></td><td>{_flag}</td></tr>")
CREDS = f"""
<div class="sec"><h1>Demo logins</h1>
<p class="secnote">For the reviewer, so the live app can be driven rather than only watched.
Not committed to the public repository - this page exists only in the submitted PDF.</p>
<p>Sign in at <a href="{APP}">{APP}</a>. Every account is a seeded test identity against the
4 August 2026 snapshot; none is a real person and none holds real data.</p>
<p><b>Suggested path:</b> sign in as <code>drv006</code> (Manoj Sharma, DRV006) to report a delay and
take a slot, then as <code>wh-jai</code> to accept it at the Jaipur dock, then as <code>ops</code> to
see the whole facility at once. Those three, plus <code>drv012</code>, sign straight in. The remaining
accounts have never been used, so the app will ask them to set a new password on first sign-in -
expected behaviour, not a fault.</p>
<table><thead><tr><th>Username</th><th>Role</th><th>Who</th><th>Password</th><th>First sign-in</th></tr></thead>
<tbody>{''.join(_rows)}</tbody></table>
<p class="secnote">These passwords are rotated after grading.</p>
</div>
"""

parts = [cover, CREDS]
for rel, title, note in DOCS:
    p = ROOT / rel
    if not p.exists():
        raise SystemExit(f"missing: {rel}")
    body = p.read_text()
    # drop a leading H1 so the section heading we add is the only title
    body = re.sub(r"\A#\s+.*\n", "", body)
    n = f'<p class="secnote">{html.escape(note)}</p>' if note else ""
    parts.append(f'<div class="sec"><h1>{html.escape(title)}</h1>{n}{md(body)}</div>')

# the integrity proof, verbatim
proof = (ROOT / "docs" / "INTEGRITY_PROOF.json").read_text()
parts.append('<div class="sec"><h1>Integrity proof</h1>'
             '<p class="secnote">Deliverable 5 - raw output of scripts/race_test.py</p>'
             f'<pre><code>{html.escape(proof)}</code></pre></div>')

doc = f"<html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{''.join(parts)}</body></html>"
HTML(string=doc, base_url=str(ROOT)).write_pdf(OUT)
print("wrote", OUT, OUT.stat().st_size, "bytes")
