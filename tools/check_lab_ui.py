"""Exercise the standalone app in Chrome. Run after generating its scorecard."""

import csv
from io import StringIO
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
import json
import sys

from verification_harness.lab import examples, assess

path = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
errors = []
with sync_playwright() as p:
    browser = p.chromium.launch(
        headless=True,
        **(
            {
                "executable_path": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
            }
            if Path(
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
            ).is_file()
            else {}
        ),
    )
    page = browser.new_page(viewport={"width": 1487, "height": 1058}, offline=True)
    page.set_default_timeout(3800)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(path.as_uri())

    def snap(name, full=False):
        if out:
            page.screenshot(path=out / name, full_page=full)

    def btn(name):
        return page.get_by_role("button", name=name, exact=True)

    def field(name):
        return page.get_by_label(name, exact=True)

    def fits():
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    def view(title):
        btn(title).click()
        fits()

    def close():
        page.keyboard.press("Escape")

    def load_case(case):
        btn("Load JSON").click()
        field("Or paste JSON").fill(json.dumps(case))
        btn("Load").click()

    def exported_case():
        btn("Export case").click()
        case = json.loads(field("Export contents").input_value())
        close()
        return case

    rows = page.locator("tbody tr")
    expect(rows).to_have_count(4)
    snap("native.png")
    for name in ["Apprise", "Notifiers", "Red Mail", "Reference"]:
        rows.filter(has_text=name).click()
        expect(page.locator("#inspector h2")).to_have_text(name)
        expect(page.locator("#inspector")).to_contain_text("Two requests")
        expect(page.locator("#inspector")).to_contain_text("ms median")
        if name == "Reference":
            expect(page.locator("#inspector")).to_contain_text("through retry readback")
            expect(page.locator("#inspector")).to_contain_text("alerts · first signal")
        btn("View evidence").click()
        expect(page.locator("dialog[open]")).to_contain_text("403")
        close()
    rows.first.focus()
    page.keyboard.press("ArrowDown")
    expect(page.locator("#inspector h2")).to_have_text("Notifiers")
    btn("View evidence").click()
    btn("Open in rubric").click()
    expect(page.locator(".flag")).to_have_text("Failed")
    field("Example").select_option("receipt")
    expect(page.locator(".flag")).to_have_text("Unverified")
    for k in ["stale", "duplicate", "denied", "clean"]:
        field("Example").select_option(k)
        expect(page.locator(".flag")).to_have_text(
            "Passed" if k == "clean" else "Failed"
        )
    field("Attempts with the same ID").fill("1")
    expect(page.locator(".flag")).to_have_text("Unverified")
    field("Attempts with the same ID").fill("2")
    expect(page.locator(".flag")).to_have_text("Passed")
    btn("Export case").click()
    data = json.loads(field("Export contents").input_value())
    assert assess(data)["verdict"] == "pass"
    with page.expect_download() as download:
        btn("Download evidence-case.json").click()
    assert json.load(download.value.path().open()) == data
    close()
    for k in ["artifact", "record", "delivery"]:
        field("Rubric").select_option(k)
        expect(page.locator(".flag")).to_have_text("Unverified")
        field("Example").select_option(k if k != "delivery" else "clean")
        expect(page.locator(".flag")).to_have_text("Passed")
    for k, want in [
        ("{}", "Could not load."),
        ('{"rubric":"delivery","http":"200"}', "Invalid value for http"),
        ('{"rubric":"delivery","http":[true]}', "Invalid value for http"),
        (
            '{"rubric":"delivery","expected":{},"observed":{"access":"true"}}',
            "Invalid value",
        ),
    ]:
        btn("Load JSON").click()
        field("Or paste JSON").fill(k)
        btn("Load").click()
        expect(page.locator("dialog")).to_contain_text(want)
        close()
    load_case(examples()["duplicate"])
    expect(page.locator(".flag")).to_have_text("Failed")
    field("Example").select_option("clean")
    snap("rubric.png", True)
    btn("Blind test").click()
    expect(page.locator("dialog select")).to_have_count(4)
    btn("Reveal answers").click()
    expect(page.locator("dialog")).not_to_contain_text("of 4 correct")
    for i in range(1, 5):
        item = field("Case " + str(i))
        text = item.locator("../..").inner_text()
        key = (
            "receipt"
            if "sender logged" in text
            else "stale"
            if "brief-v2" in text
            else "duplicate"
            if "2 messages" in text
            else "clean"
        )
        item.select_option(key)
    btn("Reveal answers").click()
    expect(page.locator("dialog")).to_contain_text("4 of 4 correct")
    btn("Shuffle again").click()
    expect(page.locator("dialog")).not_to_contain_text("of 4 correct")
    close()
    field("Evidence reference").fill("x" * 1100)
    btn("Add to scorecard").click()
    field("Tool name").fill("My <tool>")
    field("Version or commit").fill("v1.2")
    for k in ["Select", "Send", "Verify", "Deduplicate"]:
        field(k).select_option("manual" if k == "Verify" else "auto")
        field(k + " evidence").fill("local record 123")
    btn("Save entry").click()
    expect(rows).to_have_count(5)
    expect(rows.last).to_contain_text("3/4")
    expect(rows.last).to_contain_text("Passed")
    expect(page.locator("tool")).to_have_count(0)
    page.reload()
    expect(rows).to_have_count(5)
    rows.last.click()
    btn("Edit entry").click()
    field("Send evidence").fill("")
    btn("Save entry").click()
    expect(rows.last).to_contain_text("Open")
    btn("Export").click()
    btn("My entries · JSON").click()
    entries = field("Export contents").input_value()
    assert len(entries) > 1200
    close()

    def remove():
        btn("Edit entry").click()
        btn("Remove entry").click()
        btn("Confirm removal").click()

    remove()
    expect(rows).to_have_count(4)
    btn("Export").click()
    btn("Import entries").click()
    field("Or paste JSON").fill(entries)
    btn("Load").click()
    expect(rows).to_have_count(5)
    remove()
    btn("Export").click()
    btn("Scores · CSV").click()
    assert len(field("Export contents").input_value().splitlines()) == 5
    close()
    btn("Export").click()
    btn("Run evidence · JSON").click()
    run = json.loads(field("Export contents").input_value())
    assert len(run["rows"]) == 4
    close()

    # Even an alert right after a denied read must identify the access failure.
    page.evaluate("""() => {
        const trial = run.rows.at(-1).revoked[0];
        for (const alert of trial.alerts) alert.message = "Sender returned failure";
        for (const event of trial.events) {
            if (event.event === "Local alert") event.reason = "Sender returned failure";
        }
    }""")
    rows.last.click()
    rounds = run["rounds"]
    detection = f"{rounds - 1}/{rounds} alerts" if rounds > 1 else "No alert in"
    expect(page.locator("#inspector")).to_contain_text(detection)
    btn("Export").click()
    btn("Scores · CSV").click()
    scores = list(csv.DictReader(StringIO(field("Export contents").input_value())))
    assert detection in scores[-1]["Revoked access"]
    close()
    page.reload()

    view("Rubric")
    case = examples()["clean"]
    case["steps"] = {
        k: dict(v) for k, v in run["rows"][-1]["trials"][0]["steps"].items()
    }
    load_case(case)
    field("Evidence reference").fill("retry log")
    assert exported_case() == case | {"notes": "retry log"}
    field("Copies observed").fill("2")
    changed = exported_case()
    assert changed["steps"] == case["steps"] and changed["observed"]["copies"] == 2
    btn("Add to scorecard").click()
    for key, step in case["steps"].items():
        expect(field(key.title())).to_have_value(step["state"])
        expect(field(key.title() + " evidence")).to_have_value(step["evidence"])
    close()

    # A one-line input drops CR and LF. Even textareas normalize CRLF to LF.
    other = examples()["clean"]
    other["expected"]["version"] += "\r"
    other["observed"]["destination"] += "\n"
    load_case(other)
    field("Evidence reference").fill("raw input")
    assert exported_case() == other | {"notes": "raw input"}

    case["observed"]["version"] += "\n"
    case["expected"]["destination"] += "\r\n"
    case["steps"]["send"]["evidence"] += "\r\nsecond line"
    load_case(case)
    expect(page.locator(".flag")).to_have_text("Failed")
    field("Evidence reference").fill("exact match")
    assert exported_case() == case | {"notes": "exact match"}
    btn("Add to scorecard").click()
    field("Tool name").fill("Line breaks")
    field("Version or commit").fill("v1")
    expect(page.locator("dialog .flag")).to_have_text("Failed")
    btn("Save entry").click()
    expect(rows.last).to_contain_text("Failed")
    btn("Edit entry").click()
    field("Version or commit").fill("v2")
    btn("Save entry").click()
    expect(rows.last).to_contain_text("Failed")
    btn("View evidence").click()
    btn("Open in rubric").click()
    assert exported_case() == case | {"notes": "exact match"}
    field("Observed version").fill(case["expected"]["version"])
    expect(page.locator(".flag")).to_have_text("Failed")
    assert exported_case()["expected"] == case["expected"]
    field("Expected destination").fill(case["observed"]["destination"])
    expect(page.locator(".flag")).to_have_text("Passed")
    view("Scorecard")
    remove()

    view("Rubric")
    http_cases = []
    for codes, access, verdict, want in [
        ([200, 200], True, "pass", "Recipient opened the link (HTTP 200)."),
        ([403], True, "fail", "Recipient access failed (HTTP 403)."),
        ([200, 403], True, "fail", "Recipient access failed (HTTP 403)."),
        ([403], None, "fail", "Recipient access failed (HTTP 403)."),
        ([200], False, "fail", "Recipient access failed."),
        ([200], None, "unevaluable", "Evidence incomplete."),
        ([], True, "unevaluable", "No HTTP response recorded."),
        (None, True, "pass", "Readback succeeded."),
    ]:
        sample = examples()["clean"] | {
            "http": codes,
            "steps": run["rows"][-1]["trials"][0]["steps"],
        }
        sample["observed"]["access"] = access
        http_cases.append(sample)
        load_case(sample)
        label = {"pass": "Passed", "fail": "Failed", "unevaluable": "Unverified"}[
            verdict
        ]
        expect(page.locator(".flag." + verdict)).to_have_text(label)
        line = page.locator(".checkline").filter(has_text="Access")
        expect(line.locator(".checkstate." + verdict)).to_contain_text(label)
        expect(line.locator("span:last-child")).to_have_text(want)
        assert assess(sample)["verdict"] == verdict
    load_case(http_cases[1])
    field("Evidence reference").fill("denied read")
    assert exported_case()["http"] == [403]
    btn("Add to scorecard").click()
    expect(page.locator("dialog .flag.fail")).to_have_text("Failed")
    expect(page.locator("dialog .result")).to_contain_text("Automation · Open")
    close()

    view("Method")
    expect(page.locator("main a")).to_have_count(3)
    expect(page.locator("main")).to_contain_text("one-second throttle")
    view("Scorecard")
    for width in [320, 375, 390, 728, 768, 820, 1060, 1280, 1487]:
        page.set_viewport_size({"width": width, "height": 844 if width < 700 else 1058})
        fits()
        if width == 390:
            snap("mobile.png", True)
        btn("Add a tool").click()
        assert page.locator("dialog").evaluate("d=>d.scrollWidth<=d.clientWidth+1")
        close()
        view("Rubric")
        view("Method")
        view("Scorecard")
    page.emulate_media(color_scheme="dark")
    view("Scorecard")
    snap("dark.png")
    view("Rubric")
    view("Method")
    assert not errors, errors
    tests = list(examples().values()) + http_cases
    no_readback = examples()["stale"]
    del no_readback["observed"]["access"]
    tests.append(no_readback)
    for r in run["rows"]:
        tests += r["trials"] + r["revoked"]
    for copies in [None, 0, 1, 2]:
        for closed in [None, False, True]:
            for attempts in [None, 1, 2]:
                for access in [None, False, True]:
                    sample = examples()["clean"]
                    sample["observed"].update(
                        copies=copies,
                        attempts=attempts,
                        window_closed=closed,
                        access=access,
                    )
                    sample["steps"] = run["rows"][-1]["trials"][0]["steps"]
                    tests.append(sample)
    assert page.evaluate("tests=>tests.map(evaluate)", tests) == [
        assess(case) for case in tests
    ]
    print(
        "Passed row selection, drills, evidence, new entries, editing, removal, reload, export / reload, keyboard, 9 widths and",
        len(tests),
        "JS-Python comparisons",
    )
    browser.close()
