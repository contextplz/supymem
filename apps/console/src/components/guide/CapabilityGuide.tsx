"use client";

import Link from "@/components/chat/ChatLink";
import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { AppShell } from "@/components/layout/AppShell";
import { NAV_ICONS, type NavIconId } from "@/components/layout/NavIcons";
import { GUIDE_TOPICS, GUIDE_STAGES, guideContent, guideBlockedMessage, filterGuideCapabilities, guideDestinationHref, type GuideCapability, type GuidePrompt, type GuideStage, type GuideTopic } from "@/lib/capabilityGuide";
import { prefillChat } from "@/lib/chatPrefill";
import { useFeatureVisibility, useLocalMode } from "@/components/layout/LocalModeBoundary";
import { api } from "@/lib/client";
import { capabilityView, type Capability } from "@/app/settings/local/capabilities/capabilities";
import styles from "./CapabilityGuide.module.css";

type CapabilityRead = { state: "loading" | "failed" } | { state: "ready"; items: Capability[] };

const TOPIC_ICONS: Record<GuideTopic, NavIconId> = {
  "All topics": "ventures", "Start & shape": "idea", Research: "research", Website: "website",
  Customers: "market", "Work & memory": "work", "Account & tools": "connections", "Coming next": "now",
};

const STAGE_HINTS: Record<GuideStage, { title: string; text: string }> = {
  "Any stage": { title: "Start where you are.", text: "You do not need a perfect brief. Tell Charlie what you have, what you want and what feels uncertain." },
  Exploring: { title: "An interest is a good beginning.", text: "Describe a problem you care about. Ask for help shaping it, then choose an idea to explore before committing." },
  "An idea": { title: "Make the idea concrete.", text: "Clarify the problem and audience, review the research, then choose a landing page or customer conversations." },
  "A prototype": { title: "Bring the progress you have made.", text: "Describe what works, what is unfinished and what you want to learn. Add your existing resources when reviewing a plan." },
  "A live landing page": { title: "Give the website a purpose.", text: "Share its address in the conversation. Focus on the offer, customer drafts and a small experiment. Ask for a new landing page only if you need one." },
  Customers: { title: "Use what your customers are telling you.", text: "Bring feedback, replies and experiment results into the venture. Ask Charlie to help choose one useful change to test next." },
};

const IMAGE_ALT: Record<NonNullable<GuideCapability["image"]>, string> = {
  idea: "A hand sketching an early idea on paper, with a lightbulb forming",
  research: "Open books, charts and a magnifying glass for researching an idea",
  page: "A simple web page taking shape on a laptop screen",
  customers: "Friendly conversations between a founder and potential customers",
  mac: "A Mac laptop carrying out a short browser task",
  credits: "Coins and an account card representing your account",
};

function PromptAction({ item, ventureId, children, className }: { item: GuidePrompt; ventureId?: string; children?: ReactNode; className?: string }) {
  return ventureId
    ? <button type="button" className={className || styles.promptAction} onClick={() => prefillChat(item.prompt)} data-usage-control="guide_start" data-guide-prompt={item.id}>{children || item.prompt}</button>
    : <Link className={className || styles.promptAction} href={`${guideDestinationHref("new")}?guide_prompt=${encodeURIComponent(item.id)}`} data-usage-control="guide_start" data-guide-prompt={item.id}>{children || item.prompt}</Link>;
}

const SITUATIONS = [
  { name: "I have an idea", id: "experiments", title: "Is this worth building?",
    answer: "I can design a small test for the assumption that could sink your idea. We’ll pick a result that would change your mind.",
    example: "Would controllers pay for an invoice audit?", result: "Ask five controllers to replay a bill. Count how many agree to a paid trial." },
  { name: "I need customers", id: "customers", title: "Who should I talk to first?",
    answer: "I can look for companies that fit your audience, show you why they fit and find a public way to reach them. I won’t contact them during research.",
    example: "Find US contractors that install switchgear.", result: "Baker Electric lists switchgear upgrades. Ask how they check a supplier’s invoice." },
  { name: "I have results", id: "pilot", title: "Should I keep going?",
    answer: "I can compare your results with your original target and prepare the next test. Start a review, then choose Add pilot result in that chat.",
    example: "We found $120 in errors across 50 bills.", result: "Hold the $450 offer. The test fell $330 short. Keep unresolved charges separate." },
  { name: "I’m stepping away", id: "routines", title: "What can run overnight?",
    answer: "I can check for new evidence each morning and prepare a private draft. Keep Supymem open and your computer awake. I’ll skip an unchanged review.",
    example: "Check our progress every morning.", result: "When new evidence arrives, I’ll compare it with the last review and prepare your next step." },
] as const;

function ExampleDrawing({ example }: { example: typeof SITUATIONS[number]["id"] }) {
  return <svg viewBox="0 0 280 102" width="280" height="102" role="img" aria-label={{
    experiments: "A hypothesis becomes a test with five interview slots",
    customers: "One matching company selected from three candidates",
    pilot: "The test reached 120 dollars of a 450 dollar target",
    routines: "New evidence becomes a draft at the morning review",
  }[example]} fill="none" stroke="#263c38" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    {example === "experiments" && <>
      <g transform="rotate(-9 69 49)"><rect x="38" y="14" width="61" height="76" rx="6" fill="#fffdf8"/>
        <path d="M58 43a11 11 0 1 1 17 9q-5 4-5 9" strokeWidth="4"/><circle cx="70" cy="71" r="2" fill="currentColor"/></g>
      <path d="M111 51q13-10 27 0m-5-9 6 9-10 2"/>
      <rect x="155" y="22" width="98" height="61" rx="8" fill="#fffdf8"/>
      <path d="M168 37h53m-53 9h34"/>{[0,1,2,3,4].map(i => <circle key={i} cx={170+i*17} cy="64" r="6" fill="#f6c679"/>)}
    </>}
    {example === "customers" && <>
      {[33,107,181].map((x,i) => <g key={x} transform={`translate(${x} 27)`}>
        <path d="M3 18v39h53V18M0 18l7-16h45l7 16Z" fill={i===1?"#f6c679":"#fffdf8"}/>
        <path d="M12 57V33h12v24m9-24h14v12H33ZM15 4l-4 13m15-13-1 13M37 4l1 13M46 4l4 13"/></g>)}
      <circle cx="137" cy="49" r="41" strokeWidth="4"/><path d="m168 77 22 18" strokeWidth="8"/>
      <circle cx="167" cy="20" r="13" fill="#246b57"/><path d="m161 20 4 4 8-8" stroke="white" strokeWidth="3"/>
    </>}
    {example === "pilot" && <>
      <rect x="19" y="39" width="242" height="23" rx="5" fill="#fffdf8"/>
      <rect x="19" y="39" width={242*120/450} height="23" rx="5" fill="#f6c679"/>
      <path d="M261 29v43M84 28v9"/>
      <g stroke="none" fill="#263c38" fontSize="15" fontWeight="600">
        <text x="20" y="22">$120 found</text><text x="261" y="91" textAnchor="end">$450 target</text>
      </g>
    </>}
    {example === "routines" && <>
      <path d="M24 74h106M43 84h69M76 15v13M32 34l10 10m76-10-10 10M20 58h13m86 0h13"/>
      <path d="M44 74a32 32 0 0 1 64 0Z" fill="#f6c679"/>
      <g transform="rotate(7 204 51)"><rect x="170" y="13" width="69" height="78" rx="7" fill="#fffdf8"/>
      <path d="M184 33h40m-40 11h40m-40 11h20m-4 16 6 6 14-15" /></g>
    </>}
  </svg>;
}

function DesktopGuideStart({ ventureId, capabilities }: { ventureId?: string; capabilities: CapabilityRead }) {
  const [choice, setChoice] = useState<string>("experiments");
  const example = SITUATIONS.find(item => item.id === choice) || SITUATIONS[0];
  const card = guideContent(true).capabilities.find(item => item.id === example.id);
  const privateChat = card?.requires?.includes("routines");
  const pending = card?.requires?.length && capabilities.state === "loading";
  const blocked = card?.requires?.length && (capabilities.state !== "ready" || guideBlockedMessage(card, capabilities.items));
  return <section className={styles.start} id="guide-begin" tabIndex={-1} aria-labelledby="guide-begin-title">
    <h1 id="guide-begin-title">How to use Supymem</h1>
    <div role="group" aria-label="Choose your situation" className={styles.choices}>
      {SITUATIONS.map(item => <button key={item.id} type="button" aria-pressed={example.id === item.id}
        onClick={() => setChoice(item.id)}>{item.name}</button>)}
    </div>
    <div className={styles.walkthrough}>
      <div className={styles.coach}>
        <div className={styles.speaker}><img src="/charlie/charlie-mark.png" alt="" width="42" height="42"/>Charlie</div>
        <div aria-live="polite"><h2>{example.title}</h2><p>{example.answer}</p></div>
        <div className={styles.tryIt}>
          {!ventureId ? <Link href="/new" className={styles.primary}>Start with an idea</Link>
            : pending ? <span role="status">Checking your setup…</span>
            : blocked ? <Link href="/settings/local/capabilities" className={styles.primary}>Check feature setup</Link>
            : card?.prompt && <button className={styles.primary} type="button" data-usage-control="guide_example"
                onClick={() => prefillChat(card.prompt!, privateChat)}>{privateChat ? "Try in private chat" : "Try in chat"} <span aria-hidden="true">↗</span></button>}
          {ventureId && !blocked && <small>{privateChat ? "Opens a new chat if needed. Edit before sending." : "Edit the draft before sending."}</small>}
        </div>
      </div>
      <figure className={styles.exampleArt}>
        <figcaption>Example · {example.id === "pilot" ? "Simulated result" : "Private preview"}</figcaption>
        <ExampleDrawing example={example.id}/>
        <strong>{example.example}</strong><p>{example.result}</p>
      </figure>
    </div>
  </section>;
}

export function CapabilityGuide({ ventureId }: { ventureId?: string }) {
  const local = useLocalMode();
  const visible = useFeatureVisibility();
  const content = guideContent(local);
  const [capabilities, setCapabilities] = useState<CapabilityRead>({ state: "loading" });
  const [capabilityAttempt, setCapabilityAttempt] = useState(0);
  const guideRef = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState("");
  const [topic, setTopic] = useState<GuideTopic>("All topics");
  const [stage, setStage] = useState<GuideStage>("Any stage");
  const [copyStatus, setCopyStatus] = useState<{ id: string; message: string } | null>(null);
  const matches = filterGuideCapabilities(query, topic, stage, local).filter(card => visible("guide", card.id));
  const current = matches.filter(card => !card.comingNext);
  const upcoming = matches.filter(card => card.comingNext);
  const hint = STAGE_HINTS[stage];

  useEffect(() => {
    if (!local) return;
    let cancelled = false;
    void api("/api/local/capabilities").then(result => {
      const data = result.data as { capabilities?: unknown[] } | undefined;
      const items = result.ok && Array.isArray(data?.capabilities) ? data.capabilities.map(capabilityView) : [];
      if (!cancelled) setCapabilities(items.length && items.every((item): item is Capability => item !== null)
        ? { state: "ready", items } : { state: "failed" });
    }).catch(() => { if (!cancelled) setCapabilities({ state: "failed" }); });
    return () => { cancelled = true; };
  }, [local, capabilityAttempt]);

  useEffect(() => {
    if (!guideRef.current || typeof IntersectionObserver === "undefined" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) if (entry.isIntersecting) {
        (entry.target as HTMLElement).dataset.guideReveal = "visible";
        observer.unobserve(entry.target);
      }
    }, { threshold: 0.08 });
    const elements = guideRef.current.querySelectorAll<HTMLElement>("[data-guide-reveal]");
    for (const element of elements) if (element.dataset.guideReveal !== "visible") {
      element.dataset.guideReveal = "pending";
      observer.observe(element);
    }
    return () => {
      observer.disconnect();
      for (const element of elements) element.dataset.guideReveal = "visible";
    };
  }, [query, topic, stage]);

  async function copyExample(card: GuideCapability) {
    if (!card.prompt || card.comingNext) return;
    try {
      await navigator.clipboard.writeText(card.prompt);
      setCopyStatus({ id: card.id, message: "Copied. Adapt it in your conversation." });
    } catch {
      setCopyStatus({ id: card.id, message: "Select the example text and copy it manually." });
    }
  }

  function resetFilters() { setQuery(""); setTopic("All topics"); setStage("Any stage"); }

  function jumpToSection(event: MouseEvent<HTMLAnchorElement>) {
    event.preventDefault();
    const container = guideRef.current?.closest<HTMLElement>(".workspace-body");
    const section = guideRef.current?.querySelector<HTMLElement>(event.currentTarget.hash);
    if (!container || !section) return;
    const margin = Number.parseFloat(window.getComputedStyle(section).scrollMarginTop) || 0;
    container.scrollTop += section.getBoundingClientRect().top - container.getBoundingClientRect().top - container.clientTop - margin;
    section.focus({ preventScroll: true });
  }

  return <div className={styles.guide} data-desktop={local} ref={guideRef}>
    <a className={styles.skipLink} href="#guide-explore" onClick={jumpToSection}>Skip to capabilities</a>
    {local ? <DesktopGuideStart ventureId={ventureId} capabilities={capabilities} /> : <header className={styles.hero}>
      <div className={styles.heroCopy}>
        <p className={styles.eyebrow}>YOUR SUPYMEM FIELD GUIDE</p>
        <h1>How to use Supymem</h1>
        <p className={styles.heroLead}>Your idea. Your first customers.<br />One conversation with Charlie.</p>
        <p className={styles.heroText}>Supymem helps you learn what customers need, make a landing page and prepare outreach. Tell Charlie what you have. Review the work in chat, approve what should happen next and learn from the results.</p>
        <div className={styles.heroActions}>
          <Link className={styles.primary} href={ventureId ? guideDestinationHref("overview", ventureId) : "/new"} data-usage-control="guide_start">{ventureId ? "Return to your venture" : "Start with an idea"}<span aria-hidden="true">↗</span></Link>
          <a className={styles.textLink} href="#guide-begin" onClick={jumpToSection}>Start in three steps <span aria-hidden="true">↓</span></a>
        </div>
      </div>
      <div className={styles.heroArt}><img className={styles.heroImg} src="/guide/hero.webp" width={1200} height={800} alt="A founder and a helper sketching an idea together at a table" loading="eager" fetchPriority="high" decoding="async" onError={event => { event.currentTarget.style.display = "none"; }} /><div className={styles.charlieIntro}><img src="/charlie/charlie-mark.png" width={64} height={64} alt="Charlie, your Supymem companion" onError={event => { event.currentTarget.style.display = "none"; }} /><p><strong>Meet Charlie</strong><br />You bring the context. Charlie helps with the next move.</p></div></div>
    </header>}

    <nav className={styles.sectionNav} aria-label="Guide sections">
      <a href="#guide-begin" onClick={jumpToSection}>Start here</a>{!local && <a href="#guide-use-cases" onClick={jumpToSection}>Use cases</a>}<a href="#guide-explore" onClick={jumpToSection}>{local ? "Explore your next step" : "Everything Supymem can do"}</a>{!local && <a href="#guide-tips" onClick={jumpToSection}>Power user tips</a>}<a href="#guide-faq" onClick={jumpToSection}>FAQs</a>
    </nav>

    {!local && <section id="guide-begin" className={styles.lessonSection} aria-labelledby="guide-begin-title" tabIndex={-1}>
      <div className={styles.sectionHead}><div><p className={styles.eyebrow}>NO PERFECT BRIEF REQUIRED</p><h2 id="guide-begin-title">Start here</h2></div><p>Three small steps. You stay in control.</p></div>
      <ol className={styles.quickStart}>{content.quickStart.map((step, index) => <li key={step.id} className={styles.lessonCard} data-guide-reveal="ready">
        {step.image && <img src={`/guide/${step.image}.webp`} width={1200} height={800} alt={IMAGE_ALT[step.image]} loading="lazy" decoding="async" onError={event => { event.currentTarget.style.display = "none"; }} />}
        <div className={styles.lessonBody}><p className={styles.eyebrow}>STEP {index + 1}</p><h3>{step.title}</h3>{"text" in step ? <><p>{step.text}</p><PromptAction item={step} ventureId={ventureId} className={styles.stepAction}>{step.action}<span aria-hidden="true">↗</span></PromptAction></> : <><p>{step.description}</p>{step.destination && <Link className={styles.stepAction} href={guideDestinationHref(step.destination, ventureId, local)}>{!ventureId && step.destination === "research" ? "Choose a venture to research" : step.action}<span aria-hidden="true">↗</span></Link>}</>}</div>
      </li>)}</ol><p className={styles.sectionNote}>Example prompts open a chat draft, not an email or a task. Make the words yours, then send them to Charlie. Without a venture, you start in a new conversation.</p>
    </section>}

    {!local && <section id="guide-use-cases" className={styles.lessonSection} aria-labelledby="guide-use-cases-title" tabIndex={-1}>
      <div className={styles.sectionHead}><div><p className={styles.eyebrow}>CHOOSE AN OUTCOME</p><h2 id="guide-use-cases-title">Use cases</h2></div><p>Start with what you want to learn or do.<br />Times are rough estimates, not deadlines.</p></div>
      <div className={styles.storyGrid}>{content.useCases.map(story => <article key={story.id} className={styles.lessonCard} data-guide-reveal="ready" aria-labelledby={`guide-story-${story.id}`}>
        <img src={`/guide/${story.image}.webp`} width={1200} height={800} alt={IMAGE_ALT[story.image]} loading="lazy" decoding="async" onError={event => { event.currentTarget.style.display = "none"; }} />
        <div className={styles.lessonBody}><h3 id={`guide-story-${story.id}`}>{story.title}</h3><p>{story.who}</p><p className={styles.eyebrow}>SAY THIS TO CHARLIE</p><PromptAction item={story} ventureId={ventureId} /><p><strong>What you get:</strong> {story.result}</p><p className={styles.time}>{story.time}</p></div>
      </article>)}</div>
      <p className={styles.availabilityNote}>Coming soon: let Charlie research within a weekly experiment budget you approve, then help you read the results and choose the next test. For a goal such as booking three customer calls this week, a visible checklist would show progress and your required approvals. After calls, coaching would help you ask about real experiences rather than invite compliments. These are not available from this guide yet; no release date or outcome is promised.</p>
    </section>}

    <section id="guide-explore" className={styles.explore} aria-labelledby="guide-explore-title" tabIndex={-1}>
      <div className={styles.sectionHead}><div><p className={styles.eyebrow}>{local ? "REFERENCE" : "FIND YOUR NEXT MOVE"}</p><h2 id="guide-explore-title">{local ? "Explore your next step" : "Everything Supymem can do"}</h2></div><p>{local ? "Search by goal or browse by topic." : <>Examples to adapt, paths to explore<br className={styles.desktopBreak} /> and a clear idea of what happens next.</>}</p></div>
      <div className={styles.finder}>
        <label className={styles.search}><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="6.5" /><path d="m15 15 5 5" /></svg><span className={styles.srOnly}>Search capabilities and examples</span><input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder={local ? "Try research, outreach or backups…" : "Try research, waitlist or memory…"} data-usage-control="guide_search" /></label>
        <label className={styles.stageSelect}><span>I am at</span><select value={stage} onChange={event => setStage(event.target.value as GuideStage)} data-usage-control="guide_stage">{GUIDE_STAGES.map(value => <option key={value} value={value}>{value}</option>)}</select></label>
      </div>
      <div className={styles.stageHint}><span className={styles.hintGlyph} aria-hidden="true">✳</span><div><strong>{hint.title}</strong><p>{hint.text}</p></div></div>
      <div className={styles.topics} role="group" aria-label="Filter by topic">{GUIDE_TOPICS.filter(value => !local || value !== "Coming next").map(value => <button key={value} type="button" aria-pressed={topic === value} className={topic === value ? styles.topicActive : styles.topic} onClick={() => setTopic(value)} data-usage-control="guide_topic">{value}</button>)}</div>
      <div className={styles.resultsMeta}><p role="status" aria-live="polite">{matches.length} {matches.length === 1 ? "capability" : "capabilities"}{query ? " match your search" : " to explore"}</p>{(query || topic !== "All topics" || stage !== "Any stage") && <button type="button" onClick={resetFilters} className={styles.reset} data-usage-control="guide_reset">Clear filters</button>}</div>
      {local && capabilities.state !== "ready" && <div>
        <p role="status">{capabilities.state === "loading" ? "Loading your feature status…" : "Couldn’t load your feature status. You can still read the guide. Select Try again to check your features."}</p>
        {capabilities.state === "failed" && <button type="button" className={styles.reset} onClick={() => {
          setCapabilities({ state: "loading" });
          setCapabilityAttempt(attempt => attempt + 1);
        }}>Try again</button>}
      </div>}
      {current.length > 0 && <div className={styles.cards}>{current.map((card, index) => {
        const blocked = local && capabilities.state === "ready" ? guideBlockedMessage(card, capabilities.items) : undefined;
        const needsSetup = blocked || (local && capabilities.state !== "ready" && card.requires?.length);
        const destination = card.destination && guideDestinationHref(card.destination, ventureId, local);
        const prompt = card.prompt;
        const privateChat = card.requires?.includes("routines");
        const promptLabel = privateChat ? "Try in private chat" : "Try this in chat";
        return <article key={card.id} className={styles.card} data-guide-reveal="ready" style={{ animationDelay: `${Math.min(index, 8) * 60}ms` }} aria-labelledby={`guide-${card.id}`}>
        {!local && card.image ? <img className={styles.cardImg} src={`/guide/${card.image}.webp`} width={1200} height={800} loading="lazy" decoding="async" alt={IMAGE_ALT[card.image]} onError={event => { event.currentTarget.style.display = "none"; }} /> : <div className={styles.band} data-topic={card.topic} aria-hidden="true" />}
        <div className={styles.cardBody}>
        <div className={styles.cardTop}><span className={styles.cardIcon} data-topic={card.topic} aria-hidden="true">{NAV_ICONS[TOPIC_ICONS[card.topic]]({})}</span><span className={styles.cardTopic}>{card.topic}</span></div>
        <h3 id={`guide-${card.id}`}>{card.title}</h3><p className={styles.description}>{card.description}</p>
        {card.prompt && <div className={styles.example}><p>{card.prompt}</p><button type="button" onClick={() => void copyExample(card)} aria-label={`Copy example for ${card.title}`} data-usage-control="guide_copy"><svg viewBox="0 0 20 20" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2" /><path d="M12 4V3H3v9h1" /></svg>{copyStatus?.id === card.id ? "Copy again" : "Copy"}</button></div>}
        {copyStatus?.id === card.id && <p className={styles.cardCopyStatus}>{copyStatus.message}</p>}
        <details className={styles.cardDetails} data-usage-control="guide_details"><summary>What happens next <span aria-hidden="true">+</span></summary><p>{card.result}</p>{card.note && <p className={styles.note}>{card.note}</p>}</details>
        {card.settingsLink && <p><Link href={card.settingsLink.href}>{card.settingsLink.title}</Link></p>}
        {needsSetup ? <>{blocked && <p role="status">{blocked}</p>}<Link className={styles.cardLink} href="/settings/local/capabilities" data-usage-control="guide_open">Open your feature setup<span aria-hidden="true">↗</span></Link></>
          : <>{local && prompt && ventureId && <button type="button" className={styles.promptAction} aria-label={`${promptLabel}: ${card.title}`} onClick={() => prefillChat(prompt, privateChat)} data-usage-control="guide_start" data-guide-prompt={card.id}>{promptLabel}</button>}
            {destination && <Link className={styles.cardLink} href={destination} data-usage-control="guide_open">{!ventureId && destination === "/" && card.destination !== "ventures" ? "Choose a venture to explore" : card.action}<span aria-hidden="true">↗</span></Link>}</>}
        </div>
      </article>;
      })}</div>}
      {upcoming.length > 0 && <details className={styles.upcoming} open={topic === "Coming next" || Boolean(query)} data-usage-control="guide_upcoming"><summary><span className={styles.upcomingGlyph} aria-hidden="true">◌</span><span><strong>Coming soon: a look ahead</strong><small>These capabilities are not available generally yet. No release date is promised.</small></span><span className={styles.upcomingCount}>{upcoming.length}<span aria-hidden="true"> +</span></span></summary><div className={styles.upcomingGrid}>{upcoming.map(card => <article key={card.id}><p className={styles.eyebrow}>COMING NEXT</p><h3>{card.title}</h3><p>{card.description}</p><p>{card.result}</p><p className={styles.note}>{card.note}</p></article>)}</div></details>}
      {matches.length === 0 && <div className={styles.empty}><h3>No matches yet</h3><p>Try a broader word, another stage or all topics.</p><button type="button" onClick={resetFilters} data-usage-control="guide_reset">Clear filters</button></div>}
      <p className={styles.availabilityNote}>{local ? "You control feature switches in Settings > Capabilities and save keys in Settings > Keys and connections. Each blocked feature shows your next setup step. Copying an example does not start work. Sending keeps your requested scope, source disclosure, opt-out, suppression checks and send caps." : "The actual screen shows what your workspace can use. Some actions need a connected account, review or preview access. Copying an example does not start work."}</p>
      <p className={styles.copyStatus} role="status" aria-live="polite">{copyStatus?.message || ""}</p>
    </section>

    {!local && <section id="guide-tips" className={styles.lessonSection} aria-labelledby="guide-tips-title" tabIndex={-1}><div className={styles.sectionHead}><div><p className={styles.eyebrow}>SMALL HABITS, USEFUL RESULTS</p><h2 id="guide-tips-title">Power user tips</h2></div><p>Try a prompt. Review before you send.</p></div><div className={styles.tipGrid}>{content.tips.map(tip => <article key={tip.id} className={styles.tipCard} data-guide-reveal="ready" aria-labelledby={`guide-${tip.id}`}><h3 id={`guide-${tip.id}`}>{tip.title}</h3><p>{tip.text}</p><PromptAction item={tip} ventureId={ventureId} /></article>)}</div></section>}
    <section id="guide-faq" className={styles.faq} aria-labelledby="guide-faq-title" tabIndex={-1}><div><p className={styles.eyebrow}>{local ? "HELP" : "A FEW REASSURING ANSWERS"}</p><h2 id="guide-faq-title">FAQs</h2><p>You stay in control.<br />The review screen is the place to decide.</p></div><div>{content.faqs.map(faq => <details key={faq.question} data-usage-control="guide_faq"><summary>{faq.question}<span aria-hidden="true">+</span></summary><p>{faq.answer}</p>{faq.settingsLink && <p><Link href={faq.settingsLink.href}>{faq.settingsLink.title}</Link></p>}</details>)}</div></section>
    <footer className={styles.footer}><img src="/charlie/charlie-mark.png" width={40} height={40} alt="Charlie" loading="lazy" onError={event => { event.currentTarget.style.display = "none"; }} /><p>Have a question? <strong>Ask Charlie in chat.</strong></p><a className={styles.textLink} href="#guide-begin" onClick={jumpToSection}>Back to start ↑</a></footer>
  </div>;
}

export function GuidePage({ ventureId }: { ventureId?: string }) {
  return <AppShell ventureId={ventureId} title="How to use Supymem"><CapabilityGuide ventureId={ventureId} /></AppShell>;
}
