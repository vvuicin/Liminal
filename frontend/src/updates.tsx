import { useEffect, useRef, useState } from "react";

type Update = { tag: string; url: string };
type Release = { tag: string; repository: string };
type UpdatePhase = "offered" | "queued" | "downloading" | "applying" | "failed";
const tagPattern = /^v(\d+)\.(\d+)\.(\d+)(?:-([A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*))?$/;
const repositoryPattern = /^[\w.-]+\/[\w.-]+$/;
const optOutKey = "liminal.updates.disabled";
const skipKey = "liminal.updates.skip";
const queuedHintAfterMs = 10 * 60 * 1000;
const phaseLabels: Record<string, string> = {
  queued: "Update queued…",
  downloading: "Downloading update…",
  applying: "Updating — the app will restart shortly",
  failed: "Update failed",
};

export function updatePhaseLabel(phase: string): string {
  return phaseLabels[phase] ?? phase;
}

function isNewerTag(candidate: string, installed: string) {
  const next = tagPattern.exec(candidate);
  const current = tagPattern.exec(installed);
  if (!next || !current) return false;
  for (let i = 1; i <= 3; i++) {
    const difference = Number(next[i]) - Number(current[i]);
    if (difference !== 0) return difference > 0;
  }
  return !next[4] && Boolean(current[4]);
}

async function currentRelease(signal: AbortSignal): Promise<Release | null> {
  const response = await fetch("/release.json", { signal, cache: "no-store" });
  if (!response.ok || !response.headers.get("content-type")?.includes("application/json")) return null;
  const info = await response.json();
  return typeof info.tag === "string" && tagPattern.test(info.tag)
    && typeof info.repository === "string" && repositoryPattern.test(info.repository) ? info : null;
}

async function findUpdate(signal: AbortSignal): Promise<{ update: Update | null; installed: string } | null> {
  const installed = await currentRelease(signal);
  if (!installed) return null;
  const response = await fetch(`https://api.github.com/repos/${installed.repository}/releases/latest`, { signal });
  if (!response.ok) return null;
  const release = await response.json();
  if (release.draft || release.prerelease || typeof release.tag_name !== "string"
      || !isNewerTag(release.tag_name, installed.tag) || localStorage.getItem(skipKey) === release.tag_name) return { update: null, installed: installed.tag };
  const platform = navigator.userAgent;
  const operatingSystem = /Macintosh|Mac OS X/.test(platform) ? "macos" : /Windows/.test(platform) ? "windows" : "linux";
  const filename = `liminal-${operatingSystem}-launcher.zip`;
  if (!Array.isArray(release.assets) || !release.assets.some((asset: {name?: string}) => asset?.name === filename)) return { update: null, installed: installed.tag };
  return { update: { tag: release.tag_name, url: `https://github.com/${installed.repository}/releases/download/${release.tag_name}/${filename}` }, installed: installed.tag };
}

export function UpdateBanner({ update, phase, message, onApprove, onSkip, onOptOut, slow }: {
  update: Update | null;
  phase: UpdatePhase;
  message: string | null;
  onApprove?: () => void;
  onSkip?: () => void;
  onOptOut?: () => void;
  slow?: boolean;
}) {
  if (phase === "offered") {
    if (!update) return null;
    return <aside className="release-update" aria-label="Liminal update">
      <span>Liminal {update.tag} is available</span>
      <button type="button" onClick={onApprove}>Update</button>
      <a href={update.url}>Download update launcher</a>
      <button type="button" onClick={onSkip}>Skip this version</button>
      <button type="button" onClick={onOptOut}>Do not show again</button>
    </aside>;
  }
  if (phase === "failed") {
    return <aside className="release-update" aria-label="Liminal update">
      <span>Update failed{message ? `: ${message}` : ""}</span>
      {update && <a href={update.url}>Download update launcher</a>}
    </aside>;
  }
  return <aside className="release-update" aria-label="Liminal update">
    <span>{updatePhaseLabel(phase)}</span>
    {slow && update && <span>Still waiting? <a href={update.url}>Download the update launcher</a> instead.</span>}
  </aside>;
}

export function UpdateNotice() {
  const [update, setUpdate] = useState<Update | null>(null);
  const [phase, setPhase] = useState<UpdatePhase>("offered");
  const [message, setMessage] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);
  const installedRef = useRef("");
  const approvedAtRef = useRef(0);
  const pollTimerRef = useRef(0);
  const appliedRef = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    async function check() {
      try {
        if (document.hidden || localStorage.getItem(optOutKey) === "true") return;
        const found = await findUpdate(controller.signal);
        if (!controller.signal.aborted && found) {
          installedRef.current = found.installed;
          setUpdate(found.update);
        }
      } catch {
        // A failed release check must leave the installed application usable.
      }
    }
    void check();
    const timer = window.setInterval(() => void check(), 6 * 60 * 60 * 1000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      window.clearInterval(pollTimerRef.current);
    };
  }, []);

  if (!update && phase === "offered") return null;
  function dismiss(key: string, value: string) {
    try { localStorage.setItem(key, value); } catch { /* Storage may be unavailable. */ }
    setUpdate(null);
  }

  function pollUpdate() {
    window.clearInterval(pollTimerRef.current);
    async function tick() {
      try {
        const release = await currentRelease(new AbortController().signal);
        if (release && installedRef.current && release.tag !== installedRef.current) {
          window.location.reload(); // The updated frontend is live; restart into it.
          return;
        }
        if (appliedRef.current) return; // Keep watching release.json until the new version loads.
        const response = await fetch("/api/v1/updates/status", { cache: "no-store" });
        if (!response.ok) return;
        const body = await response.json();
        const request = body.request;
        if (!request) return;
        if (request.status === "queued" || request.status === "downloading" || request.status === "applying") {
          setPhase(request.status);
          setMessage(null);
          setSlow(request.status === "queued" && Date.now() - approvedAtRef.current > queuedHintAfterMs);
        } else if (request.status === "failed") {
          window.clearInterval(pollTimerRef.current);
          setPhase("failed");
          setMessage(typeof request.message === "string" ? request.message : null);
        } else if (request.status === "completed") {
          appliedRef.current = true;
          setPhase("applying");
        }
      } catch {
        // Transient polling failures are retried on the next tick.
      }
    }
    void tick();
    pollTimerRef.current = window.setInterval(() => void tick(), 5000);
  }

  async function approve() {
    if (!update) return;
    try {
      const response = await fetch("/api/v1/updates/approve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tag: update.tag }),
      });
      if (!response.ok) throw new Error("approval rejected");
    } catch {
      // Without a recorded approval the updater never runs; keep the manual download available.
      setPhase("failed");
      setMessage("the update could not be started");
      return;
    }
    approvedAtRef.current = Date.now();
    appliedRef.current = false;
    setSlow(false);
    setPhase("queued");
    setMessage(null);
    pollUpdate();
  }

  return <UpdateBanner update={update} phase={phase} message={message} slow={slow}
    onApprove={() => void approve()}
    onSkip={() => dismiss(skipKey, update?.tag ?? "")}
    onOptOut={() => dismiss(optOutKey, "true")} />;
}