"""Answer application questions inside a private chat using the form draft planner."""
import re

_REQUEST = re.compile(
    r"^(?:(?:can|could|would) you )?(?:please )?"
    r"(?:(?:draft|prepare|write|answer|fill(?: out| in)?) (?:answers? (?:for|to) )?"
    r"(?:(?:my|our|this|the|an?) )?(?:(?:yc|y combinator|accelerator|grant|startup) )?"
    r"(?:application(?: form| questions| answers)?|form (?:questions|answers)|form)|"
    r"(?:yc|y combinator) application(?: draft| questions| answers)?(?=[:\n]))"
    r"(?=[:.!?\n]|$| (?:for |from |using |with |questions?:))", re.I)
_PRACTICE = ["What does your company do?", "Who is your customer?", "What problem are you solving?",
             "How far along are you?", "How much revenue do you have?"]


_FILL_PRACTICE = re.compile(
    r"^(?:(?:can|could|would) you )?(?:please )?fill(?: out| in)? (?:the |a |my |our )?"
    r"(?:local )?(?:(?:yc|y combinator|founder) practice|practice(?: (?:yc|y combinator|founder))?) "
    r"(?:application(?: form)?|form)\b", re.I)


_VISIBLE_FORM = re.compile(
    r"^(?:(?:can|could|would) you )?(?:please )?fill(?: out| in)? "
    r"(?:(?:the|this|my|our|a) )?(?:(?P<original>original )|private copy of (?:the |this )?)?"
    r"(?:(?:yc|y combinator|accelerator|grant|startup) )?(?:application(?: form)?|form)"
    r"(?: (?:at|from) (?P<url>https?://\S+)| in chrome\b)", re.I)


async def practice_request(request, venture_id, text):
    """Use a browser only for an explicit practice form, public URL or Chrome request."""
    practice = _FILL_PRACTICE.match(text.strip())
    match = practice or _VISIBLE_FORM.match(text.strip())
    if not match:
        return None
    from llm_gateway.sole import workspace_llm_context
    from app.api import browser_draft
    from app.chat.conversations import resolve
    from app.chat.local_desktop import Blocked, check_active
    from app.chat.store import append_message
    from app.core.local_mode import is_sample_workspace
    from app.core.providers_local import _local_api
    from app.secrets.detect import looks_like_secret
    from app.ventures.lifecycle import is_paused

    _local_api(request)
    chat = resolve(venture_id)

    def reply(body, actions=None):
        return append_message(venture_id, role="assistant", body_md=body, actions=actions, conversation_id=chat.id)

    if chat.visibility != "private" or not chat.workspace_id or is_sample_workspace(chat.workspace_id):
        return reply("Use a private chat in your own venture to draft a form.")
    if looks_like_secret(text):
        return reply("Use only public facts. Keep credentials out of chat.")
    if is_paused(venture_id):
        return reply("Open an active venture to draft a form.")
    append_message(venture_id, role="user", body_md=text, conversation_id=chat.id)
    rest = text.strip()[match.end():]
    if re.search(r"\b(?:do not|don['’]t|never|without) (?:use|open|launch|start|fill) (?:a |the )?(?:browser|chrome|form)\b|\bchat only\b", rest, re.I):
        return reply("I left Chrome closed. Ask me to draft application answers here in chat.")
    url = ""
    questions = []
    on_site = False
    if practice:
        details = re.search(r"\bfacts?(?: only)?[.:]|(?=\bcompany(?: name)?:)", rest, re.I)
        facts = rest[details.end():].strip() if details else ""
        if not facts and (details or rest.strip(" .?!")):
            return reply("Which company details should I use? Try “Fill the practice application. Facts: …”")
    else:
        url = (match["url"] or "").rstrip(".,")
        on_site = bool(match["original"])
        facts, questions = _inputs(rest.lstrip(" .:\n"))
        if on_site and (not url or questions or not facts):
            return reply("Give me the public form address and the facts to use. "
                         "For example, “Fill the original form at https://example.org/apply. Facts: …”")
        if not url and not questions:
            return reply("What public questions should I use? Add “Questions:” and “Facts:” after your request.")
    try:
        check_active()
        with workspace_llm_context(chat.workspace_id):
            body, sign_in = await browser_draft.draft_from_chat(
                venture_id, facts or _confirmed_facts(chat), url=url, questions=questions, on_site=on_site)
        return reply(body, [{"label": "Open original form privately", "href": url, "style": "primary"}]
                     if sign_in and url else None)
    except Blocked as exc:
        return reply(str(exc))


def _confirmed_facts(chat):
    from app.db.models import Venture
    from app.db.supymem_models import IdeaSession
    from app.state import db
    from app.ventures.current_idea import current_revision

    with db()() as session:
        venture = session.get(Venture, chat.venture_id)
        if not venture or venture.archived_at or venture.workspace_id != chat.workspace_id:
            return ""
        revision = current_revision(venture, session)
        idea = session.get(IdeaSession, revision.session_id) if revision else None
        if not idea or idea.state != "confirmed" or idea.confirmed_revision_id != revision.id:
            return ""
        return f"Company: {venture.name}\n{revision.summary or ''}".strip()


def _inputs(text):
    # Keep facts separate from the questions. A question is never evidence.
    facts, questions = [], []
    target = questions
    for line in text.splitlines():
        line = line.strip()
        label = re.match(r"^(?:(?:approved|public|company) )?(facts?|questions?)\s*:\s*", line, re.I)
        if label:
            target = facts if label[1].lower().startswith("fact") else questions
            line = line[label.end():].strip()
        if not line:
            continue
        if target is facts:
            facts.append(line)
        else:
            for part in re.split(r"(?<=\?)\s+", line):
                questions.append(re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", part))
    return "\n".join(facts), questions


async def maybe_draft(venture_id, text):
    text = text.strip()
    match = _REQUEST.match(text)
    if not match:
        return None
    from pydantic import ValidationError
    from app.api import browser_draft as form
    from app.chat.conversations import resolve
    from app.chat.store import append_message
    from app.core.local_mode import is_sample_workspace

    chat = resolve(venture_id)

    def reply(body):
        return append_message(venture_id, role="assistant", body_md=body, conversation_id=chat.id)

    if chat.visibility != "private" or not chat.workspace_id or is_sample_workspace(chat.workspace_id):
        return reply("I can draft application answers in a private chat for your own venture.")
    append_message(venture_id, role="user", body_md=text, conversation_id=chat.id)
    rest = text[match.end():]
    if rest.startswith(" "):
        heading = re.search(r"\b(?:facts?|questions?)\s*:", rest.splitlines()[0], re.I)
        rest = rest[heading.start():] if heading else re.sub(r"^ [^:\n]*", "", rest)
    facts, questions = _inputs(rest.lstrip(".!? :\n"))
    practice = not questions and bool(re.search(r"\b(?:yc|y combinator)\b", text.splitlines()[0], re.I))
    if practice:
        questions = _PRACTICE
    if not questions or any(re.search(r"https?://", line, re.I) for line in [text.splitlines()[0], *questions]):
        return reply("Paste the public questions here after “Draft application answers:” with one per line. I’ll write a private draft without opening or submitting the form.")
    facts = facts or _confirmed_facts(chat)
    if len(facts) < 8:
        return reply("What company details can I use? Try this format.\n\nDraft application answers:\nFacts: …\nQuestions: …")
    try:
        form._validate(form.Request(facts=facts, questions=questions))
    except form.DraftError as exc:
        return reply(str(exc))
    except ValidationError:
        return reply("Use up to 32 questions, 240 characters per question and 4,000 characters of approved facts.")
    fields = [dict(index=i, label=q, type="textarea", max=1500) for i, q in enumerate(questions)]
    try:
        plan = await form._plan(chat.workspace_id, venture_id, facts, fields)
    except form.DraftError as exc:
        return reply(str(exc))
    except Exception as exc:
        from app.chat.recovery import founder_failure
        failed = founder_failure(exc, venture_id, "your application draft", {"action": "chat.reply", "text": text},
                                 safety="Nothing was submitted.")
        return append_message(venture_id, role="assistant", body_md=failed["body_md"], kind=failed["kind"],
                              actions=failed.get("actions"), conversation_id=chat.id)
    answers = form._accepted(plan, fields, facts)
    title = "YC-style practice questions" if practice else "Private application draft"
    lines = [f"**{title}** · Nothing submitted."]
    for i, question in enumerate(questions):
        answer = answers.get(i)
        lines.append(f"**{i + 1}. {question}**\n\n" + (answer[0] if answer else "Needs your input."))
    return reply("\n\n".join(lines))
