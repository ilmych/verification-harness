# Verification Lab

**Try it in a browser.** From the project root, render the saved run with Python 3.11 or later.

```sh
PYTHONPATH=src python3 -m verification_harness scorecard "data/delivery/smtp-v1.json" --html "lab.html"
```

Open `lab.html` in your browser. The scorecard and rubric work offline. No mailbox, login or API key is required.

1. Select a row and choose **View evidence**. Expand a trial to see each request, the independent recipient check, the separate access failure and the recovery. **Open in rubric** loads the first normal trial.
2. Open **Rubric → Blind test** to classify four shuffled cases before revealing the key. Try the clean, stale, duplicate, receipt-only and access-denied examples. Change a field and watch the verdict. **Clear fields** starts a fresh evaluation.
3. To evaluate a real workflow, enter sanitized observations from the receiving system. Choose **Add to scorecard** to record the tested version, work left to the caller, alert window and evidence for each step. Entries are labeled self-reported. The browser does not visit arbitrary URLs or gather proof for you.
4. **Export** offers a CSV of scores, the recorded run JSON and a separate JSON backup of your entries. **Import entries** adds that backup to the list. The rubric accepts a single evidence case through **Load JSON**. A local file uses browser storage where available. In Canvi each viewer has a separate document. Export before closing if storage is unavailable. Use synthetic IDs and keep secrets and private message contents out of these files.

## Evaluate a case

To assess a case with the standard library, run these commands from the project root.

```sh
export PYTHONPATH=src
python3 -m verification_harness sample clean > "case.json"
python3 -m verification_harness assess "case.json"
```

The assessment exits with 0 for a pass, 1 for a failure and 2 for incomplete evidence. Invalid input also exits 2 with a diagnostic on stderr. Other samples are `stale`, `duplicate`, `receipt`, `denied`, `artifact` and `record`. The [rubric pack](../src/verification_harness/lab/pack.json) explains how to gather the evidence for each task.

```json
{
  "rubric": "delivery",
  "expected": {"destination": "reader@example.org", "version": "brief-v3"},
  "observed": {
    "destination": "reader@example.org",
    "access": true,
    "version": "brief-v3",
    "copies": 1,
    "attempts": 2,
    "window_closed": true
  },
  "steps": {
    "select": {"state": "auto", "evidence": "Manifest points to brief-v3"},
    "send": {"state": "auto", "evidence": "Envelope observed in the target inbox"},
    "verify": {"state": "manual", "evidence": "A tester opened the link as the recipient"},
    "deduplicate": {"state": "auto", "evidence": "Retry log shows the same ID was suppressed"}
  }
}
```

This synthetic delivery passes and scores 3/4. A destination is the inbox, folder or workspace identifier. A version is the marker read from the opened content. Compare both as exact strings. Counts are nonnegative integers. Leave absent observations out or use null. Duplicate prevention requires one copy after at least two attempts with the same ID and a closed window. A second copy already establishes failure. A version marker counts only after confirmed recipient access. A stale-looking subject alone leaves version unverified.

A failed check decides the verdict. All four checks must pass to earn a pass. Otherwise the result is unverified (`unevaluable`). Scoring is separate. For each of select, send, verify and deduplicate, use `auto`, `manual`, `failed` or `unknown` with a short evidence reference. Manual and failed steps with evidence score zero. An automatic step must also pass the corresponding recipient checks. Missing evidence or an untested step keeps the total open. A step must earn credit in every repeated trial to score a point.

## Collect a fresh measurement

The optional benchmark was tested on Python 3.13. Create a clean environment and install the pinned dependencies. Package installation requires access to a package index.

```sh
python3.13 -m venv ".venv"
".venv/bin/python" -m pip install -r "benchmark-requirements.txt"
export PYTHONPATH=src
".venv/bin/python" -m verification_harness benchmark --rounds 3 --watch-ms 1000 --output "run.json"
".venv/bin/python" -m verification_harness scorecard "run.json" --html "new-lab.html"
```

Use a new output filename. A failed collection leaves any previous file at that path in place. Check the exit code and start time. A completed experiment can include failed workflows. The renderer checks internal consistency and recalculates the totals. It cannot authenticate a file's author.

The [adapters](../src/verification_harness/lab/senders.py) pin three open-source SMTP clients by package version and tested driver files. The source links identify matching upstream revisions. The clients share an email transport API. The comparison asks how much of a larger delivery task those calls cover. It does not measure every integration, configuration or feature in those projects.

The CLI creates an isolated SMTP inbox and HTTP fixture on ephemeral IPv4 loopback ports. No live mail is sent. Both versions are available at the start of a normal trial. A caller supplies each mailer the selected version link. The reference workflow selects from the fixture manifest, checks the inbox for the delivery ID before a sequential retry and performs its own readback. The evaluator independently reads the SMTP envelope, parses the delivered link, opens it under a synthetic recipient identity and checks the returned marker after the observation window. It only follows the current trial's local URLs.

Each round also uses a new delivery ID with recipient access denied. Alert timing starts at the first request. Verification credit requires the workflow to read the link, receive HTTP 403 and raise an alert that the recipient could not open the brief. A send failure or a 403 found only by the independent evaluator earns no verification credit. After the window the operator fixture restores access and reopens the original links. The recovery is recorded separately from the score.

Setup milliseconds cover import and client construction in one process. Shared imports can be cached. The median two-request time runs from job start through the final workflow event of each normal trial. It includes the reference workflow’s own readback and [Apprise’s built-in throttle](https://github.com/caronc/apprise/blob/907757061745bbaf981923619f47dc3272b09735/apprise/plugins/email/base.py#L686) between sends. It excludes the quiet window, independent inspection and recovery. Installation and human time were not measured. Work descriptions identify actions left to the caller. Sequential retries do not establish concurrency safety, crash recovery or behavior of a hosted mail service.

## Check the implementation

```sh
export PYTHONPATH=src
python3 -m unittest discover -s "tests" -v
python3 -m verification_harness verify-lock
```

To test the UI in an environment with Python Playwright and Chrome on macOS or its Chromium browser installed, run `python3 tools/check_lab_ui.py lab.html`. An optional second argument points to an existing screenshot directory. The browser runs offline in an isolated profile.
