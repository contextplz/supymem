"""A founder delegates one bounded question. Real local chat, queue and ledger, offline sources."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.company_os_harness import company_os_test_client
from tests.unit.test_local_mode import local_owner_app  # noqa: F401

FIXED = ("Check 6 public websites of accounting firms for evidence that customers upload invoices by hand. "
         "Stop if fewer than 2 sites qualify.")
GOAL = FIXED.replace("Check 6", "Assess 6 qualified businesses, screen up to 12")
SHORT = "Assess six qualified businesses, screen up to twelve."


@pytest.mark.usefixtures("local_owner_app")
def test_scope_must_be_explicit():
    from app.chat import site_trial
    from app.intake.smart import first_test_requested, website_test_metric

    assert website_test_metric(GOAL) == "signal_matches"
    sample = "Draft an outreach email for Firm 1 from the saved website check."
    assert site_trial.draft_requested(sample)
    for other in ('“' + sample + '”', 'Please do not ' + sample, 'Explain ' + sample,
                  'From our website check, never draft an outreach email.', sample + ' Send to me@other.test.'):
        assert not site_trial.draft_requested(other)
    assert site_trial.requested("v", GOAL) == GOAL
    assert first_test_requested("Run the first test. " + GOAL, selected_test=GOAL)
    assert not first_test_requested("Run the first test. " + GOAL, selected_test=FIXED)
    assert not first_test_requested("Run the first test. " + GOAL + " Wait for me.")
    assert first_test_requested("Run the first test. " + SHORT, selected_test=GOAL)
    assert not first_test_requested("Run the first test. " + SHORT, selected_test=FIXED)
    assert not first_test_requested("Run the first test.\nContext: Example. " + SHORT, selected_test=GOAL)
    assert not first_test_requested("Run the first test. " + SHORT.replace("twelve", "five"), selected_test=FIXED)
    assert not first_test_requested("Run the first test. " + SHORT + " Wait for approval.", selected_test=GOAL)
    for text in (f"“{GOAL}”", "Don't " + GOAL, GOAL + " Wait.", GOAL.replace("12", "21"),
                 GOAL.replace("12", "5"), GOAL.replace("2 sites", "7 sites"),
                 GOAL.replace("by hand", "by hand and build a demo")):
        assert site_trial.requested("v", text) is None


@pytest.fixture
def founder(local_owner_app, monkeypatch):  # noqa: F811
    from app.chat import site_trial
    from app.core.local_secrets import update_settings
    from app.core.providers_local import save_settings
    from app.db.supymem_models import IdeaRevision, IdeaSession
    from app.research import local_providers
    from app.signals.research import ScrapedText
    from app.state import db
    from core.clock import utcnow

    save_settings(provider="openai_compatible", base_url="http://127.0.0.1:11434/v1",
                  models={"chat": "local-chat"}, api_key="")
    update_settings("capabilities", {"run_for_me_experiments": True, "background_work": True}, {})
    urls = [f"https://firm{i}.example" for i in range(20)]
    facts = SimpleNamespace(urls=urls, reads=[], assessments=[], verdicts={}, company={}, failures=set(),
                            strategy="continue")
    hits = [{"url": url} for url in [urls[0], "https://www.firm0.example", *urls[1:]]]
    facts.search = AsyncMock(return_value=hits)
    monkeypatch.setattr(local_providers, "local_search", facts.search)

    async def fetch(url, **_):
        i = urls.index(url)
        facts.reads.append(i)
        if hook := getattr(facts, "on_read", None):
            hook(i)
        if i in facts.failures:
            raise TimeoutError
        return ScrapedText(f"<title>Firm {facts.company.get(i, i)}</title>"
                           "<p>Upload your invoices by hand.</p>", metadata={}, usage={})

    async def assess(system, user, venture_id, **_):
        sites = json.loads(user)["sites"]
        ids = [urls.index("https://" + site["domain"]) for site in sites]
        facts.assessments.append(ids)
        return {"sites": [dict(site=index, business=f"Firm {facts.company.get(i, i)}",
                               quote="Upload your invoices by hand.", verdict=facts.verdicts.get(i, "direct"))
                          for index, i in enumerate(ids)],
                **({"next_step": facts.strategy} if "progress" in json.loads(user) else {})}

    monkeypatch.setattr(local_providers, "fetch_page", fetch)
    monkeypatch.setattr(site_trial, "_llm_json", assess)
    with company_os_test_client(local_owner_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        venture = client.post("/ventures", json={"raw_idea": "Invoice automation for accounting firms", "start": False}).json()
        facts.vid = vid = venture["id"]
        path = f"/ventures/{vid}/chat"
        facts.thread = client.post(path + "/conversations", json={"idempotency_key": "research"}).json()["id"]
        now = utcnow()
        common = dict(workspace_id=venture["workspace_id"], venture_id=vid, created_at=now)
        with db()() as session:
            session.add(IdeaSession(id="first", case="know", state="confirmed", current_revision_id="a",
                                    confirmed_revision_id="a", updated_at=now, **common))
            session.flush()
            session.add(IdeaRevision(id="a", session_id="first", rev=1, source="agent", summary="Offer",
                structured=json.dumps({"customer": "accounting firms", "_selected_test": FIXED,
                    "problem": "Buyers pay duplicate supplier invoices.", "offer": "Catch duplicate invoices.",
                    "pricing_hypothesis": "Confidential price estimate", "constraints": "Unrelated founder notes"}), **common))
            session.commit()

        def say(message):
            response = client.post(path, json={"message": message, "conversation_id": facts.thread})
            assert response.status_code == 200, response.text
            return response.json()

        facts.say = say

        def history(**params):
            return client.get(path, params=params).json()["items"]

        def stop(job_id):
            return client.post(path + "/stop", json={"conversation_id": facts.thread, "job_ids": [job_id]})

        facts.history = history
        facts.stop = stop
        yield facts


def run_worker(kind="research.sample"):
    from app.core.jobs import lease
    from app.db.models import Job
    from app.state import db
    from app.worker import handlers, main

    handlers.install_default_handlers()
    with db()() as session:
        job, = lease(session, "sample-worker", kinds=[kind], n=1)
        session.commit()
    asyncio.run(main._run_one(db(), job, set()))
    with db()() as session:
        saved = session.get(Job, job.id)
        assert saved.status == "succeeded", saved.last_error


def result(founder):
    from app.db.models import Venture
    from app.db.supymem_models import Experiment
    from app.state import db
    from app.ventures.market_plan import current

    with db()() as session:
        row, = session.query(Experiment).filter_by(venture_id=founder.vid, state="concluded").order_by(Experiment.ended_at.desc()).limit(1)
        plan = current(session, session.get(Venture, founder.vid))
        saved = json.loads(row.context)["result"]
    messages = founder.history(conversation_id=founder.thread)
    assert saved["insight"] in messages[-1]["body_md"]
    assert not any(saved["insight"] in message["body_md"] for message in founder.history())
    assert saved["outcome"] == "inconclusive"
    assert "demand" in plan["why"]
    return saved, plan


def test_fixed_limit_includes_failed_reads_and_only_explicit_scope_extends_it(founder):
    founder.failures.add(2)
    founder.verdicts[4] = "unqualified"
    reply = founder.say(FIXED)
    assert "4 of 6 assessed" in reply["body_md"]
    assert "Assess 6 qualified businesses" in reply["body_md"]
    assert founder.reads == list(range(6))
    assert "4 of 6 assessed" in founder.say("Run the first test.")["body_md"]
    assert "12" in founder.say(SHORT)["body_md"]
    run_worker()
    assert founder.reads == list(range(8))
    saved, plan = result(founder)
    assert saved["measured"]["events"] == 6
    assert saved["measured"]["screened"] == 8
    assert len(saved["sources"]) == 7
    assert len(plan["evidence"]) == 1
    assert "6 of 6 assessed" in founder.say("Run the first test.")["body_md"]
    assert founder.reads == list(range(8))


def test_private_draft_uses_only_the_named_match_from_the_current_check(founder, monkeypatch):
    from app.chat import assistant, experiments, site_trial
    from app.db.models import GtmContact
    from app.state import db

    founder.verdicts[1] = "absent"
    founder.say(GOAL)
    run_worker()
    saved, _ = result(founder)
    assert saved["measured"]["signal_matches"] == 5
    finished = founder.history(conversation_id=founder.thread)[-1]
    action, = [a for a in finished["actions"] if a["label"] == "Draft a question"]
    assert action["action"] == "chat.reply" and "firm0.example" in action["text"]
    # Only ask the model for the words we don't already have. The exact quote, link and
    # signature are inserted locally, even if the provider didn't echo a single word of them.
    monkeypatch.setattr(site_trial, "_llm_json", experiments._llm_json)
    draft = {"subject": "Invoice uploads", "question": "Who checks invoices after a customer uploads them?"}
    model = AsyncMock(return_value=json.dumps(draft))
    monkeypatch.setattr(assistant, "_complete", model)
    request = ("Using only the saved website check, write a private outreach draft here for Firm 2. "
               "Quote the exact wording we observed and cite the source. Ask who checks invoices. "
               "Keep the pitch under 70 words. Do not send or contact anyone.")
    reply = founder.say(request)
    assert reply["body_md"].count("Upload your invoices by hand.") == 1
    assert "Subject: Invoice uploads" in reply["body_md"]
    assert len(reply["body_md"].split("```text")[1].split("```")[0].split()) < 70
    assert "Who checks invoices" in reply["body_md"] and "Nothing was sent" in reply["body_md"]
    assert reply["citations"] == [{"href": founder.urls[2], "label": "firm2.example"}]
    model.assert_awaited_once()
    supplied = str(model.await_args)
    assert "Buyers pay duplicate supplier invoices." in supplied and "Catch duplicate invoices." in supplied
    assert "Confidential price estimate" not in supplied and "Unrelated founder notes" not in supplied
    assert "Upload your invoices by hand." in supplied and "firm2.example" in supplied
    assert "firm0.example" not in supplied and "Sign as" not in supplied
    assert not any(m.get("next_moves") for m in founder.history(conversation_id=founder.thread))
    missing = founder.say(request.replace("Firm 2", "Firm 1"))
    assert "no verified match" in missing["body_md"].lower()
    assert "Upload your invoices by hand." not in missing["body_md"]
    model.assert_awaited_once()
    too_short = founder.say(request.replace("under 70", "under 4"))
    assert "word limit" in too_short["body_md"].lower()
    model.assert_awaited_once()
    for question in ("We have 500 paying users. Are you interested?", "Please email us at team@other.test?",
                     "Upload your invoices by hand. Who checks them?", "Not a question.", "Can you " + "try " * 70 + "?"):
        model.return_value = json.dumps({**draft, "question": question})
        rejected = founder.say(request)
        assert "Nothing was sent" in rejected["body_md"] and "Subject:" not in rejected["body_md"]
        assert not rejected.get("citations")
    assert model.await_count == 6
    async def revoke(*args, **kwargs):
        from app.core.local_secrets import update_settings
        update_settings("capabilities", {"content": False}, {})
        return json.dumps(draft)

    model.side_effect = revoke
    paused = founder.say(request)
    assert "Subject:" not in paused["body_md"] and not paused.get("citations")
    model.side_effect = None
    assert founder.reads == list(range(6))
    with db()() as session:
        assert not session.query(GtmContact).count()


def test_revocation_during_a_fixed_pair_prevents_further_reads_and_model_calls(founder):
    from app.core.local_secrets import update_settings

    def revoke(i):
        if i == 0:
            update_settings("capabilities", {"research": False}, {})

    founder.on_read = revoke
    founder.say(FIXED)
    assert founder.reads == [0, 1]  # already dispatched together
    assert not founder.assessments


def test_lost_workspace_authority_stops_a_queued_goal_before_search(founder):
    from app.db.models import Venture, Workspace
    from app.state import db

    founder.say(GOAL)
    with db()() as session:
        workspace = session.get(Workspace, session.get(Venture, founder.vid).workspace_id)
        workspace.settings_json = json.dumps({**json.loads(workspace.settings_json or "{}"), "blocked": True})
        session.commit()
    run_worker()
    founder.search.assert_not_awaited()
    assert not founder.reads and not founder.assessments


def test_replaces_only_missing_businesses_and_reopening_never_repeats_a_read(founder):
    founder.company[6] = 0
    founder.verdicts.update({3: "location_unknown", 4: "third_party", 5: "absent"})
    started = founder.say(GOAL)
    assert "12" in started["body_md"]
    goal_id = started["site_goal_id"]
    assert goal_id.startswith("exp_") and not started.get("citations")
    assert founder.say(GOAL)["site_goal_id"] == goal_id
    run_worker()
    saved, plan = result(founder)
    messages = founder.history(conversation_id=founder.thread)
    checks = [m for m in messages if m.get("site_goal_id") == goal_id]
    assert [m["kind"] for m in checks] == ["experiment_running", "experiment_running", "experiment_result"]
    assert not any(m.get("next_moves") for m in messages)
    assert checks[-1]["citations"] == saved["sources"]
    assert all("site_goal_id" not in source for source in saved["sources"])
    assert founder.reads == list(range(9))
    assert founder.assessments == [list(range(6)), [6, 7], [8]]
    assert saved["measured"] == {"events": 6, "signal_matches": 5, "screened": 9, "screen_limit": 12}
    assert "Duplicate business" in saved["insight"]
    assert "interview" in plan["next"]
    replay = founder.say(GOAL)
    assert replay["site_goal_id"] == goal_id
    assert "6 of 6 assessed" in replay["body_md"]
    assert founder.reads == list(range(9))
    founder.search.assert_awaited_once()
    assert "invoices" not in founder.search.await_args.args[0]


@pytest.mark.parametrize("case", ["exhausted", "impossible", "criteria"])
def test_stops_with_a_reason_and_no_unapproved_extra_reads(founder, case):
    if case == "exhausted":
        founder.verdicts.update({i: "unqualified" for i in range(1, 20)})
    elif case == "impossible":
        founder.verdicts.update({i: "absent" for i in range(5)})
        founder.verdicts[5] = "unqualified"
    else:
        founder.verdicts.update({i: "size_unknown" for i in range(1, 6)})
        founder.strategy = "clarify_audience"
    founder.say(GOAL)
    run_worker()
    saved, plan = result(founder)
    assert founder.reads == list(range(12 if case == "exhausted" else 6))
    if case == "impossible":
        assert "at most 1 of 6" in saved["insight"] and "Stop" in plan["plan"]
    elif case == "exhausted":
        assert "12" in plan["why"] and "limit" in saved["insight"]
    else:
        assert "size" in saved["insight"] and "criteria" in plan["next"]


def test_worker_reclaims_interrupted_batch_without_reading_or_assessing_a_site_twice(founder):
    from datetime import timedelta

    from app.db.models import Job, Venture
    from app.state import db
    from app.ventures.market_plan import current

    founder.verdicts.update({4: "unqualified", 5: "unqualified"})
    founder.say(GOAL)

    def interrupt(i):
        if i == 6:
            raise asyncio.CancelledError

    founder.on_read = interrupt
    with pytest.raises(asyncio.CancelledError):
        run_worker()
    with db()() as session:
        job = session.query(Job).filter_by(kind="research.sample").one()
        job.locked_at -= timedelta(minutes=3)
        session.commit()
        progress = current(session, session.get(Venture, founder.vid))
        assert "4 of 6" in progress["plan"] and "12" in progress["next"]
    assert "4 of 6" in founder.say(GOAL)["body_md"]
    run_worker()
    saved, _ = result(founder)
    assert founder.reads == list(range(9))
    assert founder.assessments == [list(range(6)), [7, 8]]
    assert saved["measured"]["events"] == 6
    assert saved["measured"]["screened"] == 9
    assert len(saved["sources"]) == 8
    founder.search.assert_awaited_once()


@pytest.mark.parametrize("reason", ["research", "run_for_me_experiments", "background_work", "paused", "spend"])
def test_rechecks_authority_before_each_read_and_review(founder, monkeypatch, reason):
    from app.core.local_secrets import update_settings

    def block(i):
        if i == 0:
            if reason == "paused":
                monkeypatch.setattr("app.chat.site_trial.is_paused", lambda _: True)
            elif reason == "spend":
                monkeypatch.setattr("app.research.site_goal.spend_available", lambda: False)
            else:
                update_settings("capabilities", {reason: False}, {})

    founder.on_read = block
    founder.say(GOAL)
    run_worker()
    assert founder.reads == [0] and not founder.assessments
    saved, _ = result(founder)
    assert saved["measured"]["screened"] == 1
    assert "No verified sample" in saved["insight"]


def test_idea_change_stops_the_check_and_keeps_old_evidence_out_of_the_new_plan(founder):
    from app.db.models import Venture
    from app.db.supymem_models import IdeaRevision, IdeaSession
    from app.state import db
    from app.ventures.market_plan import current
    from core.clock import utcnow

    def pivot(i):
        with db()() as session:
            idea = session.get(IdeaSession, "first")
            session.add(IdeaRevision(id="b", session_id=idea.id, rev=2, source="founder", summary="Change buyer",
                                     workspace_id=idea.workspace_id, venture_id=founder.vid, created_at=utcnow(),
                                     structured=json.dumps({"customer": "law firms"})))
            idea.current_revision_id = "b"
            session.commit()

    founder.on_read = pivot
    founder.say(GOAL)
    run_worker()
    assert founder.reads == [0] and not founder.assessments
    with db()() as session:
        assert not current(session, session.get(Venture, founder.vid))["evidence"]
    assert not any(m["kind"] == "experiment_result" for m in founder.history(conversation_id=founder.thread))


@pytest.mark.parametrize("cause", ["stop", "lost_worker"])
def test_terminal_job_never_leaves_the_ledger_running(founder, cause):
    from datetime import timedelta

    from app.core.jobs import lease, reclaim_stale
    from app.db.models import Job
    from app.db.supymem_models import Experiment
    from app.state import db

    assert "12" in founder.say(GOAL)["body_md"]
    with db()() as session:
        job_id = session.query(Job).filter_by(kind="research.sample").one().id
    if cause == "stop":
        response = founder.stop(job_id)
        assert response.status_code == 200, response.text
    else:
        with db()() as session:
            lease(session, "lost-worker", kinds=["research.sample"], n=1)
            job = session.get(Job, job_id)
            job.max_attempts = job.attempts
            job.locked_at -= timedelta(minutes=3)
            reclaim_stale(session)
            session.commit()
    with db()() as session:
        row = session.query(Experiment).filter_by(venture_id=founder.vid).one()
        assert row.state == "concluded" and row.outcome == "inconclusive"
        assert "stopped" in row.learnings
    assert "stopped" in founder.say(GOAL)["body_md"]
    assert not founder.reads and not founder.assessments
    founder.search.assert_not_awaited()


def test_corrupt_assessment_does_not_authorize_another_batch(founder):
    founder.strategy = "build_now"
    founder.say(GOAL)
    run_worker()
    saved, _ = result(founder)
    assert founder.reads == list(range(6))
    assert "No verified sample" in saved["insight"]
    assert "couldn't verify" in saved["insight"]


def test_short_goal_lets_charlie_choose_a_buyer_and_test_without_widening_the_scope(local_owner_app, monkeypatch):  # noqa: F811
    from app.db.models import Venture
    from app.intake import application
    from app.state import db
    from app.ventures.current_idea import current_revision, revision_fields

    choice = {"title": "LedgerLane", "customer": "accounting firms", "offer": "Invoice intake automation ($99)",
              "problem": "Manual invoice uploads", "signal": "customers upload invoices by hand"}
    response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(choice)))])
    recommend = AsyncMock(return_value=response)
    monkeypatch.setattr(application, "local_intake_completion", recommend)
    text = ("Choose a practical B2B software service I could sell on my own. Choose an offer and a price. "
            f"Run the first test. {SHORT} Do not contact anyone, publish, build or create accounts.")
    with company_os_test_client(local_owner_app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        offered = client.post("/entry/chat/preview", json={"text": text}).json()
        assert GOAL in offered["onboarding_question"]
        selection = text + "\nContext: Assumed: " + offered["onboarding_choices"][0]
        picked = client.post("/entry/chat/preview", json={"text": selection, "previous_proposal_id": offered["id"]}).json()
        created = client.post("/entry/chat/confirm", json={"proposal_id": picked["proposal"]["id"], "name": "LedgerLane"})
        assert created.status_code == 200, created.text
        run_worker("idea.clarify_turn")
        with db()() as session:
            venture = session.get(Venture, created.json()["venture_id"])
            fields = revision_fields(current_revision(venture, session))
            assert fields["_selected_test"] == GOAL and fields["_test_requested"] is True
            assert fields["customer"] == choice["customer"]
        recommend.assert_awaited_once()
