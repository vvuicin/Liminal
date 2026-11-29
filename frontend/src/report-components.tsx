import { useState, type ReactNode } from "react";

export function SectionHeading({ title, detail, summary }: {
  title: ReactNode; detail?: ReactNode; summary?: ReactNode;
}) {
  return <div className="section-heading">
    <div><h2>{title}</h2>{detail && <p className="top-pilots-period">{detail}</p>}</div>
    {summary != null && <span>{summary}</span>}
  </div>;
}

export function Metadata({ fields, className = "evidence-grid" }: {
  fields: ReadonlyArray<readonly [label: string, value: ReactNode]>; className?: string;
}) {
  return <dl className={className}>{fields.map(([label, value]) =>
    <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
  )}</dl>;
}

export function EntityIdentity({ name, href, affiliation, showMarker = false }: {
  name: string; href: string; affiliation?: string | null; showMarker?: boolean;
}) {
  return <div className="corporation-identity">
    {showMarker && <span className="status-square" aria-hidden="true" />}
    <div><h3><a href={href}>{name}</a></h3>{affiliation && <p className="alliance-name">{affiliation}</p>}</div>
  </div>;
}

export function CardMedia({ src, imageClassName, placeholderClassName }: {
  src?: string; imageClassName?: string; placeholderClassName?: string;
}) {
  const [failedSrc, setFailedSrc] = useState<string>();
  return <div className="result-card-media">
    {src && src !== failedSrc
      ? <img className={["result-card-image", imageClassName].filter(Boolean).join(" ")}
          src={src} alt="" loading="lazy" decoding="async" onError={() => setFailedSrc(src)} />
      : <span className={["result-card-placeholder", placeholderClassName].filter(Boolean).join(" ")} aria-hidden="true">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
            <path d="M12 3.5 20.5 12 12 20.5 3.5 12 12 3.5Z" />
          </svg>
        </span>}
  </div>;
}

export function EvidenceCard({ className, label, identity, media, children }: {
  className: string; label: string; identity: ReactNode; media: ReactNode; children: ReactNode;
}) {
  return <article className={className}>
    <div className="result-card-layout">
      <div className="result-card-content">
        <p className="candidate-kicker">{label}</p>{identity}
      </div>
      {media}
    </div>
    <div className="card-evidence">{children}</div>
  </article>;
}

type RankedItem = {
  id: number;
  name: string;
  href: string;
  image: string;
  recency: string;
  count: string;
  detail?: string;
  external?: boolean;
};

export function RankedActivity({ title, className, period, noun, items, empty }: {
  title: string; className: string; period: string; noun: string; items: RankedItem[]; empty: string;
}) {
  const scrollable = items.length > 2;
  return <section className={`section-block ${className}`}>
    <SectionHeading title={title} detail={period} summary={`${items.length} ${noun}${items.length === 1 ? "" : "s"}`} />
    {items.length ? <ol className={`top-activity-list${scrollable ? " is-scrollable" : ""}`}
      tabIndex={scrollable ? 0 : undefined} aria-label={scrollable ? title : undefined}>
      {items.map((item, index) => <li key={item.id}>
        <span className="top-activity-rank">{String(index + 1).padStart(2, "0")}</span>
        <img src={item.image} alt="" loading="lazy" decoding="async" />
        <div className="top-activity-identity">
          <a href={item.href} target={item.external ? "_blank" : undefined} rel={item.external ? "noreferrer" : undefined}>{item.name}</a>
          <span>{item.recency}</span>
        </div>
        <div className="top-activity-count"><strong>{item.count}</strong>{item.detail && <span>{item.detail}</span>}</div>
      </li>)}
    </ol> : <p className="section-empty">{empty}</p>}
  </section>;
}

export function ProgressBar({ label, value, max }: { label: string; value?: number; max?: number }) {
  return <progress className="progress-bar" max={max} value={value} aria-label={label} />;
}

export function ReportOverview({ profile, timeline }: { profile: ReactNode; timeline: ReactNode }) {
  return <div className="report-overview">
    <div className="report-overview-profile">{profile}</div>
    <div className="report-overview-timeline">{timeline}</div>
  </div>;
}
