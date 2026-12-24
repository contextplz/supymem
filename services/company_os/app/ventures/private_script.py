"""Write a private calculation once, check it, and reuse the same code without another model call."""

from __future__ import annotations

import asyncio
import html
import json
import re
from dataclasses import dataclass

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.api.model_apps import Example, Move, Plan, Source
from app.chat.link_context import SourceReply
from app.credits import metered
from app.credits.errors import CreditsUnavailable
from app.secrets.detect import looks_like_secret
from app.ventures import desktop
from app.ventures.lifecycle import is_paused
from desktop_runtime import private_program as runtime
from llm_gateway.errors import ProviderCallError

_CREATE = re.compile(
    r"^(?:(?:can|could|would) you )?(?:please )?(?:(?:write|build|create|make|generate) and "
    r"(?:run|test) (?:a |an )?(?:local |private )?(?:javascript |js )?(?:script|program)|"
    r"(?:use|run) (?:local )?code to)\b",
    re.I,
)
_CALCULATE = re.compile(r"^(?:(?:can|could|would) you )?(?:please )?(?:calculate|compute|sum|reconcile)\b", re.I)
_AGAIN = re.compile(
    r"(?:please )?(?:run|rerun) (?:my |the |this )?(?:last |latest |local )?script(?: again)?[.!:]?", re.I
)
_INSTRUCTIONS = """Return a reusable calculation for a private business tool.
Write only the body of function calculate(input). Input is a single string of text.
Return a nonempty plain text string or CSV. Use exact integer units for money and
validate the input. The function must work unchanged in Node and a browser.
No imports, I/O, browser APIs, globals, commands, console, timers or network.
Return two distinct small made-up examples with exact expected string results.
Include one edge case. Never hardcode answers or use the examples in the function.
When correcting a failed check, fix the function. The original tests are fixed.
The title should describe the result in a few words."""
_STYLE = """
body{font:16px/1.5 system-ui;color:#1c2634;max-width:720px;margin:6vh auto;padding:0 24px}
h1{font-size:1.5em}label{font-weight:600}textarea,output{box-sizing:border-box;display:block;width:100%;
font:15px/1.6 ui-monospace,monospace;border-radius:8px;padding:14px;white-space:pre-wrap;overflow-wrap:anywhere}
textarea{margin:6px 0 14px;border:1px solid #9aa8bf}button{font:inherit;cursor:pointer;padding:7px 18px;
border-radius:6px;background:#2051cf;color:white;border:0}button+button{color:#23499e;background:white}
output:not(:empty){margin-top:18px;background:#f1f5fa}p{font-size:14px;color:#566378}
"""


@dataclass(frozen=True)
class Request:
    task: str  # Empty only for a replay.
    data: str | None
    expected: str | None


def request(text: str) -> Request | None:
    from app.chat.local_desktop import _PRIVATE_ONLY
    from app.chat.product_build_request import local_build_deferred, named_coding_tools, needs_project_files

    parts = re.split(r"\n[ \t]*Input:[ \t]*", text.strip(), maxsplit=1, flags=re.I)
    task = _PRIVATE_ONLY.sub("", parts[0].strip())
    if _AGAIN.fullmatch(task):
        task = ""
    elif not (_CREATE.match(task) or (len(parts) == 2 and _CALCULATE.match(task))):
        return None
    elif (
        local_build_deferred(task)
        or named_coding_tools(task)
        or needs_project_files(task)
        or re.search(
            r"\b(?:python|bash|shell|terminal|npm|install|deploy|publish|send|upload|download|delete)\b|https?://",
            task,
            re.I,
        )
    ):
        return None
    if len(parts) == 1:
        return Request(task, None, None)
    data, *expected = re.split(r"\n[ \t]*Expected(?: result)?:[ \t]*", parts[1], maxsplit=1, flags=re.I)
    return Request(task, data.strip(), expected[0].strip() if expected else None)


class Program(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=80)
    javascript: str = Field(min_length=1, max_length=18000)
    examples: list[Example] = Field(min_length=2, max_length=2)

    def application(self) -> Source:
        first = self.examples[0]
        return Source(
            **self.model_dump(),
            html=f"""<h1>{html.escape(self.title)}</h1>
            <label for="data">Input</label><p>Replace the example with your own data. Runs on this device.</p>
            <textarea id="data" rows="6" spellcheck="false"></textarea>
            <button id="run">Run</button><button id="example">Use example</button>
            <output id="answer" aria-live="polite"></output>""",
            css=_STYLE,
            test=Plan(steps=[Move(action="click", index=1, value="")], expected=first.expected),
        )


def browser_script(source: Source) -> str:
    """Use the checked function unchanged in the private app and its download."""
    if not source.examples:
        raise ValueError("A local script needs an example")
    sample = json.dumps(source.examples[0].input).replace("<", "\\u003c")
    return (
        runtime.module(source.javascript).removeprefix("export default ")
        + """
const input=document.querySelector('#data'), result=document.querySelector('output');
const example="""
        + sample
        + """;
const toggle=document.querySelector('#example'), run=document.querySelector('#run');
function restore(){
  input.value=window.project.state?.input ?? example;
  result.textContent=window.project.state?.result ?? '';
}
function save(){
  if(!input.readOnly)window.project.save({input:input.value,result:result.textContent});
}
input.oninput=()=>{result.textContent='';save()};
run.onclick=()=>{
  try {
    const answer=calculate(input.value);
    if (typeof answer !== 'string' || !answer.trim() || answer.length > 16000) throw Error();
    result.textContent=answer;
  } catch {result.textContent='Check the input format and try again.'}
  save();
};
toggle.onclick=()=>{
  input.readOnly=!input.readOnly;
  toggle.textContent=input.readOnly?'Back to my data':'Use example';
  if(input.readOnly){input.value=example;run.onclick()}
  else restore();
};
restore();
"""
    )


async def _draft(venture: str, workspace: str, prompt: dict) -> Program:
    response = await metered.llm(
        [{"role": "system", "content": _INSTRUCTIONS}, {"role": "user", "content": json.dumps(prompt)}],
        workspace_id=workspace,
        venture_id=venture,
        purpose="build.model",
        response_schema=Program.model_json_schema(),
        max_tokens=5000,
    )
    try:
        code = Program.model_validate_json(response.choices[0].message.content)
    except (ValidationError, AttributeError, IndexError, TypeError):
        raise runtime.ProgramError("I couldn't read a complete script. Try one smaller calculation.") from None
    if looks_like_secret(code.model_dump_json()) or "</script" in code.javascript.lower():
        raise runtime.ProgramError(
            "I stopped before running this draft. Try a calculation with invented examples."
        )
    inputs = {item.input.strip() for item in code.examples}
    if "" in inputs or len(inputs) != 2 or any(not x.expected.strip() for x in code.examples):
        raise runtime.ProgramError(
            "I stopped because the draft lacked two distinct examples with expected results."
        )
    return code


async def execute(venture: str, work: Request) -> str:
    from app.api.model_apps import _example
    from app.chat.local_desktop import check_active

    if not runtime.available():
        return (
            "Use the Mac desktop app to run local code. You can still build a private browser app with your model."
        )
    context = desktop.build_context(venture)

    def active():
        check_active()
        if is_paused(venture) or desktop.build_context(venture) != context:
            raise runtime.ProgramError("I stopped because this venture paused or the idea changed.")

    async def run(program: Program, values: list[str]) -> list[str]:
        return await asyncio.to_thread(runtime.run, program.javascript, values, active=active)

    try:
        active()
        if not work.task:
            saved = desktop.chat_script(venture)
            source = Source.model_validate_json(saved) if saved else None
            if not source or not source.examples:
                return (
                    "I have no saved script in this chat for the current idea. Ask me to write and run one first."
                )
            program = Program(title=source.title, javascript=source.javascript, examples=source.examples)
        else:
            program = await _draft(venture, context[0], {"task": work.task})
        examples = program.examples
        corrected = False
        while True:
            try:
                results = await run(program, [item.input for item in examples])
            except runtime.ProgramError as exc:
                failure = str(exc)
            else:
                if any(looks_like_secret(value) for value in results):
                    return "I withheld a result that looks like a credential. Use sample data and try again."
                failure = next(
                    (
                        f"Expected {case.expected}, got {value[:160]}."
                        for case, value in zip(examples, results, strict=True)
                        if value != case.expected
                    ),
                    "",
                )
                if not failure:
                    break
            active()
            if corrected or not work.task:
                return "I stopped after the checks failed. I saved no new version." + _block(failure)
            fixed = await _draft(
                venture, context[0], {"task": work.task, "draft": program.model_dump(), "failure": failure}
            )
            program.javascript = fixed.javascript
            corrected = True

        active()
        proof = (
            "I fixed the first draft. " if corrected else ""
        ) + "I ran the script locally with Node. 2/2 model examples passed."
        if work.data is None:
            value = results[0]
            proof += " Here's the first example."
        else:
            (value,) = await run(program, [work.data])
        if looks_like_secret(value):
            return "I withheld a result that looks like a credential. Use sample data and try again."
        if work.expected is not None and work.expected != value:
            return (
                "**Mismatch.** I saved no new version. You expected"
                + _block(work.expected[:160])
                + "\n\nThe script returned"
                + _block(value[:3000])
            )
        if work.expected is not None:
            proof += " Your expected result matched."
        elif work.data is not None:
            proof += " I have no independent expected value for your input."
        if work.task:
            app = program.application()
            check = await _example(app, context[0], venture)
            active()
            desktop.save_browser_app(
                venture, app.title, app.model_dump_json(exclude_none=True), check=check, script=True
            )
            if not check["verified"]:
                proof += " I couldn't verify the separate browser preview."
            proof += " To reuse the code, say “Run my script again” and add a new Input line."
        if len(value) > 3000:
            proof += " Showing the first 3,000 characters. Open the app for the full calculation."
        return proof + _block(value[:3000])
    except runtime.ProgramError as exc:
        return str(exc)
    except CreditsUnavailable:
        return "I stopped. Check your model connection and spending limit in Settings."
    except ProviderCallError:
        return "I couldn't confirm a complete script from your model. I saved no new version. Check usage before retrying."
    except OSError:
        raise HTTPException(
            503, "I couldn't open the private code runner. Check free disk space and try again."
        ) from None


class Calculation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    javascript: str = Field(max_length=4000)
    input: str = Field(max_length=4000)
    answer: str = Field(max_length=1400)


_CALCULATION = """Decide whether this question needs arithmetic.
For arithmetic, write the body of a JavaScript function calculate(input) and give its input as a string.
Return a short, plain text string with the computed answer first, then the formula, units and assumptions.
Compute every result from the given figures. Use integer units for money. No imports, I/O, globals or network.
Leave answer empty. The Mac will run your code locally and display its return value directly.
If no calculation is appropriate or figures are missing, leave javascript and input empty.
Put your answer or a short clarification question in answer. Never invent missing inputs."""


async def calculate(venture: str, workspace: str, messages: list[dict], request_id: str | None) -> SourceReply | str:
    """Ask once for either code or prose. Only the Mac can supply the computed result."""
    from app.chat.assistant import _complete
    from app.chat.local_desktop import Blocked, check_active

    def active():
        check_active()
        if is_paused(venture) or desktop.workspace_id(venture) != workspace:
            raise Blocked("Stopped the calculation.")

    system = {**messages[0], "content": messages[0]["content"] + "\n\n" + _CALCULATION}
    failed = "I couldn't check that calculation on this Mac. Try giving me the figures and units in one question."
    try:
        active()
        draft = await _complete(
            [system, *messages[1:]], workspace_id=workspace, request_id=request_id,
            response_schema=Calculation.model_json_schema(), single_attempt=True,
        )
        active()
        if not draft or looks_like_secret(draft):
            return failed
        plan = Calculation.model_validate_json(draft)
        if not plan.javascript:
            return plan.answer if plan.answer and not plan.input else failed
        if plan.answer:
            return failed
        (value,) = await asyncio.to_thread(runtime.run, plan.javascript, [plan.input], active=active)
        active()
    except (ValidationError, runtime.ProgramError, OSError):
        return failed
    except Blocked:
        return "I stopped the calculation."
    if len(value) > 1400 or looks_like_secret(value):
        return failed
    # Preserve computed amounts only inside the literal output. A model's prose still
    # goes through normal checks for unsubstantiated claims about money.
    return SourceReply({
        "kind": "desktop_result",
        "body_md": "Calculated on this Mac" + _block(value),
        "actions": [],
        "citations": [],
    })


def can_calculate(venture: str, workspace: str | None, question: str) -> bool:
    """Offer local calculation only for a private question with figures supplied by the founder."""
    from app.chat.conversations import current_conversation
    from app.core.local_mode import is_sample_workspace

    if (
        not workspace
        or len(re.findall(r"\b\d[\d,.]*", question)) < 2
        or not re.search(
            r"\b(?:how many|how much|what (?:is|would)|calculate|compute|break[ -]?even)\b", question, re.I
        )
        or re.search(
            r"https?://|\b(?:search|online|tools?|code|scripts?|commands?|mental(?:ly)?|do not|don['’]t)\b",
            question,
            re.I,
        )
        or looks_like_secret(question)
    ):
        return False
    chat = current_conversation()
    return bool(
        chat
        and chat.visibility == "private"
        and chat.venture_id == venture
        and chat.workspace_id == workspace
        and not is_sample_workspace(workspace)
        and runtime.available()
        and not is_paused(venture)
    )


def _block(text: str) -> str:
    return "\n\n```text\n" + text.replace("```", "'''") + "\n```"
