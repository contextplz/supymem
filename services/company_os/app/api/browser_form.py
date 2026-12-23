"""A founder-directed form in a disposable Chrome window. Never navigate or submit."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from app.secrets.detect import looks_like_secret

if TYPE_CHECKING:
    from playwright.async_api import JSHandle, Page

WINDOW_MINUTES = 30


def site_for(url: str) -> str:
    host = urlsplit(url).hostname or ""
    return "https://" + host.encode("idna").decode("ascii")


class Changed(Exception):
    """The reviewed controls cannot be verified anymore."""


# Keep references in their original document. Only empty public text controls
# qualify. Never return a browser address, existing value, account or page image.
_INSPECT = r"""({site, privatePattern}) => {
  const here = location.href;
  const sensitive = new RegExp(privatePattern, 'i');
  function accessible() {
    return location.origin === site && location.href === here && window === top &&
      !document.querySelector('input[type=password],input[autocomplete="one-time-code"]') &&
      !/(?:^|\/)(?:sign[-_]?in|log[-_]?in|auth|checkout|pay|billing|verify)(?:[./]|$)/i.test(location.pathname);
  }
  if (!accessible()) return null;
  function describe(el) {
    if (!el.isConnected || el.ownerDocument !== document || el.matches(':disabled,[readonly]') ||
        el.closest('[hidden],[inert],[aria-hidden=true]') || !el.getClientRects().length ||
        !el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) ||
        !['text','textarea'].includes(el.type) ||
        (el.autocomplete && !['off','on','organization'].includes(el.autocomplete))) return null;
    const ref = el.getAttribute('aria-labelledby');
    const label = ((ref && document.getElementById(ref)?.innerText) || el.getAttribute('aria-label') ||
      el.labels?.[0]?.innerText || el.placeholder || '').trim().replace(/\s+/g, ' ');
    const description = [label,el.name,el.id,el.placeholder,el.title].join(' ');
    if (!label || label.length > 240 || sensitive.test(description) ||
        /(?:@|https?:|personal|e.?mail|user.?name|phone|mobile|address|birth|full.?name|first.?name|last.?name|account|tax.?id|login|sign.?in|identity|card.?number|security.?code|recovery)/i.test(description)) return null;
    return {label, type:el.type, minLength:Math.max(0,el.minLength),
      max:el.maxLength < 0 ? 1500 : Math.min(1500,el.maxLength)};
  }
  const list = [];
  for (const el of document.querySelectorAll('input,textarea')) {
    const field = describe(el);
    if (field && !el.value) list.push({el,field});
    if (list.length === 32) break;
  }
  // The same label can refer to different people. Leave ambiguous fields alone.
  const entries = list.filter(({field}) => list.filter(e => e.field.label === field.label).length === 1);
  function matches(index, value) {
    const item = entries[index];
    return Boolean(item && accessible() &&
      JSON.stringify(describe(item.el)) === JSON.stringify(item.field) && item.el.value === value);
  }
  return {
    fields: entries.map(({field}, index) => ({...field, index})),
    matches,
    write(index, value) {
      if (!matches(index, '')) return false;
      const el = entries[index].el;
      const control = el.type === 'text' ? HTMLInputElement : HTMLTextAreaElement;
      Object.getOwnPropertyDescriptor(control.prototype, 'value').set.call(el, value);
      el.dispatchEvent(new Event('input', {bubbles:true}));
      if (!matches(index, value)) return false;
      el.dispatchEvent(new Event('change', {bubbles:true}));
      return matches(index, value) && el.validity.valid;
    }
  };
}"""


@dataclass
class BrowserForm:
    page: Page
    site: str
    facts: str
    handle: JSHandle | None = None
    fields: list[dict] = field(default_factory=list)
    indices: list[int] = field(default_factory=list)

    async def welcome(self, address: str):
        # The founder decides when to visit the site. No observations run during sign-in.
        await self.page.set_content(f"""<!doctype html><title>Supymem · Private sign-in</title>
<meta name="referrer" content="no-referrer">
<style>body{{max-width:32rem;margin:15vh auto;padding:2rem;font:18px/1.5 system-ui;color:#232323}}
a{{display:inline-block;padding:.6rem 1rem;border-radius:.6rem;background:#142e26;color:white}}</style>
<h1>Open your form</h1><p>Sign in here if needed. When the questions are visible,
return to Supymem to choose what Charlie can read.</p>
<a href="{escape(address, quote=True)}" rel="noreferrer">Continue to {escape(self.site)}</a>
<p>This window closes after {WINDOW_MINUTES} minutes and clears its sign-in. Save your work as you go.</p>""")

    async def inspect(self, private: re.Pattern[str]):
        self.fields, self.indices = [], []
        if self.handle is not None:
            await self.handle.dispose()
        self.handle = await self.page.evaluate_handle(_INSPECT, {"site": self.site, "privatePattern": private.pattern})
        data = await self.handle.evaluate("form => form?.fields ?? null")
        if data is None:
            raise Changed
        self.fields = [item for item in data if not private.search(item["label"]) and not looks_like_secret(item["label"])]

    async def verify(self, values: dict[int, str]):
        if not self.handle or not await self.handle.evaluate(
                "(form, pairs) => pairs.every(([i, value]) => form.matches(i, value))", list(values.items())):
            raise Changed

    async def fill(self, values: dict[int, str], active: Callable[[], None]) -> None:
        await self.verify(dict.fromkeys(values, ""))
        for index, value in values.items():
            active()
            if not self.handle or not await self.handle.evaluate(
                    "(form, pair) => form.write(...pair)", [index, value]):
                raise Changed
        # Some controlled components immediately re-render or reject input.
        await asyncio.sleep(0.3)
        active()
        await self.verify(values)
