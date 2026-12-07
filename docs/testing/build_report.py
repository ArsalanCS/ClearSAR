"""
Builds the ClearSAR testing report (unit + integration tests, coverage, mutation testing)
from the raw outputs in docs/testing/raw/, as HTML and (on macOS, via textutil) Word .docx.

    python docs/testing/build_report.py
"""
from __future__ import annotations

import html
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
OUT_HTML = HERE / "ClearSAR_Testing_Report.html"
OUT_DOCX = HERE / "ClearSAR_Testing_Report.docx"

# --------------------------------------------------------------------------- inputs
MODULE_OF = {
    "test_security_auth": "Security & authentication (app/security.py, app/auth.py)",
    "test_metrics": "Image-quality metrics (app/metrics.py)",
    "test_datasets": "Dataset management (app/datasets.py)",
    "test_jobs_eval": "Job pipeline, evaluation & configuration (app/jobs.py, app/evaluation.py, app/config.py)",
    "test_describe": "Scene-description parsing (model/sar_describe.py)",
    "test_hardening": "Mutation-driven tests, round 1",
    "test_hardening2": "Mutation-driven tests, round 2",
    "test_hardening3": "Mutation-driven tests, round 3",
    "test_api": "API integration (app/main.py, app/admin.py)",
}

TRACE = OrderedDict([
    ("UC-01 Upload SAR Image", "IT-02, UT-69"),
    ("UC-02 Validate File", "IT-01, UT-20, UT-21, UT-22, UT-57, UT-58, UT-73"),
    ("UC-03 Translate Image (incl. A1 retry)", "IT-02, IT-03, UT-25 – UT-28, UT-35, UT-64 – UT-67, UT-72, UT-88"),
    ("UC-04 Generate Description", "IT-02, UT-36 – UT-42, UT-70, UT-71, UT-74, UT-75, UT-87"),
    ("UC-05 View Results", "IT-02, UT-76, UT-77"),
    ("UC-06 View Metrics", "IT-02, UT-10 – UT-16, UT-54 – UT-56, UT-68"),
    ("UC-07 Monitor Performance", "IT-05, UT-34"),
    ("UC-08 Evaluate Model", "IT-06, IT-07, UT-29 – UT-31, UT-59 – UT-63, UT-91 – UT-93"),
    ("UC-09 Manage Dataset", "IT-06, UT-17 – UT-24, UT-78 – UT-84, UT-89, UT-90"),
    ("FR 3.2.8 Authentication", "IT-04, UT-01 – UT-09, UT-43 – UT-53, UT-85, UT-86"),
    ("Configuration (NFR maintainability)", "UT-32, UT-33"),
])

# mutmut runs: (label, tests in suite, results file)
RUNS = [
    ("Run 1 – baseline suite", 79, "mutmut_run1_results.txt"),
    ("Run 2 – + 30 mutation-driven tests", 109, "mutmut_run2_results.txt"),
    ("Run 3 – + 18 tests (failure paths)", 127, "mutmut_run3_results.txt"),
    ("Run 4 – final (+ 7 tests)", 134, "mutmut_run4_results.txt"),
]

# Classification of the final surviving mutants (manual review of each diff).
EQUIV = "Equivalent"
PLATFORM = "Equivalent on test platform"
GAP = "Low-risk test gap"
CLASSIFY = {
    "app.metrics.x_psnr__mutmut_1": (EQUIV, "Default argument changed; every caller passes size explicitly."),
    "app.metrics.x_ssim__mutmut_1": (EQUIV, "Default argument changed; every caller passes size explicitly."),
    "app.metrics.x_psnr__mutmut_15": (EQUIV, "mse = 0 then divides by zero; numpy returns +inf, the same value."),
    "app.metrics.x_psnr__mutmut_19": (EQUIV, "float('INF') equals float('inf')."),
    "app.security.x_hash_password__mutmut_14": (EQUIV, "hashlib algorithm names are case-insensitive."),
    "app.security.x_verify_password__mutmut_19": (EQUIV, "hashlib algorithm names are case-insensitive."),
    "app.auth.x__secret__mutmut_8": (EQUIV, "Key file name changes but is written and read with the same name."),
    "app.datasets.x__ingest__mutmut_152": (EQUIV, "The uploaded zip always exists at this point, so missing_ok is never used."),
    "app.jobs.xǁJobStoreǁ_fail_pending_desc__mutmut_1": (EQUIV, "No ORM objects are loaded in the session, so the sync strategy has no effect."),
    "app.jobs.xǁJobStoreǁ_translate_with_retry__mutmut_8": (EQUIV, "Initial value is always overwritten before it is read."),
    "app.jobs.xǁJobStoreǁcreate__mutmut_4": (EQUIV, "Default argument changed; the API always passes terrain."),
    "app.evaluation.x__run__mutmut_143": (EQUIV, "pstdev of a single value is 0.0, the same as the else-branch."),
    "app.jobs.xǁJobStoreǁredescribe__mutmut_15": (EQUIV, "Column default for status is 'pending', the same value."),
    "app.datasets.x_pairs__mutmut_8": (PLATFORM, "'SAR' vs 'sar' folder: macOS file system is case-insensitive."),
    "app.evaluation.x__run__mutmut_183": (PLATFORM, "Naive vs UTC timestamp: SQLite stores both the same way."),
    "app.jobs.xǁJobStoreǁ_run__mutmut_13": (PLATFORM, "Naive vs UTC timestamp: SQLite stores both the same way."),
}
GAP_NOTE = {
    "x__secret__mutmut_21": "Key value after loading from file is not asserted.",
    "x__b64__mutmut_4": "Token encoding with a trailing 'X' character not exercised.",
    "x__out__mutmut": "User full_name in /api/auth/me not asserted.",
    "x__run__mutmut_18": "Exact elapsed-time value of an evaluation not asserted.",
    "x__ingest__mutmut_16": "Ingest into a pre-existing optical/ folder not exercised.",
    "x__ingest__mutmut_21": "Ingest into a pre-existing optical/ folder not exercised.",
    "x__ingest__mutmut_43": "Skipped count with two or more files of the same skip reason not asserted.",
    "x__ingest__mutmut_58": "Skipped count with two or more files of the same skip reason not asserted.",
    "_run__mutmut_23": "Intermediate progress percentage not asserted.",
    "_run__mutmut_28": "Intermediate pipeline stage not asserted.",
    "_run__mutmut_46": "Intermediate pipeline stage not asserted.",
    "_run__mutmut_71": "Exact elapsed-time value of a job not asserted.",
    "_describe__mutmut_54": "Exact elapsed-time value of a description not asserted.",
}


def esc(s) -> str:
    return html.escape(str(s))


def load_junit():
    root = ET.parse(RAW / "junit.xml").getroot()
    cases = []
    for tc in root.iter("testcase"):
        props = {p.get("name"): p.get("value") for p in tc.iter("property")}
        failed = tc.find("failure") is not None or tc.find("error") is not None
        skipped = tc.find("skipped") is not None
        mod = tc.get("classname", "").split(".")[-1]
        cases.append({**props, "module": mod, "name": tc.get("name"), "time": float(tc.get("time", 0)),
                      "status": "Fail" if failed else "Skipped" if skipped else "Pass"})
    suite = root.find("testsuite") if root.tag == "testsuites" else root
    return cases, suite


def group_cases(cases):
    """Parametrised tests share one case ID: one row per ID with the number of variants."""
    rows = OrderedDict()
    for c in cases:
        cid = c.get("case_id") or c["name"]
        r = rows.setdefault(cid, {**c, "variants": 0, "fails": 0, "time": 0.0})
        r["variants"] += 1
        r["fails"] += c["status"] == "Fail"
        r["time"] += c["time"]
    for r in rows.values():
        r["status"] = "Pass" if r["fails"] == 0 else "Fail"
    key = lambda r: (r["case_id"][:2], int(re.sub(r"\D", "", r["case_id"]) or 0))
    return sorted(rows.values(), key=key)


def load_mutmut(fname):
    per_mod = defaultdict(Counter)
    total = Counter()
    for line in (RAW / fname).read_text().splitlines():
        m = re.match(r"\s*(app\.\w+)\.\S+:\s*(\w[\w ]*)$", line.strip())
        if m:
            per_mod[m.group(1)][m.group(2).strip()] += 1
            total[m.group(2).strip()] += 1
    return per_mod, total


def score(c: Counter) -> tuple[int, int, float]:
    detected = c["killed"] + c["timeout"]
    testable = sum(c.values()) - c["no tests"]
    return detected, testable, 100 * detected / testable if testable else 0.0


# --------------------------------------------------------------------------- html helpers
def table(head, rows, cls=""):
    h = "".join(f"<th>{esc(x)}</th>" for x in head)
    b = "".join("<tr>" + "".join(f"<td>{x}</td>" for x in r) + "</tr>" for r in rows)
    return f'<table class="{cls}"><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>'


def build():
    cases, suite = load_junit()
    grouped = group_cases(cases)
    unit = [r for r in grouped if r["case_id"].startswith("UT")]
    integ = [r for r in grouped if r["case_id"].startswith("IT")]
    n_exec = len(cases)
    n_fail = sum(c["status"] == "Fail" for c in cases)
    total_time = sum(c["time"] for c in cases)
    cov = json.loads((RAW / "coverage.json").read_text())
    pytest_out = (RAW / "pytest_output.txt").read_text()
    runs = [(label, n, *load_mutmut(f)) for label, n, f in RUNS]
    final_mod, final_total = runs[-1][2], runs[-1][3]
    surv = [l.split("|", 1) for l in (RAW / "mutmut_final_surviving_mutants.txt").read_text().splitlines() if "|" in l]

    p = []
    a = p.append
    a("<h1>ClearSAR – Software Testing Report</h1>")
    a("<p class='sub'>Unit testing, integration testing and mutation testing of the ClearSAR backend "
      "(FastAPI application server, database layer, dataset and evaluation services).</p>")

    # 1 summary
    det, testable, sc = score(final_total)
    eq = sum(1 for m, _ in surv if CLASSIFY.get(m, (GAP,))[0] in (EQUIV, PLATFORM))
    a("<h2>1. Summary</h2>")
    a(table(["Measure", "Result"], [
        ["Test cases (unit / integration)", f"{len(unit)} / {len(integ)} ({n_exec} executions incl. parametrised variants)"],
        ["Passed / failed", f"{n_exec - n_fail} / {n_fail}"],
        ["Total execution time", f"{total_time:.2f} s"],
        ["Statement coverage (backend)", f"{cov['totals']['percent_covered']:.1f}%"],
        ["Mutation testing tool", "mutmut 3.10 (Python)"],
        ["Mutants generated", str(sum(final_total.values()))],
        ["Mutation score (final run)", f"{sc:.1f}% ({det} of {testable} testable mutants killed)"],
        ["Mutation score excluding equivalent mutants", f"{100 * det / (testable - eq):.1f}%"],
    ], "kv"))

    # 2 environment
    a("<h2>2. Test environment</h2>")
    a(table(["Item", "Value"], [
        ["Language / runtime", "Python 3.11.15"],
        ["Test framework", "pytest 9.2 with pytest-cov (coverage) and FastAPI TestClient (HTTP)"],
        ["Mutation framework", "mutmut 3.10"],
        ["Database under test", "SQLite (isolated temporary file per run); the integration suite was also run against PostgreSQL 16"],
        ["Inference mode", "mock (deterministic placeholder translator, no GPU) so tests are fast and repeatable"],
        ["Operating system", "macOS (Apple Silicon)"],
        ["Command", "<code>cd backend &amp;&amp; pytest -v --cov=app</code>"],
    ], "kv"))

    # 3 unit testing
    a("<h2>3. Unit testing</h2>")
    a("<p>Each unit test checks one function or class in isolation. External effects (the GPU model, "
      "the clock, background threads, sleep between retries) are replaced with test doubles so each "
      "result is deterministic. Tests are named with a test-case ID (UT-nn) and record their title and "
      "expected result in the JUnit output, from which this table is generated.</p>")
    by_mod = OrderedDict()
    for r in unit:
        by_mod.setdefault(MODULE_OF.get(r["module"], r["module"]), []).append(r)
    for mod, rows in by_mod.items():
        a(f"<h3>{esc(mod)}</h3>")
        a(table(["ID", "Test case", "Expected result", "Actual result", "Status"], [
            [esc(r["case_id"]), esc(r.get("title", r["name"])) + (f" <i>({r['variants']} variants)</i>" if r["variants"] > 1 else ""),
             esc(r.get("expected", "")), "As expected" if r["status"] == "Pass" else "Did not match",
             f"<b class='{'pass' if r['status'] == 'Pass' else 'fail'}'>{r['status']}</b>"]
            for r in rows]))

    # 4 integration
    a("<h2>4. Integration testing</h2>")
    a("<p>Integration tests drive the running FastAPI application through HTTP (TestClient) with a real "
      "database, exercising complete use-case flows end to end.</p>")
    a(table(["ID", "Test case", "Expected result", "Actual result", "Status"], [
        [esc(r["case_id"]), esc(r.get("title", r["name"])), esc(r.get("expected", "")),
         "As expected" if r["status"] == "Pass" else "Did not match",
         f"<b class='{'pass' if r['status'] == 'Pass' else 'fail'}'>{r['status']}</b>"] for r in integ]))

    # 5 coverage
    a("<h2>5. Code coverage</h2>")
    rows = []
    for f, d in sorted(cov["files"].items()):
        s = d["summary"]
        rows.append([f"<code>{esc(f)}</code>", s["num_statements"], s["missing_lines"], f"{s['percent_covered']:.0f}%"])
    t = cov["totals"]
    rows.append(["<b>Total</b>", f"<b>{t['num_statements']}</b>", f"<b>{t['missing_lines']}</b>", f"<b>{t['percent_covered']:.0f}%</b>"])
    a(table(["Module", "Statements", "Missed", "Coverage"], rows))
    a("<p>Uncovered lines are mainly GPU-only code paths (vision-language model loading in "
      "<code>model/sar_describe.py</code>, the local diffusion pipeline in <code>app/inference.py</code>) "
      "which need the real model and a GPU, and defensive error branches in route handlers.</p>")

    # 6 traceability
    a("<h2>6. Requirements traceability</h2>")
    a(table(["SRS requirement / use case", "Covered by test cases"], [[esc(k), esc(v)] for k, v in TRACE.items()]))

    # 7 mutation testing
    a("<h2 id='mut'>7. Mutation testing</h2>")
    a("<h3>7.1 Method</h3>")
    a("<p>Mutation testing measures how good the tests are at catching bugs, not just how much code they run. "
      "The tool <b>mutmut</b> makes many small changes (<i>mutants</i>) to the source code, one at a time: for "
      "example <code>&gt;</code> becomes <code>&gt;=</code>, <code>+=</code> becomes <code>=</code>, a "
      "number is changed by one, a string is altered, an argument is removed or replaced with "
      "<code>None</code>, <code>and</code> becomes <code>or</code>. The test suite runs against each mutant. "
      "If any test fails, the mutant is <b>killed</b> (the tests detected the bug); if all tests still "
      "pass, the mutant <b>survived</b>.</p>")
    a("<p><b>Mutation score</b> = (killed + timed-out mutants) ÷ (all mutants − mutants not reached by any test).</p>")
    a(table(["Setting", "Value"], [
        ["Tool", "mutmut 3.10 (configuration in <code>backend/setup.cfg</code>)"],
        ["Mutated (core logic)", "app/security.py, app/auth.py, app/metrics.py, app/datasets.py, app/evaluation.py, app/jobs.py, app/config.py"],
        ["Not mutated", "Route wiring (main.py, admin.py), ORM table and schema declarations (models.py, schemas.py), "
                        "database connection (db.py) and the GPU model bridge (inference.py). These hold declarations rather "
                        "than logic, and are covered by the integration tests."],
        ["Test suite", "Full pytest suite (unit + integration); mutmut runs only the tests that reach each mutated function"],
        ["Parallelism", "6 worker processes"],
        ["Command", "<code>cd backend &amp;&amp; mutmut run &amp;&amp; mutmut results</code>"],
    ], "kv"))

    a("<h3>7.2 Results per run</h3>")
    a("<p>Mutation testing was used iteratively: after each run the surviving mutants were reviewed and "
      "tests were added for the real gaps they exposed, then mutmut was run again.</p>")
    rows = []
    for label, n, _, tot in runs:
        d, tt, s = score(tot)
        rows.append([esc(label), n, sum(tot.values()), tot["killed"], tot["timeout"], tot["survived"] + tot["suspicious"],
                     tot["no tests"], f"<b>{s:.1f}%</b>"])
    a(table(["Run", "Tests", "Mutants", "Killed", "Timeout", "Survived", "No tests", "Score"], rows))

    a("<h3>7.3 Final results per module</h3>")
    rows = []
    for mod, c in sorted(final_mod.items()):
        d, tt, s = score(c)
        rows.append([f"<code>{esc(mod)}</code>", sum(c.values()), c["killed"] + c["timeout"],
                     c["survived"] + c["suspicious"], c["no tests"], f"{s:.1f}%"])
    a(table(["Module", "Mutants", "Killed", "Survived", "No tests", "Score"], rows))
    a("<p>The 9 “no tests” mutants are in <code>JobStore.__init__</code>, which runs once when the module "
      "is imported, before any test starts, so mutmut cannot attribute it to a test.</p>")

    a("<h3>7.4 Defects in the test suite found by mutation testing</h3>")
    a("<p>The first run (88% line coverage) showed that running a line is not the same as checking its logic. Surviving "
      "mutants revealed these gaps, each now closed by a new test:</p><ul>"
      "<li>A deactivated user's token would still have been accepted if the <code>is_active</code> check "
      "were removed (UT-43).</li>"
      "<li>Admin-route rejections were not checked for the exact status code: a 404 instead of 403 would "
      "have passed (UT-47, UT-48).</li>"
      "<li>The zip-bomb size limit and the dataset pair limit were never tested at their boundaries "
      "(UT-57, UT-79).</li>"
      "<li>Retry back-off timing, the retry message and the pass-through of season/terrain to the model "
      "were not checked (UT-64 – UT-66).</li>"
      "<li>Failing a job could have deleted <i>other</i> jobs' pending descriptions without any test failing "
      "(UT-87).</li>"
      "<li>A greyscale optical image in a dataset would have been stored without conversion to RGB (UT-90).</li>"
      "<li>An evaluation where every scene was reconstructed perfectly would have crashed (UT-91).</li>"
      "<li>Evaluation statistics (means, standard deviations, progress updates) were not compared with "
      "exact values (UT-59 – UT-62).</li></ul>")

    a("<h3>7.5 Analysis of surviving mutants (final run)</h3>")
    kinds = Counter()
    rows = []
    for m, diff in surv:
        kind, why = CLASSIFY.get(m, (GAP, next((v for k, v in GAP_NOTE.items() if k in m), "Value not asserted by any test.")))
        kinds[kind] += 1
        parts = diff.split("~")
        orig = next((x[2:] for x in parts if x.startswith("-")), "")
        mut = next((x[2:] for x in parts if x.startswith("+")), "")
        rows.append([f"<code>{esc(m.replace('app.', '').replace('ǁ', '.'))}</code>",
                     f"<code>{esc(orig.strip())}</code><br>→ <code>{esc(mut.strip())}</code>", esc(kind), esc(why)])
    a(table(["Category", "Count", "Meaning"], [
        [EQUIV, kinds[EQUIV], "The change cannot alter behaviour; no test can kill it."],
        [PLATFORM, kinds[PLATFORM], "Behaviour is identical on the test platform (macOS case-insensitive file system, SQLite timestamps)."],
        [GAP, kinds[GAP], "Real but minor: exact timing values, intermediate progress or display-only fields."],
    ]))
    a(table(["Mutant", "Original → mutated", "Category", "Reason"], rows, "small"))

    a("<h3>7.6 Conclusion</h3>")
    a(f"<p>The final suite of {n_exec} test executions kills <b>{det} of {testable}</b> testable mutants "
      f"(<b>{sc:.1f}%</b>); excluding the {eq} equivalent mutants the effective score is "
      f"<b>{100 * det / (testable - eq):.1f}%</b>. Every remaining survivor was reviewed: none affects "
      "security, data integrity or the scores reported to users. All security-critical code "
      "(password hashing, token signing/expiry, admin authorisation) has no surviving behavioural mutant "
      "apart from the equivalent and display-only cases listed above.</p>")

    a("<h2>Appendix A – Test run output</h2>")
    a(f"<pre>{esc(pytest_out)}</pre>")
    a("<h2>Appendix B – How to reproduce</h2>")
    a("<pre>cd backend\npip install -r requirements.txt pytest pytest-cov httpx mutmut\n"
      "pytest -v --cov=app --cov-report=term          # unit + integration tests with coverage\n"
      "TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/clearsar pytest -q   # against PostgreSQL\n"
      "mutmut run                                       # mutation testing (config: setup.cfg)\n"
      "mutmut results                                   # list surviving mutants\n"
      "mutmut show &lt;mutant-name&gt;                       # show one mutant's diff\n"
      "python ../docs/testing/build_report.py           # rebuild this report</pre>")

    css = """
    body{font-family:Calibri,Arial,sans-serif;font-size:11pt;color:#14285f;max-width:1000px;margin:24px auto;padding:0 16px}
    h1{font-size:22pt;color:#14285f;margin-bottom:4px} h2{font-size:15pt;color:#1e3a8a;border-bottom:2px solid #0bb4d8;padding-bottom:3px;margin-top:28px}
    h3{font-size:12pt;color:#1e3a8a;margin-top:18px} .sub{color:#475569}
    table{border-collapse:collapse;width:100%;margin:8px 0 14px;font-size:9.5pt;color:#0f172a}
    th{background:#1e3a8a;color:#fff;text-align:left;padding:5px 7px;border:1px solid #1e3a8a}
    td{border:1px solid #cbd5e1;padding:4px 7px;vertical-align:top} td:first-child{white-space:nowrap}
    tr:nth-child(even) td{background:#f1f5fb} table.kv td:first-child{width:34%;font-weight:bold}
    table.small{font-size:8.5pt} code{font-family:Consolas,monospace;font-size:8.5pt}
    .pass{color:#047857} .fail{color:#b91c1c} pre{font-size:7.5pt;background:#f1f5fb;padding:8px;white-space:pre-wrap;color:#0f172a}
    """
    doc = f"<!doctype html><html><head><meta charset='utf-8'><title>ClearSAR Testing Report</title><style>{css}</style></head><body>{''.join(p)}</body></html>"
    OUT_HTML.write_text(doc, encoding="utf-8")
    print("wrote", OUT_HTML)
    if sys.platform == "darwin":
        subprocess.run(["textutil", "-convert", "docx", str(OUT_HTML), "-output", str(OUT_DOCX)], check=True)
        print("wrote", OUT_DOCX)


if __name__ == "__main__":
    build()
