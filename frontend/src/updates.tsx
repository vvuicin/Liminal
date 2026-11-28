import { useEffect, useState } from "react";

type Update = { tag: string; url: string };
type Release = { tag: string; repository: string };
const tagPattern = /^v(\d+)\.(\d+)\.(\d+)(?:-([A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*))?$/;
const repositoryPattern = /^[\w.-]+\/[\w.-]+$/;
const optOutKey = "liminal.updates.disabled";
const skipKey = "liminal.updates.skip";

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

async function findUpdate(signal: AbortSignal): Promise<Update | null> {
  const installed = await currentRelease(signal);
  if (!installed) return null;
  const response = await fetch(`https://api.github.com/repos/${installed.repository}/releases/latest`, { signal });
  if (!response.ok) return null;
  const release = await response.json();
  if (release.draft || release.prerelease || typeof release.tag_name !== "string"
      || !isNewerTag(release.tag_name, installed.tag) || localStorage.getItem(skipKey) === release.tag_name) return null;
  const platform = navigator.userAgent;
  const operatingSystem = /Macintosh|Mac OS X/.test(platform) ? "macos" : /Windows/.test(platform) ? "windows" : "linux";
  const filename = `liminal-${operatingSystem}-launcher.zip`;
  if (!Array.isArray(release.assets) || !release.assets.some((asset: {name?: string}) => asset?.name === filename)) return null;
  return { tag: release.tag_name, url: `https://github.com/${installed.repository}/releases/download/${release.tag_name}/${filename}` };
}

export function UpdateNotice() {
  const [update, setUpdate] = useState<Update | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    async function check() {
      try {
        if (document.hidden || localStorage.getItem(optOutKey) === "true") return;
        const next = await findUpdate(controller.signal);
        if (!controller.signal.aborted) setUpdate(next);
      } catch {
        // A failed release check must leave the installed application usable.
      }
    }
    void check();
    const timer = window.setInterval(() => void check(), 6 * 60 * 60 * 1000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  if (!update) return null;
  function dismiss(key: string, value: string) {
    try { localStorage.setItem(key, value); } catch { /* Storage may be unavailable. */ }
    setUpdate(null);
  }

  return <aside className="release-update" aria-label="Liminal update">
    <span>Liminal {update.tag} is available</span>
    <a href={update.url}>Download update launcher</a>
    <button type="button" onClick={() => dismiss(skipKey, update.tag)}>Skip this version</button>
    <button type="button" onClick={() => dismiss(optOutKey, "true")}>Do not show again</button>
  </aside>;
}
