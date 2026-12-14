// Enterprise 360 — animated SVG chart library (TypeScript, zero dependencies)
const { useState, useEffect, useRef } = React;

const HASH_RE = /_[0-9a-f]{6,}$/;

export function humanize(s: string): string {
  let t = String(s || "").replace(HASH_RE, "").replace(/_/g, " ").trim();
  const map: Record<string, string> = {
    record_count: "Records", record: "Records", count: "Count", sum: "Total", avg: "Average",
    amount: "Amount", quantity: "Quantity", timestamp: "Time", date: "Date", id: "ID",
    category: "Category", city: "City", region: "Region", product: "Product", name: "Name",
  };
  const low = t.toLowerCase();
  if (map[low]) return map[low];
  if (/^sum_/.test(low)) return "Total " + humanize(low.slice(4));
  if (/^avg_/.test(low)) return "Average " + humanize(low.slice(4));
  if (/^count/.test(low)) return "Count";
  if (t) return t[0].toUpperCase() + t.slice(1);
  return "Uploaded data";
}

export function fmtNum(v: number, unit?: string): string {
  if (v === null || v === undefined || isNaN(v as any)) return "—";
  const a = Math.abs(v);
  let s: string;
  if (a >= 1_000_000) s = (v / 1_000_000).toFixed(1).replace(/\.0$/, "") + "M";
  else if (a >= 10_000) s = (v / 1000).toFixed(1).replace(/\.0$/, "") + "K";
  else if (a >= 100) s = Math.round(v).toLocaleString();
  else if (a >= 10) s = v.toFixed(1).replace(/\.0$/, "");
  else s = v.toFixed(2).replace(/\.0+$/, "");
  return unit ? s + unit : s;
}

export interface TooltipState { x: number; y: number; head: string; body: string }

export function useTooltip() {
  const [tip, setTip] = useState<TooltipState | null>(null);
  const show = (e: any, head: string, body: string) => {
    setTip({ x: e.clientX, y: e.clientY, head, body });
  };
  const tipEl = tip ? (
    <div className="chart-tooltip" style={{ left: tip.x, top: tip.y }}>
      <div className="tt-k">{tip.head}</div>
      {tip.body}
    </div>
  ) : null;
  return { show, hide: () => setTip(null), tipEl };
}

// ---------------------------------------------------------------- icons (professional stroke icons)

const ICONS: Record<string, any> = {
  grid: <g><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /></g>,
  colchart: <g><line x1="4" y1="20" x2="20" y2="20" /><rect x="5" y="11" width="3.4" height="7" rx="0.8" /><rect x="10.3" y="6" width="3.4" height="12" rx="0.8" /><rect x="15.6" y="14" width="3.4" height="4" rx="0.8" /></g>,
  hbar: <g><line x1="4" y1="4" x2="4" y2="20" /><rect x="6" y="5" width="10" height="3.4" rx="0.8" /><rect x="6" y="10.3" width="14" height="3.4" rx="0.8" /><rect x="6" y="15.6" width="7" height="3.4" rx="0.8" /></g>,
  pie: <g><circle cx="12" cy="12" r="9" /><path d="M12 3v9h9" /></g>,
  sun: <g><circle cx="12" cy="12" r="4.5" /><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.6 4.6l1.8 1.8M17.6 17.6l1.8 1.8M19.4 4.6l-1.8 1.8M6.4 17.6l-1.8 1.8" /></g>,
  moon: <g><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a7 7 0 1 0 10.5 10.5z" /></g>,
  compass: <g><circle cx="12" cy="12" r="10" /><polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88" /></g>,
  database: <g><ellipse cx="12" cy="5" rx="9" ry="3" /><path d="M3 5v14a9 3 0 0 0 18 0V5" /><path d="M3 12a9 3 0 0 0 18 0" /></g>,
  layers: <g><polygon points="12 2 2 7 12 12 22 7 12 2" /><polyline points="2 17 12 22 22 17" /><polyline points="2 12 12 17 22 12" /></g>,
  trend: <g><polyline points="22 7 13.5 15.5 8.5 10.5 2 17" /><polyline points="16 7 22 7 22 13" /></g>,
  chart: <g><path d="M3 3v18h18" /><path d="m19 9-5 5-4-4-3 3" /></g>,
  sparkle: <g><path d="M12 3l1.9 5.8a2 2 0 0 0 1.3 1.3L21 12l-5.8 1.9a2 2 0 0 0-1.3 1.3L12 21l-1.9-5.8a2 2 0 0 0-1.3-1.3L3 12l5.8-1.9a2 2 0 0 0 1.3-1.3L12 3Z" /><path d="M5 3v4" /><path d="M3 5h4" /><path d="M19 17v4" /><path d="M17 19h4" /></g>,
  barchart: <g><path d="M3 3v16a2 2 0 0 0 2 2h16" /><path d="M18 17V9" /><path d="M13 17V5" /><path d="M8 17v-3" /></g>,
  donut: <g><circle cx="12" cy="12" r="10" /><circle cx="12" cy="12" r="4" /></g>,
  sliders: <g><line x1="21" y1="4" x2="14" y2="4" /><line x1="10" y1="4" x2="3" y2="4" /><line x1="21" y1="12" x2="12" y2="12" /><line x1="8" y1="12" x2="3" y2="12" /><line x1="21" y1="20" x2="16" y2="20" /><line x1="12" y1="20" x2="3" y2="20" /><line x1="14" y1="2" x2="14" y2="6" /><line x1="8" y1="10" x2="8" y2="14" /><line x1="16" y1="18" x2="16" y2="22" /></g>,
  filetext: <g><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><polyline points="14 2 14 8 20 8" /><line x1="16" y1="13" x2="8" y2="13" /><line x1="16" y1="17" x2="8" y2="17" /><line x1="10" y1="9" x2="8" y2="9" /></g>,
  table: <g><rect x="3" y="4" width="18" height="16" rx="2" /><line x1="3" y1="10" x2="21" y2="10" /><line x1="10" y1="10" x2="10" y2="20" /></g>,
  shield: <g><path d="M12 22s8-4 8-10V6l-8-4-8 4v6c0 6 8 10 8 10z" /></g>,
  upload: <g><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><polyline points="17 8 12 3 7 8" /><line x1="12" y1="3" x2="12" y2="15" /></g>,
  download: <g><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><polyline points="7 10 12 15 17 10" /><line x1="12" y1="15" x2="12" y2="3" /></g>,
  clock: <g><circle cx="12" cy="12" r="10" /><polyline points="12 6 12 12 16 14" /></g>,
  bulb: <g><path d="M15 14c.2-1 .7-1.7 1.5-2.5A5.5 5.5 0 0 0 18 8a6 6 0 0 0-12 0c0 1.3.5 2.6 1.5 3.5.8.8 1.3 1.5 1.5 2.5" /><line x1="9" y1="18" x2="15" y2="18" /><line x1="10" y1="22" x2="14" y2="22" /></g>,
  alert: <g><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z" /><line x1="12" y1="9" x2="12" y2="13" /><line x1="12" y1="17" x2="12.01" y2="17" /></g>,
  check: <g><circle cx="12" cy="12" r="10" /><polyline points="8.5 12.2 11 14.7 15.8 9.8" /></g>,
  info: <g><circle cx="12" cy="12" r="10" /><line x1="12" y1="16" x2="12" y2="12" /><line x1="12" y1="8" x2="12.01" y2="8" /></g>,
  play: <g><polygon points="6 3 20 12 6 21 6 3" /></g>,
  loader: <g><path d="M21 12a9 9 0 1 1-6.22-8.55" /></g>,
  menu: <g><line x1="4" y1="6" x2="20" y2="6" /><line x1="4" y1="12" x2="20" y2="12" /><line x1="4" y1="18" x2="20" y2="18" /></g>,
  search: <g><circle cx="11" cy="11" r="8" /><line x1="21" y1="21" x2="16.65" y2="16.65" /></g>,
  send: <g><line x1="22" y1="2" x2="11" y2="13" /><polygon points="22 2 15 22 11 13 2 9 22 2" /></g>,
  x: <g><line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" /></g>,
};

export function Icon(props: { name: string; size?: number; style?: any }) {
  const s = props.size || 16;
  return (
    <svg width={s} height={s} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" style={props.style} className="icon-svg">
      {ICONS[props.name] || ICONS.info}
    </svg>
  );
}

// ---------------------------------------------------------------- BarChart

interface BarDatum { label: string; value: number; extra?: string }

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver((es: any) => setW(Math.round((es[0].contentRect || { width: el.getBoundingClientRect().width }).width)));
    ro.observe(el);
    setW(Math.round(el.getBoundingClientRect().width));
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

export function BarChart(props: { data: BarDatum[]; height?: number; colorFrom?: string; colorTo?: string; onEmpty?: string }) {
  const { show, hide, tipEl } = useTooltip();
  const data = props.data || [];
  const H = props.height || 260;
  const [wrapRef, cw] = useWidth();
  const W = Math.max(cw || 640, 240);
  const pad = { l: 48, r: 12, t: 24, b: 28 };
  const max = Math.max(...data.map((d) => d.value), 0.000001);
  const min = Math.min(...data.map((d) => d.value), 0);
  const span = max - min || 1;
  const y0 = H - pad.b - ((0 - min) / span) * (H - pad.t - pad.b);
  const bw = (W - pad.l - pad.r) / Math.max(data.length, 1);
  const topIdx = data.reduce((b, d, i) => (d.value > (data[b] || { value: -Infinity }).value ? i : b), 0);
  const showVals = data.length <= 14;
  if (!data.length) return <div className="empty"><div className="em-icon"><Icon name="barchart" size={38} /></div>{props.onEmpty || "No data to chart"}</div>;
  return (
    <div ref={wrapRef} style={{ position: "relative" }}>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: H }} onMouseLeave={hide}>
        <defs>
          <linearGradient id="vbar-grad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={props.colorFrom || "#818cf8"} />
            <stop offset="100%" stopColor={props.colorTo || "#6366f1"} />
          </linearGradient>
          <linearGradient id="vbar-top" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#fbbf24" />
            <stop offset="100%" stopColor="#f59e0b" />
          </linearGradient>
        </defs>
        {[0.25, 0.5, 0.75, 1].map((f) => {
          const y = H - pad.b - f * (H - pad.t - pad.b);
          return <line key={f} x1={pad.l} x2={W - pad.r} y1={y} y2={y} stroke="var(--grid)" strokeWidth={1} strokeDasharray={f === 1 ? "none" : "3 4"} />;
        })}
        {[0.25, 0.5, 0.75, 1].map((f) => (
          <text key={"y" + f} x={pad.l - 8} y={H - pad.b - f * (H - pad.t - pad.b) + 3.5} fontSize={10.5} fill="var(--text-faint)" textAnchor="end">{fmtNum(max * f)}</text>
        ))}
        {data.map((d, i) => {
          const h = (Math.abs(d.value) / span) * (H - pad.t - pad.b);
          const x = pad.l + i * bw + bw * 0.18;
          const w = bw * 0.64;
          const y = d.value >= 0 ? y0 - h : y0;
          return (
            <g key={i} className="bar-anim" style={{ animationDelay: `${i * 55}ms` }}>
              <rect
                x={x} y={y} width={w} height={Math.max(h, 1)} rx={6}
                className="vbar"
                fill={i === topIdx ? "url(#vbar-top)" : "url(#vbar-grad)"}
                onMouseMove={(e: any) => show(e, d.label, `${fmtNum(d.value)}${i === topIdx ? " · top performer" : ""}${d.extra ? " · " + d.extra : ""}`)}
              />
              {showVals && (
                <text x={x + w / 2} y={y - 6} fontSize={11} fill={i === topIdx ? "#f59e0b" : "var(--text-dim)"} textAnchor="middle" fontWeight={i === topIdx ? 800 : 600}>
                  {fmtNum(d.value)}
                </text>
              )}
            </g>
          );
        })}
        <line x1={pad.l} x2={W - pad.r} y1={y0} y2={y0} stroke="var(--border-strong)" strokeWidth={1} />
        {(() => {
          const step = Math.max(1, Math.ceil(data.length / 8));
          return data.map((d, i) => {
            if (data.length > 10 && i % step !== 0 && i !== data.length - 1) return null;
            return (
              <text key={"t" + i} x={pad.l + i * bw + bw / 2} y={H - 8} fontSize={10.5} fill="var(--text-faint)" textAnchor="middle">
                {String(d.label).slice(0, 16)}
              </text>
            );
          });
        })()}
      </svg>
      {tipEl}
    </div>
  );
}
// ---------------------------------------------------------------- LineChart (with optional forecast)

interface LineSeries { name: string; values: (number | null)[]; dashed?: boolean; area?: { lo: number[]; hi: number[] } }

export function LineChart(props: { x: string[]; series: LineSeries[]; height?: number; unit?: string }) {
  const { show, hide, tipEl } = useTooltip();
  const { x, series } = props;
  const H = props.height || 280;
  const [wrapRef, cw] = useWidth();
  const [hIdx, setHIdx] = useState(-1);
  const W = Math.max(cw || 640, 240);
  const pad = { l: 56, r: 16, t: 18, b: 30 };
  const all = series.flatMap((s) => [...s.values, ...(s.area ? [...s.area.lo, ...s.area.hi] : [])] as number[]).filter((v) => v !== null && !isNaN(v));
  if (!x.length || !all.length) return <div className="empty"><div className="em-icon"><Icon name="chart" size={38} /></div>No trend data available</div>;
  const max = Math.max(...all), min = Math.min(...all);
  const span = max - min || 1;
  const lo = min - span * 0.08, hi = max + span * 0.14;
  const yspan = hi - lo || 1;
  const px = (i: number) => pad.l + (i / Math.max(x.length - 1, 1)) * (W - pad.l - pad.r);
  const py = (v: number) => H - pad.b - ((v - lo) / yspan) * (H - pad.t - pad.b);
  const colors = ["#818cf8", "#22d3ee", "#34d399", "#fbbf24"];
  const smoothPath = (pairs: [number, number][]) => {
    if (pairs.length < 2) return pairs.map((p) => `M${p[0]},${p[1]}`).join(" ");
    let d = `M${pairs[0][0]},${pairs[0][1]}`;
    for (let i = 0; i < pairs.length - 1; i++) {
      const p0 = pairs[Math.max(i - 1, 0)], p1 = pairs[i], p2 = pairs[i + 1], p3 = pairs[Math.min(i + 2, pairs.length - 1)];
      d += ` C${p1[0] + (p2[0] - p0[0]) / 6},${p1[1] + (p2[1] - p0[1]) / 6} ${p2[0] - (p3[0] - p1[0]) / 6},${p2[1] - (p3[1] - p1[1]) / 6} ${p2[0]},${p2[1]}`;
    }
    return d;
  };
  const onMove = (e: any) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const frac = (((e.clientX - rect.left) / Math.max(rect.width, 1)) * W - pad.l) / Math.max(W - pad.l - pad.r, 1);
    const i = Math.round(frac * (x.length - 1));
    if (i >= 0 && i < x.length) {
      setHIdx(i);
      const rows = series.map((s: any, si: number) => {
        const v = s.values[i];
        return v === null || v === undefined || isNaN(v) ? null : (
          <div key={si} className="row" style={{ gap: 6 }}>
            <span style={{ width: 8, height: 8, borderRadius: 3, background: colors[si % 4], display: "inline-block" }} />
            <b>{s.name}</b>&nbsp;{fmtNum(v, props.unit)}{s.area && i >= x.length - s.area.lo.length ? " (forecast)" : ""}
          </div>
        );
      }).filter(Boolean);
      if (rows.length) show(e, String(x[i] ?? ""), <div>{rows}</div>); else setHIdx(-1);
    } else setHIdx(-1);
  };
  const stepX = Math.ceil(x.length / 8) || 1;
  const lastI = x.length - 1;
  // if the forced last label would crowd the previous shown one (narrow charts), drop that neighbor
  const dropI = (lastI >= stepX && lastI % stepX === 0 && px(lastI) - px(lastI - stepX) < 110) ? lastI - stepX : -1;
  return (
    <div ref={wrapRef} style={{ position: "relative" }}>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: H }} onMouseLeave={() => { hide(); setHIdx(-1); }} onMouseMove={onMove}>
        <defs>
          {series.map((s, si) => (
            <linearGradient key={"g" + si} id={"lineFade" + si} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={colors[si % 4]} stopOpacity={si === 0 ? 0.24 : 0.1} />
              <stop offset="100%" stopColor={colors[si % 4]} stopOpacity={0.01} />
            </linearGradient>
          ))}
          <linearGradient id="areaFade" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#22d3ee" stopOpacity={0.28} />
            <stop offset="100%" stopColor="#22d3ee" stopOpacity={0.02} />
          </linearGradient>
        </defs>
        {[0, 0.25, 0.5, 0.75, 1].map((f) => {
          const y = pad.t + f * (H - pad.t - pad.b);
          const v = hi - f * yspan;
          return (
            <g key={f}>
              <line x1={pad.l} x2={W - pad.r} y1={y} y2={y} stroke="var(--grid)" strokeWidth={1} strokeDasharray={f === 0 ? "none" : "3 4"} />
              <text x={pad.l - 8} y={y + 3.5} fontSize={10.5} fill="var(--text-faint)" textAnchor="end">{fmtNum(v, props.unit)}</text>
            </g>
          );
        })}
        {hIdx >= 0 && hIdx < x.length && (
          <line x1={px(hIdx)} x2={px(hIdx)} y1={pad.t} y2={H - pad.b} stroke="var(--border-strong)" strokeWidth={1} strokeDasharray="4 3" opacity={0.8} />
        )}
        {series.map((s, si) => {
          if (!s.area) return null;
          const n = s.area.lo.length;
          const startX = px(x.length - n);
          const up = s.area.hi.map((v, i) => `${px(startX + i)},${py(v)}`).join(" ");
          const down = s.area.lo.map((v, i) => `${px(startX + i)},${py(v)}`).reverse().join(" ");
          return <polygon key={"a" + si} points={`${up} ${down}`} fill="url(#areaFade)" stroke="none" opacity={0.5} />;
        })}
        {series.map((s, si) => {
          const pairs: [number, number][] = [];
          s.values.forEach((v, i) => { if (v !== null && !isNaN(v as any)) pairs.push([px(i), py(v as number)]); });
          if (!pairs.length) return null;
          const lineD = smoothPath(pairs);
          const hasForecast = !!s.area;
          const histN = hasForecast ? Math.max(1, x.length - s.area!.lo.length + 1) : pairs.length;
          const histPairs = pairs.slice(0, hasForecast ? Math.min(histN, pairs.length) : pairs.length);
          const isMain = si === 0 && !s.area;
          const areaD = isMain ? lineD + ` L${pairs[pairs.length - 1][0]},${H - pad.b} L${pairs[0][0]},${H - pad.b} Z` : "";
          const lastV = [...s.values].reverse().find((v) => v !== null && !isNaN(v as any)) as number | undefined;
          const lastI = lastV === undefined ? -1 : s.values.lastIndexOf(lastV as any);
          return (
            <g key={si}>
              {areaD && <path d={areaD} fill={`url(#lineFade${si})`} stroke="none" />}
              {hasForecast && histPairs.length > 1 && <path d={smoothPath(histPairs)} fill="none" stroke={colors[si % 4]} strokeWidth={2.4} className="line-draw" strokeLinecap="round" strokeLinejoin="round" />}
              {hasForecast && <path d={lineD} fill="none" stroke={colors[si % 4]} strokeWidth={2.4} strokeDasharray="6 4" opacity={0.95} strokeLinecap="round" strokeLinejoin="round" />}
              {!hasForecast && <path d={lineD} fill="none" stroke={colors[si % 4]} strokeWidth={2.4} className="line-draw" strokeLinecap="round" strokeLinejoin="round" />}
              {lastV !== undefined && lastI >= 0 && (
                <g>
                  <circle cx={px(lastI)} cy={py(lastV)} r={7} fill={colors[si % 4]} opacity={0.18} className="line-halo" />
                  <circle cx={px(lastI)} cy={py(lastV)} r={3.5} fill={colors[si % 4]} stroke="var(--surface)" strokeWidth={1.5} />
                  {si === 0 && <text x={Math.min(px(lastI), W - pad.r - 4)} y={py(lastV) - 12} fontSize={11.5} fontWeight={800} fill={colors[si % 4]} textAnchor="middle">{fmtNum(lastV, props.unit)}</text>}
                </g>
              )}
              {s.values.map((v, i) =>
                v === null || isNaN(v as any) ? null : (
                  <circle key={i} cx={px(i)} cy={py(v as number)} r={hIdx === i ? 4.5 : 2.2}
                    fill={colors[si % 4]} stroke={hIdx === i ? "var(--surface)" : "none"} strokeWidth={1.5}
                    opacity={hIdx === -1 || hIdx === i ? 1 : 0.5} style={{ transition: "r .12s ease, opacity .12s ease" }} />
                )
              )}
            </g>
          );
        })}
        {x.map((lab, i) =>
          i !== dropI && (i % stepX === 0 || i === x.length - 1) ? (() => {
            const isLast = i === x.length - 1;
            return (
              <text key={i} x={isLast ? Math.min(px(i) + 6, W - 2) : px(i)} y={H - 8} fontSize={11}
                fill={hIdx === i ? "var(--text)" : "var(--text-dim)"} fontWeight={hIdx === i ? 700 : 500}
                textAnchor={isLast ? "end" : "middle"}>{String(lab).slice(0, 11)}</text>
            );
          })() : null
        )}
      </svg>
      <div className="row" style={{ gap: 16, marginTop: 6, fontSize: 11.5, color: "var(--text-dim)", marginLeft: 56 }}>
        {series.map((s, i) => (
          <span key={i} className="row" style={{ gap: 6 }}>
            <span style={{ width: 18, height: 3, borderRadius: 2, background: colors[i % 4], display: "inline-block" }} />
            {s.name}
            {s.dashed ? " (dashed = forecast)" : ""}
          </span>
        ))}
      </div>
      {tipEl}
    </div>
  );
}
// ---------------------------------------------------------------- DonutChart

export function DonutChart(props: { labels: string[]; values: number[]; unit?: string; pie?: boolean }) {
  const { show, hide, tipEl } = useTooltip();
  const { labels, values } = props;
  const total = values.reduce((a, b) => a + b, 0);
  if (!total) return <div className="empty"><div className="em-icon"><Icon name="donut" size={38} /></div>No share data</div>;
  const colors = ["#6366f1", "#22d3ee", "#8b5cf6", "#34d399", "#fbbf24", "#f87171", "#60a5fa", "#a855f7"];
  const R = 15.9155; // circumference 100 for percentage math
  let acc = 0;
  const arcs = values.map((v, i) => {
    const frac = v / total;
    const arc = { i, frac, offset: acc, v };
    acc += frac;
    return arc;
  });
  return (
    <div className="row-between" style={{ alignItems: "center", gap: 18 }} onMouseLeave={hide}>
      <svg viewBox={props.pie ? "0 0 64 64" : "0 0 42 42"} style={{ width: 190, height: 190, flexShrink: 0 }}>
        <circle cx={props.pie ? 32 : 21} cy={props.pie ? 32 : 21} r={R} fill="none" stroke="var(--grid)" strokeWidth={props.pie ? 31.4 : 5.5} />
        {arcs.map((a, i) => (
          <circle
            key={i} className="donut-arc" style={{ animationDelay: `${i * 90}ms` }}
            cx={props.pie ? 32 : 21} cy={props.pie ? 32 : 21} r={R} fill="none"
            stroke={colors[i % colors.length]} strokeWidth={props.pie ? 31.4 : 5.5} strokeLinecap="butt"
            strokeDasharray={`${a.frac * 100} ${100 - a.frac * 100}`}
            strokeDashoffset={25 - a.offset * 100}
            transform="rotate(0 21 21)"
            onMouseMove={(e: any) => show(e, labels[a.i], `${fmtNum(a.v, props.unit)} · ${Math.round(a.frac * 100)}%`)}
          />
        ))}
        {!props.pie && (
          <React.Fragment>
            <text x="21" y="20" fontSize={4.6} fill="var(--text)" textAnchor="middle" fontWeight="800">{fmtNum(total, props.unit)}</text>
            <text x="21" y="25" fontSize={2.3} fill="var(--text-faint)" textAnchor="middle" letterSpacing="0.5">TOTAL</text>
          </React.Fragment>
        )}
      </svg>
      <div style={{ flex: 1, minWidth: 170 }}>
        {arcs.map((a, i) => (
          <div key={i} className="row-between" style={{ padding: "5px 0", fontSize: 12.5, borderBottom: "1px solid var(--tint)" }}>
            <span className="row" style={{ gap: 8 }}>
              <span style={{ width: 10, height: 10, borderRadius: 3, background: colors[i % colors.length] }} />
              {String(labels[a.i]).slice(0, 22)}
            </span>
            <span className="num" style={{ color: "var(--text-dim)" }}>{fmtNum(a.v, props.unit)} · {Math.round(a.frac * 100)}%</span>
          </div>
        ))}
      </div>
      {tipEl}
    </div>
  );
}

// ---------------------------------------------------------------- ScoreGauge

export function ScoreGauge(props: { score: number; label?: string }) {
  const [shown, setShown] = useState(0);
  useEffect(() => {
    const t = setTimeout(() => setShown(props.score), 120);
    return () => clearTimeout(t);
  }, [props.score]);
  const color = props.score >= 85 ? "#34d399" : props.score >= 60 ? "#fbbf24" : "#f87171";
  const r = 50, c = 2 * Math.PI * r;
  const off = c * (1 - shown / 100);
  return (
    <div style={{ textAlign: "center" }}>
      <svg viewBox="0 0 120 120" style={{ width: 170, height: 170, margin: "0 auto" }}>
        <circle cx="60" cy="60" r={r} fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth={9} />
        <circle
          cx="60" cy="60" r={r} fill="none" stroke={color} strokeWidth={9} strokeLinecap="round"
          className="gauge-arc" strokeDashoffset={off}
          transform="rotate(-90 60 60)"
        />
        <text x="60" y="58" fontSize={30} fontWeight="800" fill="var(--text)" textAnchor="middle">{Math.round(shown)}</text>
        <text x="60" y="76" fontSize={8.5} fill="var(--text-faint)" textAnchor="middle" letterSpacing={1.5}>{props.label || "QUALITY SCORE"}</text>
      </svg>
    </div>
  );
}

// ---------------------------------------------------------------- AnimatedNumber

export function AnimatedNumber(props: { value: number; unit?: string; prefix?: string; decimals?: number }) {
  const [disp, setDisp] = useState(0);
  const raf = useRef<number>(0);
  useEffect(() => {
    const start = performance.now();
    const from = disp;
    const to = props.value;
    const dur = 900;
    const step = (t: number) => {
      const p = Math.min((t - start) / dur, 1);
      const eased = 1 - Math.pow(1 - p, 3);
      setDisp(from + (to - from) * eased);
      if (p < 1) raf.current = requestAnimationFrame(step);
    };
    raf.current = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf.current);
  }, [props.value]);
  const d = props.decimals ?? (Math.abs(props.value) >= 100 ? 0 : 1);
  return <span className="num-inner">{props.prefix}{disp.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: 0 })}{props.unit ? <span className="unit">{props.unit}</span> : null}</span>;
}

// ---------------------------------------------------------------- chart heuristics

export interface Col { name: string; type: string }
export type Row = Record<string, any>;

export function isNum(c: Col): boolean {
  return /int|float|double|decimal|number/i.test(c.type);
}

export function pickDimensions(cols: Col[], rows: Row[]) {
  const numeric = cols.filter(isNum);
  const strings = cols.filter((c) => !isNum(c));
  let timeCol = cols.find((c) => /time|date|month|year|period/i.test(c.name));
  if (!timeCol) {
    const cand = strings.find((c) => {
      const sample = rows.slice(0, 30).map((r) => r[c.name]).filter((v) => v !== null && v !== undefined);
      if (!sample.length) return false;
      const ok = sample.filter((v) => !isNaN(new Date(String(v)).getTime())).length;
      return ok / sample.length > 0.7;
    });
    timeCol = cand || undefined;
  }
  const magnitude = (c: Col) => rows.reduce((a, r) => a + Math.abs(Number(r[c.name]) || 0), 0);
  const yCol = numeric.length
    ? numeric.reduce((best, c) => (magnitude(c) > magnitude(best) ? c : best), numeric[0])
    : null;
  const group = strings.find((c) => new Set(rows.slice(0, 200).map((r) => String(r[c.name]))).size <= 20) || strings[0];
  return { timeCol, yCol, group };
}

// ---------------------------------------------------------------- RankedBars (horizontal ranking)

export function RankedBars(props: { data: { label: string; value: number }[]; unit?: string }) {
  const { show, hide, tipEl } = useTooltip();
  const data = props.data || [];
  if (!data.length) return <div className="empty"><div className="em-icon"><Icon name="barchart" size={38} /></div>No data to rank</div>;
  const max = Math.max(...data.map((d) => Math.abs(d.value)), 0.000001);
  const total = data.reduce((a, b) => a + Math.abs(b.value), 0);
  return (
    <div onMouseLeave={hide} style={{ paddingTop: 4 }}>
      {data.map((d, i) => {
        const share = total ? (Math.abs(d.value) / total) * 100 : 0;
        const w = Math.max((Math.abs(d.value) / max) * 100, 1.5);
        return (
          <div key={i} className="rank-row" style={{ animation: `itemIn 0.55s ${i * 0.05}s cubic-bezier(0.22,1,0.36,1) backwards` }}>
            <div className="rank-idx num">{i + 1}</div>
            <div className="rank-label" title={String(d.label)}>{String(d.label).slice(0, 20)}</div>
            <div className="rank-track">
              <div
                className="rank-bar"
                style={{ width: `${w}%` }}
                onMouseMove={(e: any) => show(e, String(d.label), `${fmtNum(d.value, props.unit)} · ${share.toFixed(1)}% of total`)}
              />
            </div>
            <div className="rank-val num">{fmtNum(d.value, props.unit)}</div>
          </div>
        );
      })}
      {tipEl}
    </div>
  );
}
