import asyncio
from unittest.mock import AsyncMock

import pytest
from tests.unit.test_local_mode import local_owner_app  # noqa: F401

pytestmark = pytest.mark.usefixtures("local_owner_app")

REQUEST = ("Run the private first test you proposed for MenuSnap. Check 20 public Bengaluru café websites "
           "for difficult PDF menus and build one offline sample with fictional menu items. "
           "Stop if fewer than 5 menus qualify or the sample takes more than 2 hours. "
           "Do not contact anyone, publish, submit anything or sign me up. "
           "Show actual evidence and tell me what is still unknown.")


def test_stop_rule_is_never_a_recruitment_hypothesis():
    from app.chat.experiments import requested_hypothesis
    assert requested_hypothesis(REQUEST) is None
    assert requested_hypothesis("Test whether operators will pay. Stop if fewer than 5 agree.") == "operators will pay"
    assert requested_hypothesis("Check if people will pay $12.50") == "people will pay $12.50"


@pytest.mark.parametrize("observed,qualified,build", [(4, 4, False), (19, 3, False), (19, 4, False), (20, 4, False), (20, 5, True)])
def test_private_trial_counts_only_firsthand_quotes_and_honors_the_stop_rule(monkeypatch, observed, qualified, build):
    from app.chat import site_trial
    from app.api import model_apps

    pages = [dict(url=f"https://cafe{i}.example/menu", title=f"Café {i}", excerpt="Menu PDF only. No accessible alternative.")
             for i in range(observed)]
    read = AsyncMock(return_value=pages)
    monkeypatch.setattr(site_trial, "read_sites", read)
    rows = [dict(site=i, business=f"Café {i}", verdict="direct" if i < qualified else "absent", quote="Menu PDF only." if i < qualified else "")
            for i in range(observed)]
    rows.extend([rows[0], dict(site=90, business="Missing", verdict="direct", quote="Menu PDF only.")])
    monkeypatch.setattr(site_trial, "_llm_json", AsyncMock(return_value={"sites": rows}))
    builder = AsyncMock(return_value={"id": "doc_test", "title": "Offline sample"})
    monkeypatch.setattr(model_apps, "build", builder)
    monkeypatch.setattr(site_trial, "is_paused", lambda _: False)
    reply = asyncio.run(site_trial.run("v", REQUEST))
    assert f"{qualified} matching" in reply["body_md"]
    assert len(reply["citations"]) == observed
    assert builder.await_count == int(build)
    assert "Do not contact" not in read.await_args.args[0]
    if build:
        assert "fictional menu items" in builder.await_args.args[1].prompt
        assert "accessible alternative" not in builder.await_args.args[1].prompt
    elif observed < 20:
        assert "Incomplete" in reply["body_md"]
        assert ("Stop." in reply["body_md"]) == (qualified + 20 - observed < 5)
    else:
        assert "Stop" in reply["body_md"]


def test_real_chat_routes_private_test_once_without_recruitment(local_owner_app, monkeypatch):  # noqa: F811
    from tests.company_os_harness import company_os_test_client
    from app.chat import site_trial, execute
    from app.experiments import recruitment

    def unexpected(*args, **kwargs):
        pytest.fail("Website tests must not prepare recruitment.")

    monkeypatch.setattr(recruitment, "prepare", unexpected)
    monkeypatch.setattr(execute, "local_capability_reply", lambda name: None)
    monkeypatch.setattr("app.chat.router.local_capability_reply", lambda name: None)
    read = AsyncMock(return_value=[{"url": "https://cafe.example/menu", "title": "Café", "excerpt": "A menu."}])
    monkeypatch.setattr(site_trial, "read_sites", read)
    monkeypatch.setattr(site_trial, "_llm_json", AsyncMock(return_value={"sites": []}))
    with company_os_test_client(local_owner_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        venture = client.post("/ventures", json={"raw_idea": "Help cafés with menus", "start": False}).json()
        path = f"/ventures/{venture['id']}/chat"
        thread = client.post(path + "/conversations", json={"idempotency_key": "private-site-sample"}).json()
        assert "id" in thread, thread
        for _ in range(2):
            response = client.post(path, json={"message": REQUEST, "conversation_id": thread["id"],
                "idempotency_key": "private-test"})
            assert response.status_code == 200, response.text
            assert "Incomplete" in response.json()["body_md"]
        assert read.await_count == 1
        detail, = client.get(f"/ventures/{venture['id']}/experiments").json()["items"]
        assert "difficult PDF menus" in detail["hypothesis"]
        assert "fictional" not in detail["hypothesis"] and "contact" not in detail["hypothesis"]
        assert detail["outcome"] == "inconclusive"
        assert detail["sources"] == [{"href": "https://cafe.example/menu", "label": "cafe.example"}]
        plan = client.get(f"/ventures/{venture['id']}/idea-page").json()["market_plan"]
        assert detail["id"] in plan["evidence"][0]["href"]
        assert "no verified sample" in plan["why"].lower()
        assert "new test" in plan["next"] and "retry" not in plan["next"]


def test_exact_website_instruction_runs_without_a_prefix_but_prose_does_not(local_owner_app, monkeypatch):  # noqa: F811
    from app.chat import site_trial
    from tests.company_os_harness import company_os_test_client

    trial = ("Check 6 public websites of plumbers for evidence that customers can ask for a phone call. "
             "Stop if fewer than 2 sites qualify.")
    for text in ("Not now. " + trial, f"“{trial}”", "Should we " + trial, trial + " Wait for approval.",
                 trial.replace("6 public", "60 public"), trial.replace("phone call", "phone call and build a demo")):
        assert site_trial.requested("v", text) is None
    assert site_trial.requested("v", trial) == trial

    read = AsyncMock(return_value=[])
    monkeypatch.setattr(site_trial, "read_sites", read)
    monkeypatch.setattr("app.chat.router.local_capability_reply", lambda name: None)
    with company_os_test_client(local_owner_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        venture = client.post("/ventures", json={"raw_idea": "Callback tools for plumbers", "start": False}).json()
        path = f"/ventures/{venture['id']}/chat"
        thread = client.post(path + "/conversations", json={"idempotency_key": "custom-check"}).json()
        response = client.post(path, json={"message": trial, "conversation_id": thread["id"],
                                           "idempotency_key": "direct-check"})
        assert response.status_code == 200 and "No readable sites" in response.json()["body_md"]
        read.assert_awaited_once()


def test_stored_trial_drives_the_plan_and_can_be_requested_without_pasting(local_owner_app):  # noqa: F811
    from app.chat import site_trial
    from app.db.models import Venture
    from app.db.supymem_models import IdeaRevision, IdeaSession
    from app.state import db
    from app.ventures.market_plan import current
    from tests.company_os_harness import company_os_test_client
    from core.clock import utcnow
    import json

    selected = "Privately check 20 public café websites for menu prices. Stop if fewer than 5 qualify."
    with company_os_test_client(local_owner_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        venture = client.post("/ventures", json={"raw_idea": "Help cafés with menus", "start": False}).json()
        vid = venture["id"]
        now = utcnow()
        common = dict(workspace_id=venture["workspace_id"], venture_id=vid, created_at=now)
        with db()() as session:
            session.add(IdeaSession(id="first", case="know", state="reviewing", current_revision_id="a", updated_at=now, **common))
            session.flush()
            session.add(IdeaRevision(id="a", session_id="first", rev=1, source="agent", summary="Offer",
                structured=json.dumps({"customer": "cafés", "offer": "publish menus", "_selected_test": selected}), **common))
            session.commit()
            assert current(session, session.get(Venture, vid))["next"] == selected
        assert site_trial.requested(vid, "Run the first test.") == selected
        assert not site_trial.requested(vid, "Do not run the first test.")
        assert not site_trial.requested(vid, "Should we run the first test?")


def test_unreadable_assessment_does_not_mean_zero_matches(monkeypatch):
    from app.chat import site_trial
    monkeypatch.setattr(site_trial, "is_paused", lambda _: False)
    monkeypatch.setattr(site_trial, "read_sites", AsyncMock(return_value=[
        {"url": "https://cafe.example/menu", "title": "Café", "excerpt": "Brunch."}]))
    monkeypatch.setattr(site_trial, "_llm_json", AsyncMock(return_value=None))
    reply = asyncio.run(site_trial.run("v", REQUEST))
    assert "unknown" in reply["body_md"] and "0 matching" not in reply["body_md"]
    assert reply["citations"][0]["href"] == "https://cafe.example/menu"


def test_hotel_prices_are_not_evidence_of_menu_difficulty(monkeypatch):
    from app.chat import site_trial
    prices = "INR 1025 INR 1025 INR 1025 INR 875 INR 725"
    page = dict(url="https://hotel.example/menu", title="Taj Hotel", excerpt=prices)
    monkeypatch.setattr(site_trial, "is_paused", lambda _: False)
    monkeypatch.setattr(site_trial, "read_sites", AsyncMock(return_value=[page]))
    monkeypatch.setattr(site_trial, "_llm_json", AsyncMock(return_value={"sites": [
        dict(site=0, business="Taj Hotel", quote=prices, verdict="direct")]}))
    answer = asyncio.run(site_trial.run("v", REQUEST))["body_md"]
    assert "No verified sample" in answer and prices not in answer and "Incomplete" in answer


def test_literal_phrase_is_verified_on_the_actual_page(monkeypatch):
    from app.chat import site_trial
    monkeypatch.setattr(site_trial, "is_paused", lambda _: False)
    pages = [dict(url=f"https://co{i}.example", title=f"Co{i}", excerpt=excerpt) for i, excerpt in
             enumerate(["Request a callback today.", "Join our mailing list.", "Join our mailing list."])]
    monkeypatch.setattr(site_trial, "read_sites", AsyncMock(return_value=pages))
    monkeypatch.setattr(site_trial, "_llm_json", AsyncMock(return_value={"sites": [
        dict(site=i, business=f"Co{i}", quote="Request a callback", verdict="direct") for i in range(3)]}))
    text = "Check 3 public websites of plumbers for the phrase “request a callback”. Stop if fewer than 2 sites qualify."
    answer = asyncio.run(site_trial.run("v", text))["body_md"]
    assert "1 matching site " in answer and "Stop" in answer
    assert "co0.example · Match" in answer
    assert "co1.example · Phrase not found" in answer and "co2.example · Phrase not found" in answer
    assert "exploratory" not in answer.lower()


@pytest.mark.parametrize("count,minimum,repeat", [(3, 1, True), (4, 1, False), (4, 2, True)])
def test_alternative_wording_is_exploratory_only_after_a_stop(monkeypatch, count, minimum, repeat):
    from app.chat import site_trial

    texts = ["Book a call", "BOOK  A CALL", "A different offer", "Book a call"]
    pages = [dict(url=f"https://co{i}.example", title=f"Co{i}", excerpt=text) for i, text in enumerate(texts)]
    review = AsyncMock(return_value={"sites": [
        dict(site=i, business=f"Co{i}", quote="Book a call" if i == 2 else text,
             verdict="third_party" if i == 3 else "absent")
        for i, text in enumerate(texts)]})
    monkeypatch.setattr(site_trial, "read_sites", AsyncMock(return_value=pages[:count]))
    monkeypatch.setattr(site_trial, "is_paused", lambda _: False)
    monkeypatch.setattr(site_trial, "_llm_json", review)
    reply = asyncio.run(site_trial.run("v", f"Check {count} public websites of plumbers for the phrase “call me”. "
                                      f"Stop if fewer than {minimum} sites qualify."))
    assert reply["measured"] == {"events": 3, "phrase_matches": 0}
    assert ('2 businesses used “Book a call” (co0.example, co1.example)' in reply["body_md"]) is repeat
    assert ("exploratory" in reply["body_md"].lower()) is repeat
    review.assert_awaited_once()


def test_print_sample_shows_every_verdict_and_excludes_unverified_firms(monkeypatch):
    from app.chat import site_trial

    text = ("Check 10 public websites of independent UK printers with 5-30 employees "
            "for the phrase “request a quote”. Stop if fewer than 2 sites qualify.")
    pages, findings = [], []

    def page(title, excerpt, business, verdict):
        index = len(pages)
        if index < 3:
            excerpt = "Independent UK printer with 11 employees. " + excerpt
        pages.append(dict(url=f"https://firm{index}.example/printing", title=title, excerpt=excerpt))
        if verdict:
            findings.append(dict(site=index, business=business, quote="", verdict=verdict))

    page("A & B Printing Ltd. | Request a Quote", "Print in Leeds", "A&B Printing Ltd", "absent")
    page("King’s Print", "Request  a quote today", "King's Print", "direct")
    page("Café Print", "Request a quoted estimate", "Café Print", "absent")
    page("Kite Print", "Request a quote", "Kite Print", "size_unknown")
    page("Magazine", "Request a quote", "", "third_party")
    page("Fineprint Co", "Request a quote", "Print Co", "direct")
    page("King’s Print", "Request a quote", "King’s Print", "direct")
    page("No result", "Request a quote", "", None)
    page("firm8.example", "Request a quote", "Firm8", "direct")
    page("Conflicting Ltd", "Request a quote", "Conflicting Ltd", "direct")
    findings.append({**findings[-1], "verdict": "unknown"})
    review = AsyncMock(return_value={"sites": findings})
    monkeypatch.setattr(site_trial, "is_paused", lambda _: False)
    monkeypatch.setattr(site_trial, "read_sites", AsyncMock(return_value=pages))
    monkeypatch.setattr(site_trial, "_llm_json", review)
    reply = asyncio.run(site_trial.run("v", text))
    body = reply["body_md"]
    assert "2 matching sites · 3 of 10 assessed" in body and "Incomplete" in body
    assert "target is 2 of 10" in body
    assert reply["measured"] == {"events": 3, "phrase_matches": 2}
    assert "firm0.example · Match in title" in body and "firm1.example · Match" in body
    assert "firm2.example · Phrase not found" in body
    assert "firm3.example · Unknown · business size not verified" in body
    assert "firm4.example · Outside the requested group · third-party page" in body
    assert "firm5.example · Unknown" in body and "firm6.example · Duplicate" in body
    assert all(f"firm{i}.example · Unknown" in body for i in (7, 8, 9))
    assert [source["href"] for source in reply["citations"]] == [page["url"] for page in pages]
    assert review.await_count == 1


@pytest.mark.parametrize("interrupted,matches", [(False, 6), (False, 5), (False, 0), (False, 1), ("cancel", 6), ("crash", 6), ("pivot", 6), ("unreadable", 6)])
def test_approval_runs_the_saved_check_once_and_only_for_its_owner(local_owner_app, monkeypatch, interrupted, matches):  # noqa: F811
    from app.chat import site_trial, execute
    from app.chat.conversations import ConversationScope
    from app.db.models import ChatConversation, Venture
    from app.db.supymem_models import IdeaRevision, IdeaSession, Experiment
    from app.core.providers_local import save_settings
    from app.core.local_secrets import update_settings
    from app.tasks.founder_review import evidence
    from app.state import db
    from app.ventures.market_plan import current
    from tests.company_os_harness import company_os_test_client
    from core.clock import utcnow
    import json

    selected = "Check 6 public websites of plumbers for the phrase “request a callback”. Stop if fewer than 2 sites qualify."
    if matches == 5:
        # Five literal quotes support the workflow in other words. The invented sixth cannot count.
        selected = "Check 6 public websites of plumbers for evidence that customers can ask for a phone call. Stop if fewer than 2 sites qualify."
    with company_os_test_client(local_owner_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        venture = client.post("/ventures", json={"raw_idea": "Callback tools for plumbers", "start": False}).json()
        vid = venture["id"]
        now = utcnow()
        common = dict(workspace_id=venture["workspace_id"], venture_id=vid, created_at=now)
        fields = {"customer": "plumbers", "_selected_test": selected, "_test_requested": True}
        with db()() as session:
            session.add(IdeaSession(id="first", case="know", state="confirmed", current_revision_id="a",
                                    confirmed_revision_id="a", updated_at=now, **common))
            session.flush()
            session.add(IdeaRevision(id="a", session_id="first", rev=1, source="agent", summary="Offer",
                structured=json.dumps(fields), **common))
            session.commit()
        excerpt = "Request a callback today." if matches else "We repair leaking taps."
        pages = [dict(url=f"https://co{i}.example", title=f"Co{i}", excerpt=excerpt) for i in range(6)]
        read = AsyncMock(return_value=pages)
        monkeypatch.setattr(site_trial, "read_sites", read)
        monkeypatch.setattr(site_trial, "_llm_json", AsyncMock(return_value={"sites": [
            dict(site=i, business=f"Co{i}", quote=excerpt if i != 2 else "Ask for an estimate",
                 verdict="location_unknown" if matches == 1 and i else "direct" if matches else "absent")
            for i in range(6)]}))
        save_settings(provider="openai_compatible", base_url="http://127.0.0.1:11434/v1",
                      models={"chat": "local-chat"}, api_key="")
        update_settings("capabilities", {"routines": True, "background_work": True}, {})
        check_capability = execute.local_capability_reply
        monkeypatch.setattr(execute, "local_capability_reply", lambda name: {"body_md": "Disabled"})
        assert "Disabled" in asyncio.run(site_trial.delegated(vid, "a"))["body_md"]
        assert read.await_count == 0
        monkeypatch.setattr(execute, "local_capability_reply",
                            lambda name: None if name in {"research", "run_for_me_experiments"} else check_capability(name))
        assert asyncio.run(site_trial.delegated(vid, "stale")) is None
        if interrupted == "pivot":
            def pivot(*_):
                with db()() as session:
                    idea = session.get(IdeaSession, "first")
                    idea.current_revision_id = "pivot"
                    session.add(IdeaRevision(id="pivot", session_id=idea.id, rev=2, source="founder",
                        summary="New offer", structured=json.dumps({"customer": "dentists"}), **common))
                    session.commit()
                return pages

            read.side_effect = pivot
            response = asyncio.run(site_trial.delegated(vid, "a"))
            assert "earlier idea" in response["body_md"] and not response.get("citations")
            with db()() as session:
                assert not current(session, session.get(Venture, vid))["evidence"]
                assert session.query(Experiment).filter_by(venture_id=vid, state="concluded").count() == 1
            return
        failure = "No readable sites" if interrupted == "unreadable" else "interrupted"
        if interrupted == "unreadable":
            read.return_value = []
            result = asyncio.run(site_trial.delegated(vid, "a"))
            assert failure in result["body_md"] and "new test" in result["body_md"]
            assert result["actions"] == [{"label": "Check capabilities", "href": "/settings/local/capabilities"}]
        elif interrupted:
            read.side_effect = asyncio.CancelledError
            with monkeypatch.context() as m:
                if interrupted == "crash":
                    m.setattr(site_trial, "_conclude", lambda *_: None)  # Simulate exit before the final write.
                with pytest.raises(asyncio.CancelledError):
                    asyncio.run(site_trial.delegated(vid, "a"))
            if interrupted == "crash":
                from datetime import timedelta
                early = asyncio.run(site_trial.requested_run(vid, "Run the first test", selected))
                assert "already started" in early["body_md"]
                with db()() as session:
                    assert "no saved result" in current(session, session.get(Venture, vid))["plan"]
                    session.query(Experiment).filter_by(venture_id=vid).one().started_at = now - timedelta(hours=1)
                    session.commit()
        else:
            result = asyncio.run(site_trial.delegated(vid, "a"))
            assert f"{matches} matching" in result["body_md"]
            if matches == 1:
                assert "5 more distinct businesses" in result["body_md"] and "1 more match" in result["body_md"]
            action, = result["actions"]
            assert action.get("action") == "chat.new_conversation", result["body_md"]
            assert action["payload"] == {"privatePrompt": "Run a founder review now."}
            detail, = client.get(f"/ventures/{vid}/experiments").json()["items"]
            assert detail["sources"] == [
                {"href": page["url"], "label": f"co{i}.example"} for i, page in enumerate(pages)]
            assert f"{matches} matching" in detail["learning"]
            assert "**Next**" not in detail["learning"]
        assert asyncio.run(site_trial.delegated(vid, "a")) is None
        again = asyncio.run(site_trial.requested_run(vid, "Run the first test", selected))
        assert (failure if interrupted else f"{matches} matching") in again["body_md"]
        path = f"/ventures/{vid}/chat"
        thread = client.post(path + "/conversations", json={"idempotency_key": "private-site-sample"}).json()
        with db()() as session:
            chat = session.get(ChatConversation, thread["id"])
            task = ConversationScope(chat.id, vid, chat.workspace_id, chat.creator_person_id, chat.visibility)
            review = evidence(session, task)
        monkeypatch.setattr("app.chat.router.local_capability_reply", lambda name: None)
        replay = client.post(path, json={"message": "Run the first test.", "conversation_id": thread["id"],
            "reply_to_question": True, "idempotency_key": "replay-site-test"})
        assert replay.status_code == 200 and (failure if interrupted else f"{matches} matching") in replay.json()["body_md"]
        pasted = client.post(path, json={"message": selected, "conversation_id": thread["id"],
            "idempotency_key": "paste-saved-test"})
        assert pasted.status_code == 200 and pasted.json()["body_md"] == replay.json()["body_md"]
        # Each request gets its own reply, even when both reference one saved result.
        assert pasted.json()["id"] != replay.json()["id"]
        assert read.await_count == 1
        if interrupted:
            assert "new test" in replay.json()["body_md"]
            assert replay.json()["actions"][0]["href"] == "/settings/local/capabilities"
        if matches == 1:
            run_review = AsyncMock(return_value={"body_md": "Review of the partial sample", "actions": [], "kind": "founder_review"})
            monkeypatch.setattr("app.tasks.founder_review.run_now", run_review)
            reply = client.post(path, json={"message": action["payload"]["privatePrompt"], "conversation_id": thread["id"],
                "idempotency_key": "requested-private-review"})
            assert reply.status_code == 200 and reply.json()["kind"] == "founder_review", reply.text
            run_review.assert_awaited_once_with(vid)
        with db()() as session:
            assert evidence(session, task) == review
            assert session.query(Experiment).filter_by(venture_id=vid, state="concluded").count() == 1
            plan = current(session, session.get(Venture, vid))
            assert plan["state"] == "explore"
            assessed = matches if matches in (1, 5) else 6
            if matches == 5:
                assert review["experiment"]["measured"] == {"events": 5, "signal_matches": 5}
                assert "Unknown · supporting quote not verified" in result["body_md"]
                assert "1 more distinct business" in plan["next"] and "match target is met" in plan["next"]
            assert ("no verified sample" if interrupted else f"{matches} of {assessed}") in plan["why"] and plan["next"] != selected

            assert review["market_plan"] == plan
            assert review["experiment"]["outcome"] == "inconclusive"
            if not interrupted:
                if not matches:
                    learning = review["experiment"]["untrusted"]["learning"]
                    assert learning.count("Other wording: “We repair leaking taps.”") == 5
                    assert "5 businesses used" in learning and "exploratory" in learning.lower()
                    assert "Ask for an estimate" not in learning
                    assert "0 matching sites" in learning
                assert "cannot establish demand" in plan["why"]
                assert plan["next"] in result["body_md"] and plan["next"] in replay.json()["body_md"]
                if assessed == 6:
                    assert ("interview" if matches else "different observable sign") in plan["next"]
                private, = replay.json()["actions"]
                assert private["action"] == "routines.create"
                assert private["payload"] == {"goal": "Run a founder review now."}
                update_settings("capabilities", {"content": False}, {})
                blocked = asyncio.run(site_trial.requested_run(vid, "Run the first test", selected))
                assert plan["next"] in blocked["body_md"] and "Draft content" in blocked["body_md"]
                settings, = blocked["actions"]
                assert settings["href"] == "/settings/local/capabilities"
                assert read.await_count == 1

            def revise(rev, **changes):
                idea = session.get(IdeaSession, "first")
                idea.current_revision_id = idea.confirmed_revision_id = f"revision{rev}"
                session.add(IdeaRevision(id=idea.current_revision_id, session_id=idea.id, rev=rev,
                    source="founder", summary="Offer", structured=json.dumps({**fields, **changes}), **common))
                session.commit()
                return current(session, session.get(Venture, vid))

            assert revise(2, workflow="Updated notes") == plan
            revised = evidence(session, task)
            assert "Updated notes" in revised["idea"]
            assert revised == {**review, "idea": revised["idea"]}
            assert not revise(3, customer="dentists")["evidence"]
            assert not {"market_plan", "experiment"}.intersection(evidence(session, task))
            assert not revise(4)["evidence"]  # Returning to the original words after a pivot is a new choice.
        assert asyncio.run(site_trial.delegated(vid, "revision4")) is None
        stale = asyncio.run(site_trial.requested_run(vid, "Run the first test", selected))
        assert f"{matches} matching" not in stale["body_md"] and read.await_count == 1


def test_public_site_check_keeps_contacts_and_url_paths_local(monkeypatch):
    import json

    from app.boundary import Segment
    from app.boundary.classify import classify
    from app.boundary.detectors import pii
    from app.chat import site_trial

    pages = [dict(url=f"https://kennel{i}.example/forms?ref=private{i}",
                  title=f"Kennel {i} • 202-555-010{i}", excerpt=f"10{i} Main Street, Boston. Print and bring your form.")
             for i in range(6)]
    # A single prompt containing the raw excerpts is correctly refused.
    original = json.dumps(pages)
    assert classify([Segment(text=original)]).refused
    monkeypatch.setattr(site_trial, "is_paused", lambda _: False)
    monkeypatch.setattr(site_trial, "read_sites", AsyncMock(return_value=pages))
    check = AsyncMock(return_value={"sites": [
        dict(site=i, business=f"Kennel {i}", quote="", verdict="direct") for i in range(6)]})
    monkeypatch.setattr(site_trial, "_llm_json", check)
    text = "Check 6 public websites of US kennels for the phrase “print and bring”. Stop if fewer than 2 sites qualify."
    reply = asyncio.run(site_trial.run("v", text))
    check.assert_awaited_once()
    payload = check.await_args.args[1]
    assert not pii.scan(Segment(text=payload)) and not classify([Segment(text=payload)]).refused
    assert "private" not in payload and "Main Street" not in payload and "202-555" not in payload
    assert payload.count("Print and bring your form.") == 6 and payload.count("Boston") == 6
    assert reply["measured"] == {"events": 6, "phrase_matches": 6}
    assert [source["href"] for source in reply["citations"]] == [page["url"] for page in pages]
    assert json.dumps(pages) == original


def test_privacy_refusal_keeps_the_website_result_unknown(monkeypatch):
    from app.chat import site_trial
    from llm_gateway.boundary import BoundaryViolation
    from llm_gateway.errors import classify_provider_error

    blocked = BoundaryViolation("Protected content")
    error = classify_provider_error(blocked)
    error.__cause__ = blocked  # Same wrapping as chat.assistant._complete.
    review = AsyncMock(side_effect=error)
    monkeypatch.setattr(site_trial, "is_paused", lambda _: False)
    monkeypatch.setattr(site_trial, "read_sites", AsyncMock(return_value=[
        dict(url="https://kennel.example", title="Kennel", excerpt="Our information")]))
    monkeypatch.setattr(site_trial, "_llm_json", review)
    answer = asyncio.run(site_trial.run("v", REQUEST))
    review.assert_awaited_once()
    assert "privacy" in answer["body_md"].lower() and "unknown" in answer["body_md"].lower()
    assert "measured" not in answer and not answer.get("actions")
