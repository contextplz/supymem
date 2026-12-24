"use client";

import Link from "next/link";
import { useContext } from "react";
import { FounderUIContext } from "@/lib/founderUI";
import styles from "./CharlieDock.module.css";

export function CharlieFace({ small = false, className = "" }: { small?: boolean; className?: string }) {
  return (
    <span className={`${small ? styles.faceSmall : styles.face} ${className}`.trim()} aria-hidden="true">
      <img src="/charlie/charlie-mark.png" alt="" onError={event => { event.currentTarget.style.display = "none"; }} />
    </span>
  );
}

export function CharlieDock({
  managerName,
  open,
  chatAvailable,
  onOpen,
  onClose,
  local = false,
}: {
  managerName: string;
  open: boolean;
  chatAvailable: boolean;
  onOpen: () => void;
  onClose: () => void;
  local?: boolean;
}) {
  const home = useContext(FounderUIContext) === "home";
  if (open && chatAvailable) return null;

  if (open) {
    return (
      <aside id={home ? "supymem-chat-panel" : undefined} className={`${styles.emptyPanel}${home ? ` ${styles.homeEmptyPanel}` : ""}`} aria-label={`${managerName} chat`}>
        <div className={styles.emptyHeader}>
          <span className={styles.identity}>
            <CharlieFace small />
            <span>
              <strong>{managerName}</strong>
              <small>Your company manager</small>
            </span>
          </span>
          <button type="button" className={styles.close} onClick={onClose} aria-label={`Dock ${managerName}`}>
            ×
          </button>
        </div>
        <div className={styles.emptyBody}>
          <CharlieFace />
          <strong>Choose a venture to start</strong>
          <p>I’ll be here whenever you need me.</p>
          <Link href="/" onClick={onClose}>Choose a venture</Link>
          <Link href="/new" onClick={onClose}>Start a new venture</Link>
        </div>
      </aside>
    );
  }

  return (
    <button
      type="button"
      className={`${styles.dock}${home ? ` ${styles.homeDock}` : ""}${local ? ` ${styles.localDock}` : ""}`}
      onClick={onOpen}
      aria-label={`Open chat with ${managerName}`}
      aria-expanded={false}
      aria-controls="supymem-chat-panel"
      title={`Chat with ${managerName}`}
    >
      <CharlieFace />
      <span className={styles.label}>{managerName}</span>
    </button>
  );
}
