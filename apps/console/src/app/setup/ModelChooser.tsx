"use client";

import { useEffect, useRef, useState } from "react";
import { listModels } from "./localProviders";

type Props = {
  provider: string;
  address: string;
  apiKey?: string;
  disabled: boolean;
  onChoose: (model: string) => void;
};

// Keep the manual field usable even when a provider has no model catalog.
export function ModelChooser({ provider, address, apiKey, disabled, onChoose }: Props) {
  const [models, setModels] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const [loading, setLoading] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => {
    setModels([]); setNote(""); setLoading(false);
    return () => { pending.current?.abort(); pending.current = null; };
  }, [provider, address, apiKey]);

  async function load() {
    if (pending.current) return;
    const request = new AbortController();
    pending.current = request;
    setLoading(true); setNote("");
    try {
      const ids = await listModels({ provider, base_url: address.trim(), ...(apiKey?.trim() ? { api_key: apiKey.trim() } : {}) }, request.signal);
      if (!request.signal.aborted) {
        setModels(ids);
        if (!ids.length) setNote("No models listed. Enter a model name above.");
      }
    } catch {
      if (!request.signal.aborted) setNote("Couldn’t load models. Check your connection or enter a model name above.");
    } finally {
      if (pending.current === request) {
        pending.current = null;
        setLoading(false);
      }
    }
  }

  if (!provider || provider === "azure_openai" || !address.trim()) return null;
  return <>
    {models.length > 0 && <select disabled={disabled || loading} aria-label="Models from your provider" value=""
      onChange={event => { if (event.target.value) onChoose(event.target.value); }}>
      <option value="">Choose from your provider</option>
      {models.map(id => <option key={id} value={id}>{id}</option>)}
    </select>}
    <button type="button" disabled={disabled || loading} onClick={() => void load()}>
      {loading ? "Loading models…" : models.length ? "Refresh models" : "List available models"}
    </button>
    {note && <span role="status">{note}</span>}
  </>;
}
