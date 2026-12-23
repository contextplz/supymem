"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import type { ChatMessage } from "@/lib/api-types";
import { canStartSend, chatDraftRequest, clearChatDraftIfMatches, draftAfterFailedSend, draftStorage, readChatDraft, writeChatDraft } from "@/lib/chatComposer";
import { announceUsageControl } from "@/lib/usageControl";

type SendResult = void | boolean | { ok: boolean };

function sendFailed(result: SendResult): boolean {
  if (result === false) return true;
  if (result && typeof result === "object" && result.ok === false) return true;
  return false;
}

/**
 * Shared send/clear/restore/pending for every chat composer.
 * Clears optimistically; restores the failed text only if the founder has not typed something new.
 */
export function useChatComposer(onSend: (body: string, options?: {onRequest?: (id: string) => void}) => void | Promise<SendResult>, draftKey: string | null = null, loading = false, inputRef?: RefObject<HTMLInputElement | HTMLTextAreaElement | null>, messages?: ChatMessage[], initialSuggestion = "") {
  const storage = draftStorage();
  const [typed, setTyped] = useState(() => readChatDraft(storage, draftKey));
  // Suggestions are ephemeral until edited. A saved draft always owns the input.
  const [suggestion, setSuggestion] = useState(initialSuggestion);
  const draft = typed || suggestion;
  const setDraft = useCallback((value: string) => {
    setSuggestion("");
    setTyped(value);
  }, []);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const draftRef = useRef(draft);
  draftRef.current = draft;
  const pendingRef = useRef(false);
  const sendEpoch = useRef(0);
  const previousKeyRef = useRef(draftKey);
  const loadingRef = useRef(loading);
  const editedRef = useRef(false);
  const activeKeyRef = useRef(draftKey);
  activeKeyRef.current = draftKey;
  const restoredDraftRef = useRef<string | null>(null);
  const submitted = useRef<string | null | undefined>(undefined);
  if (submitted.current === undefined) submitted.current = chatDraftRequest(storage, draftKey);
  const recovery = !pending && typed && previousKeyRef.current === draftKey ? submitted.current : null;

  // A keyed chat switch unmounts this hook. Late failures cannot restore text over its replacement.
  useLayoutEffect(() => () => { sendEpoch.current++; }, []);

  useLayoutEffect(() => {
    const wasLoading = loadingRef.current;
    loadingRef.current = loading;
    if (previousKeyRef.current === draftKey) return;
    const previousKey = previousKeyRef.current;
    previousKeyRef.current = draftKey;
    // If identity arrives after the founder began typing, retain that text.
    // A venture/account switch instead loads only the new scope's draft.
    const resolvingChat = wasLoading && !!draftKey?.startsWith(`${previousKey}:`);
    const keep = previousKey === null || (resolvingChat && editedRef.current);
    if (previousKey !== null && !resolvingChat) setSuggestion("");
    if (!keep || !typed) submitted.current = chatDraftRequest(storage, draftKey);
    if (!keep) {
      restoredDraftRef.current = null;
      sendEpoch.current++;
      pendingRef.current = false;
      setPending(false);
      setError("");
    }
    const next = keep && typed ? typed : readChatDraft(storage, draftKey);
    editedRef.current = keep && editedRef.current;
    draftRef.current = next || (previousKey === null || resolvingChat ? suggestion : "");
    setTyped(next);
    if (keep && typed) {
      writeChatDraft(storage, draftKey, typed, submitted.current);
      if (previousKey && readChatDraft(storage, draftKey) === next) clearChatDraftIfMatches(storage, previousKey, next);
    }
  }, [draftKey, storage, loading, typed, suggestion]);

  useLayoutEffect(() => {
    // A timed-out POST can still finish. Only its saved reply acknowledges this untouched draft.
    if (!recovery || !messages?.some(message => message.role === "assistant" && !message.id.startsWith("local-")
      && message.client_request_id === recovery)) return;
    clearChatDraftIfMatches(storage, draftKey, typed, recovery);
    submitted.current = null;
    draftRef.current = "";
    setDraft("");
    setError("");
  }, [draftKey, messages, recovery, setDraft, storage, typed]);

  useLayoutEffect(() => {
    const restored = restoredDraftRef.current;
    restoredDraftRef.current = null;
    if (restored !== null && draft === restored) inputRef?.current?.select();
  }, [draft, pending, inputRef]);

  // Pages can prefill this composer (e.g. "Record result" on Experiments) without sending anything.
  useEffect(() => {
    function onPrefill(event: Event) {
      const text = String((event as CustomEvent<{ text?: string }>).detail?.text || "");
      if (!text.trim() || pendingRef.current) return;
      setSuggestion(text);
      inputRef?.current?.focus();
    }
    window.addEventListener("supymem-chat-prefill", onPrefill);
    return () => window.removeEventListener("supymem-chat-prefill", onPrefill);
  }, [inputRef]);

  const submit = useCallback(
    async (raw?: string) => {
      if (previousKeyRef.current !== draftKey) return false;
      const body = (raw ?? draftRef.current).trim();
      if (!canStartSend(body, pendingRef.current)) return false;
      // One accepted submit attempt for button and keyboard paths alike.
      announceUsageControl("chat_send");
      pendingRef.current = true;
      const epoch = ++sendEpoch.current;
      setPending(true);
      setError("");
      setDraft("");
      draftRef.current = "";
      // Keep the submitted text in local storage until the send is acknowledged.
      // A reload or temporary sign-in gate during the request can then restore it.
      submitted.current = null;
      writeChatDraft(storage, draftKey, body);
      let request: string | null = null;
      const restore = () => {
        if (epoch !== sendEpoch.current || activeKeyRef.current !== draftKey) return;
        const value = draftAfterFailedSend({failedText: body, currentDraft: draftRef.current});
        if (value === draftRef.current) return;
        submitted.current = request;
        restoredDraftRef.current = value;
        draftRef.current = value;
        setDraft(value);
        writeChatDraft(storage, draftKey, value, request);
      };
      try {
        const result = await onSend(body, {onRequest: id => {
          request = id;
          if (epoch === sendEpoch.current && pendingRef.current && !draftRef.current) writeChatDraft(storage, draftKey, body, id);
        }});
        if (epoch !== sendEpoch.current) {
          if ((request || activeKeyRef.current !== draftKey) && !sendFailed(result)) clearChatDraftIfMatches(storage, draftKey, body, request);
          return false;
        }
        if (sendFailed(result)) {
          restore();
          return false;
        }
        if (!draftRef.current) clearChatDraftIfMatches(storage, draftKey, body, request);
        return true;
      } catch {
        if (epoch !== sendEpoch.current) return false;
        if (activeKeyRef.current !== draftKey) return false;
        restore();
        setError("This message could not be confirmed. Check the chat before trying again.");
        return false;
      } finally {
        if (epoch === sendEpoch.current) {
          pendingRef.current = false;
          setPending(false);
        }
      }
    },
    [onSend, draftKey, storage, setDraft],
  );

  const latest = messages?.at(-1);
  const refusal = latest?.id.startsWith("local-err-") ? latest : messages?.findLast(message => message.id.startsWith("local-uncertain-"));
  return {
    draft,
    recovering: !!recovery,
    suggest: setSuggestion,
    acknowledgeDraft: (sent: string) => {
      if (activeKeyRef.current !== draftKey || draftRef.current.trim() !== sent.trim()) return;
      clearChatDraftIfMatches(storage, draftKey, draftRef.current);
      submitted.current = null;
      draftRef.current = "";
      setDraft("");
      setError("");
    },
    setDraft: (value: string) => {
      editedRef.current = true;
      submitted.current = null;
      draftRef.current = value;
      setDraft(value);
      writeChatDraft(storage, draftKey, value);
    },
    pending,
    stop: () => {
      submitted.current = null;
      sendEpoch.current++;
      pendingRef.current = false;
      setPending(false);
      setError("");
      writeChatDraft(storage, draftKey, draftRef.current);
    },
    error: error || (typed && suggestion ? `Your draft is unchanged. Suggested prompt: ${suggestion}` : ""),
    refusal: pending ? undefined : refusal,
    clearError: () => setError(""),
    submit,
  };
}
