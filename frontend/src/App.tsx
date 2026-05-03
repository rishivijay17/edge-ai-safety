import { useState, useEffect, useMemo, useRef, useCallback } from "react";
import { useStats } from "./hooks/useStats";
import { useIncidents } from "./hooks/useIncidents";
import { useLiveEvents } from "./hooks/useLiveEvents";
import { STREAM_URL, getSnapshotUrl } from "./lib/api";
import type { LiveEvent } from "./lib/types";
import { BarChart, Bar, XAxis, YAxis, Tooltip, Legend, ResponsiveContainer } from "recharts";

// ─── types & helpers ──────────────────────────────────────────────────────────

type AlertEvent = Exclude<LiveEvent, { type: "ping" }>;

const V_META: Record<string, { stroke: string; dot: string; label: string; badge: string }> = {
  no_helmet:       { stroke: "#ef4444", dot: "bg-red-500",    label: "No Helmet",       badge: "bg-red-950/40 text-red-400 border-red-500/30" },
  no_vest:         { stroke: "#f97316", dot: "bg-orange-500", label: "No Vest",          badge: "bg-orange-950/40 text-orange-400 border-orange-500/30" },
  restricted_zone: { stroke: "#22d3ee", dot: "bg-cyan-400",   label: "Restricted Zone",  badge: "bg-cyan-950/40 text-cyan-400 border-cyan-500/30" },
  unsafe_posture:  { stroke: "#f59e0b", dot: "bg-amber-500",  label: "Unsafe Posture",   badge: "bg-slate-800 text-slate-400 border-slate-700" },
  fall_detected:   { stroke: "#94a3b8", dot: "bg-slate-400",  label: "Fall",             badge: "bg-red-950/40 text-red-400 border-red-500/30" },
};

function riskTheme(s: number) {
  if (s >= 60) return { border: "border-red-500/50",   bg: "bg-red-950/20",   hover: "hover:bg-red-950/30",   text: "text-red-400",   bar: "bg-red-500" };
  if (s >= 30) return { border: "border-amber-500/50", bg: "bg-amber-950/20", hover: "hover:bg-amber-950/30", text: "text-amber-400", bar: "bg-amber-500" };
  return             { border: "border-green-500/50",  bg: "bg-green-950/20", hover: "hover:bg-green-950/30", text: "text-green-400", bar: "bg-green-500" };
}

function riskBarCls(s: number) {
  if (s >= 60) return "bg-red-500";
  if (s >= 30) return "bg-amber-500";
  return "bg-cyan-400";
}

function badgeCls(v: string) {
  const solid: Record<string, string> = {
    no_helmet:       "bg-red-500 text-white",
    no_vest:         "bg-amber-500 text-slate-950",
    restricted_zone: "bg-cyan-500 text-slate-950",
    unsafe_posture:  "bg-orange-500 text-white",
    fall_detected:   "bg-red-700 text-white",
  };
  return solid[v] ?? "bg-slate-600 text-white";
}
function violationLbl(v: string) { return V_META[v]?.label ?? v.replace(/_/g, " ").toUpperCase(); }
function workerLbl(id: number | null) { return id !== null ? `W-${String(id).padStart(2, "0")}` : "—"; }
function fmtTime(ts: string) { const t = ts.split("T")[1] ?? ts; return t.slice(0, 8); }
function fmtFull(ts: string) { const t = ts.split("T")[1] ?? ts; return t.slice(0, 10); }

interface DonutSeg { key: string; label: string; pct: number; offset: number; stroke: string; dot: string }

function computeDonut(counts: Record<string, number>): DonutSeg[] {
  const entries = Object.entries(counts).filter(([, v]) => v > 0);
  const total = entries.reduce((s, [, v]) => s + v, 0);
  if (!total) return [];
  let offset = 0;
  return entries.map(([key, count]) => {
    const pct = (count / total) * 100;
    const m = V_META[key] ?? { stroke: "#6b7280", dot: "bg-gray-500", label: key.replace(/_/g, " ") };
    const seg: DonutSeg = { key, label: `${m.label} (${Math.round(pct)}%)`, pct, offset, stroke: m.stroke, dot: m.dot };
    offset += pct;
    return seg;
  });
}

// ─── audio alert (Web Audio API — no external files) ─────────────────────────

function playRestrictedZoneAlert() {
  try {
    const ctx = new (window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext)();
    const playBeep = (freq: number, start: number, duration: number) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.frequency.value = freq;
      osc.type = "sine";
      gain.gain.setValueAtTime(0, ctx.currentTime + start);
      gain.gain.linearRampToValueAtTime(0.4, ctx.currentTime + start + 0.01);
      gain.gain.linearRampToValueAtTime(0, ctx.currentTime + start + duration);
      osc.start(ctx.currentTime + start);
      osc.stop(ctx.currentTime + start + duration + 0.05);
    };
    // Three urgent descending beeps
    playBeep(880, 0,    0.15);
    playBeep(880, 0.2,  0.15);
    playBeep(660, 0.4,  0.3);
  } catch (e) {
    console.warn("[audio] Web Audio API not available", e);
  }
}

// ─── component ────────────────────────────────────────────────────────────────

export default function App() {
  const stats                    = useStats(5000);
  const { incidents, loading }   = useIncidents(5000);
  const { events, connected }    = useLiveEvents();

  const [clock, setClock]        = useState("--:--:--");
  const [streamErr, setStreamErr]= useState(false);
  const [filterText, setFilterText] = useState("");

  // Audio alert: track last alerted event to avoid re-playing same one
  const lastAlertedRef = useRef<string>("");

  useEffect(() => {
    const tick = () => setClock(new Date().toLocaleTimeString("en-US", { hour12: false }));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, []);

  // Watch for restricted_zone violations and play audio alert
  useEffect(() => {
    if (events.length === 0) return;
    const latest = events[0];
    if (latest.type === "ping") return;
    const key = latest.timestamp + latest.track_id;
    if (key === lastAlertedRef.current) return;
    if (latest.violations?.includes("restricted_zone")) {
      lastAlertedRef.current = key;
      playRestrictedZoneAlert();
    }
  }, [events]);

  const activeAlerts = useMemo(() => {
  return events
    .filter((e): e is AlertEvent => e.type !== "ping")
    .filter((e) => {
      // Backend sends UTC timestamps, compare in UTC
      const eventTime = new Date(e.timestamp + "Z").getTime();
      return Date.now() - eventTime < 30_000;
    })
    .slice(0, 8);
}, [events]);

const activeWorkers = useMemo(() => {
  const ids = new Set(
    events
      .filter((e): e is AlertEvent => e.type !== "ping")
      .filter((e) => {
        const eventTime = new Date(e.timestamp + "Z").getTime();
        return Date.now() - eventTime < 30_000;
      })
      .map((e) => e.track_id)
      .filter((id): id is number => id !== null)
  );
  return ids.size > 0 ? ids.size : "—";
}, [events]);

  const donutSegs = useMemo(() => computeDonut(stats?.violation_type_counts ?? {}), [stats]);
  const totalViol = useMemo(
    () => Object.values(stats?.violation_type_counts ?? {}).reduce((s, v) => s + v, 0),
    [stats]
  );

  // ── Filter incidents by text ──────────────────────────────────────────────
  const filteredIncidents = useMemo(() => {
    if (!filterText.trim()) return incidents;
    const search = filterText.toLowerCase().trim();
    return incidents.filter((inc) => {
      const workerMatch = inc.track_id !== null
        ? `worker #${inc.track_id}`.includes(search) || `w-${String(inc.track_id).padStart(2, "0")}`.includes(search)
        : false;
      const idMatch = String(inc.id).includes(search);
      const typeMatch = inc.violation_types.some((t) => t.toLowerCase().includes(search) || violationLbl(t).toLowerCase().includes(search));
      const summaryMatch = inc.llm_summary ? inc.llm_summary.toLowerCase().includes(search) : false;
      return workerMatch || idMatch || typeMatch || summaryMatch;
    });
  }, [incidents, filterText]);

  // ── Export CSV ────────────────────────────────────────────────────────────
  const exportReport = useCallback(() => {
    const data = filteredIncidents.length > 0 ? filteredIncidents : incidents;
    if (data.length === 0) {
      alert("No incidents to export.");
      return;
    }
    const headers = ["ID", "Timestamp", "Worker", "Violation Types", "Risk Score", "AI Summary"];
    const rows = data.map((inc) => [
      inc.id,
      inc.timestamp,
      inc.track_id !== null ? `Worker #${inc.track_id}` : "Unknown",
      inc.violation_types.map((v) => violationLbl(v)).join(" | "),
      inc.risk_score.toFixed(1),
      inc.llm_summary ?? "—",
    ]);
    const csvContent = [
      headers.join(","),
      ...rows.map((row) =>
        row.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(",")
      ),
    ].join("\n");
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `safety_incidents_${new Date().toISOString().split("T")[0]}.csv`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }, [filteredIncidents, incidents]);

  return (
    <div className="bg-surface-container-lowest text-on-surface font-body-md min-h-screen">

      {/* ── TopAppBar ──────────────────────────────────────────────────────── */}
      <header className="fixed top-0 left-0 w-full z-50 flex justify-between items-center px-6 h-14 bg-slate-950/90 backdrop-blur-md border-b border-slate-800">
        <div className="flex items-center gap-4">
          <div className="text-lg font-black tracking-tighter text-cyan-400 flex items-center gap-2 font-headline-sm">
            <span className="material-symbols-outlined" style={{ fontVariationSettings: "'FILL' 1" }}>security</span>
            Edge-AI Industrial Safety
          </div>
          <span className="font-display-mono text-[10px] text-slate-500 bg-slate-900 px-1.5 py-0.5 border border-slate-800">v0.1.0</span>
        </div>
        <div className="hidden md:flex items-center gap-2 px-4 py-1 bg-slate-900 border border-slate-800 rounded-full">
          <span className="w-2 h-2 rounded-full bg-green-500 animate-pulse-dot" />
          <span className="font-label-caps text-[10px] text-on-surface-variant uppercase tracking-[0.1em]">● LIVE MONITORING</span>
        </div>
        <div className="flex items-center gap-6">
          <div className="hidden lg:block font-display-mono text-cyan-400 text-sm tracking-widest">{clock}</div>
          <div className="flex items-center gap-3">
            <span className="material-symbols-outlined text-slate-400 cursor-pointer hover:text-cyan-400 transition-colors">settings</span>
            <span className="material-symbols-outlined text-slate-400 cursor-pointer hover:text-cyan-400 transition-colors">notifications_active</span>
            <div className="w-8 h-8 rounded-full border border-cyan-400/30 overflow-hidden bg-slate-800 flex items-center justify-center">
              <span className="material-symbols-outlined text-slate-400 text-sm">person</span>
            </div>
          </div>
        </div>
      </header>

      {/* ── Main ───────────────────────────────────────────────────────────── */}
      <main className="pt-20 pb-12 px-6 max-w-[1600px] mx-auto space-y-6">

        {/* Hero Row: 65 / 35 */}
        <div className="grid grid-cols-1 lg:grid-cols-10 gap-4">

          {/* Live Camera Feed */}
          <div className="lg:col-span-7 bg-surface-container border border-outline-variant rounded-sm overflow-hidden flex flex-col">
            <div className="p-3 border-b border-outline-variant flex justify-between items-center bg-surface-container-high">
              <div className="flex items-center gap-2">
                <span className="material-symbols-outlined text-cyan-400 text-sm">videocam</span>
                <h2 className="font-headline-sm text-sm uppercase tracking-wider">Live Camera Feed</h2>
                {/* FIXED: removed "Factory Floor A" */}
                <span className="font-display-mono text-[10px] text-slate-500">CAM-01</span>
              </div>
              <div className="flex gap-1">
                {(["pause", "photo_camera", "fullscreen", "switch_video"] as const).map((icon) => (
                  <button key={icon} className="p-1 hover:bg-slate-800 transition-colors">
                    <span className="material-symbols-outlined text-xs">{icon}</span>
                  </button>
                ))}
              </div>
            </div>
            <div className="relative flex-grow bg-black overflow-hidden" style={{ aspectRatio: "16/9" }}>
              {streamErr ? (
                <div className="flex flex-col items-center justify-center h-full py-16 text-slate-500">
                  <span className="material-symbols-outlined text-4xl mb-3">videocam_off</span>
                  <p className="font-display-mono text-sm">Stream unavailable</p>
                  <p className="font-display-mono text-xs mt-1 text-slate-600">Ensure backend is running on :8000</p>
                  <button
                    className="mt-4 px-3 py-1 bg-cyan-400 text-slate-950 text-xs font-bold font-label-caps"
                    onClick={() => setStreamErr(false)}
                  >
                    RETRY
                  </button>
                </div>
              ) : (
                <img
                  src={STREAM_URL}
                  alt="Live PPE detection feed"
                  className="w-full h-full object-contain"
                  onError={() => setStreamErr(true)}
                />
              )}
              {/* Overlay strip */}
              <div className="absolute bottom-0 left-0 w-full bg-slate-950/80 backdrop-blur-sm border-t border-slate-800 px-4 py-1 flex justify-between">
                <div className="font-display-mono text-[10px] text-cyan-400">
                  Workers: <span className="text-white">{activeWorkers}</span>
                  &nbsp;|&nbsp;Alerts: <span className="text-white">{activeAlerts.length}</span>
                </div>
                <div className="font-display-mono text-[10px] text-slate-400">ENCODER: MJPEG | localhost:8000</div>
              </div>
            </div>
          </div>

          {/* Anomaly Alerts */}
<div className="lg:col-span-3 bg-surface-container border border-outline-variant rounded-sm flex flex-col min-h-[400px]">
  <div className="p-3 border-b border-outline-variant flex justify-between items-center bg-surface-container-high">
    <div className="flex items-center gap-2">
      <span className="material-symbols-outlined text-amber-400 text-sm">crisis_alert</span>
      <h2 className="font-headline-sm text-sm uppercase tracking-wider">Anomaly Alerts</h2>
    </div>
    {activeAlerts.length > 0
      ? <span className="font-display-mono text-xs bg-red-500 text-white px-2 py-0.5 rounded-full font-bold">
          {activeAlerts.length} ACTIVE
        </span>
      : <span className="font-display-mono text-xs bg-green-500/20 text-green-400 px-2 py-0.5 rounded-full">
          CLEAR
        </span>
    }
  </div>
  <div className="p-2 space-y-2 overflow-y-auto no-scrollbar flex-1 max-h-[600px]">
    {activeAlerts.length === 0 && (
      <div className="flex flex-col items-center justify-center py-10 text-slate-600">
        <span className="material-symbols-outlined text-3xl mb-2">shield</span>
        <p className="font-display-mono text-xs">No active alerts</p>
        <p className="font-display-mono text-[10px] mt-1 text-slate-700">
          {connected ? "Monitoring live…" : "Reconnecting…"}
        </p>
      </div>
    )}
    {activeAlerts.map((a, i) => {
      const t = riskTheme(a.risk_score);
      const isZoneAlert = a.violations?.includes("restricted_zone");
      const score = (a.risk_score / 100).toFixed(2);

      const descriptionMap: Record<string, string> = {
        no_helmet:       "Worker detected without required head protection (hardhat)",
        no_vest:         "Worker detected without high-visibility safety vest",
        restricted_zone: "Unauthorized entry into restricted zone detected",
        unsafe_posture:  "Unsafe ergonomic posture — back bend exceeds safe threshold",
        fall_detected:   "Potential fall or collapse event detected",
      };

      const description = a.violations?.length > 1
        ? `Multiple violations: ${a.violations.map((v: string) => violationLbl(v)).join(" + ")}`
        : descriptionMap[a.violations?.[0] ?? ""] ?? violationLbl(a.violations?.[0] ?? "");

      return (
        <div
          key={i}
          className={`p-3 ${t.bg} border ${t.border} rounded-sm cursor-pointer ${t.hover} transition-all relative group ${isZoneAlert ? "ring-1 ring-red-500/60" : ""}`}
        >
          {/* Header row: worker ID + score */}
          <div className="flex justify-between items-center mb-1">
            <div className="flex items-center gap-2">
              {isZoneAlert && (
                <span className="material-symbols-outlined text-red-400 text-xs animate-pulse">crisis_alert</span>
              )}
              <span className={`font-label-caps ${t.text} text-[10px] font-bold`}>
                {a.track_id !== null ? `W${String(a.track_id).padStart(3, "0")}` : "UNKNOWN"}
              </span>
            </div>
            <span className={`font-display-mono text-[10px] font-bold ${t.text}`}>
              Score: {score}
            </span>
          </div>

          {/* Plain English description */}
          <p className="text-[10px] text-slate-300 mb-2 leading-relaxed">{description}</p>

          {/* Bottom row: timestamp + violation badges */}
          <div className="flex justify-between items-center">
            <span className="font-display-mono text-[9px] text-slate-600">
              {fmtTime(a.timestamp)}
            </span>
            <div className="flex gap-1 flex-wrap justify-end">
              {a.violations?.map((v: string) => (
                <span
                  key={v}
                  className={`px-1.5 py-0.5 text-[8px] uppercase font-bold rounded-sm ${badgeCls(v)}`}
                >
                  {violationLbl(v)}
                </span>
              ))}
            </div>
          </div>

          {/* Risk bar */}
          <div className="mt-2 flex items-center gap-2">
            <div className="flex-1 bg-slate-800 h-1 rounded-full overflow-hidden">
              <div
                className={`${t.bar} h-full transition-all`}
                style={{ width: `${Math.min(a.risk_score, 100)}%` }}
              />
            </div>
            <span className={`font-display-mono text-[9px] ${t.text}`}>
              {Math.round(a.risk_score)}%
            </span>
          </div>

          <div className="absolute inset-0 bg-white/5 opacity-0 group-hover:opacity-100 transition-opacity rounded-sm pointer-events-none" />
        </div>
      );
    })}
  </div>
</div>
</div>

        {/* Stats Row */}
        {/* Stats Row */}
<div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">

  {/* Workers Detected */}
  <div className="bg-surface-container p-4 border border-outline-variant flex flex-col gap-1">
    <div className="flex justify-between items-start">
      <span className="font-label-caps text-[10px] text-slate-500 uppercase tracking-widest">Workers Detected</span>
      <span className="text-[9px] px-2 py-0.5 bg-cyan-400 text-slate-950 font-bold">LIVE</span>
    </div>
    <span className="font-display-mono text-3xl text-white mt-1">{activeWorkers}</span>
    <span className="font-display-mono text-[10px] text-slate-500">currently in monitored zones</span>
    <div className="h-1 w-full bg-slate-800 mt-2">
      <div className="h-full bg-cyan-400 animate-pulse-dot" style={{ width: "100%" }} />
    </div>
  </div>

  {/* PPE Violations */}
  <div className="bg-surface-container p-4 border border-outline-variant flex flex-col gap-1">
    <div className="flex justify-between items-start">
      <span className="font-label-caps text-[10px] text-slate-500 uppercase tracking-widest">PPE Violations</span>
      {activeAlerts.filter(a => (a.violations ?? []).some((v: string) => v.includes("helmet") || v.includes("vest"))).length > 0
        ? <span className="text-[9px] px-2 py-0.5 bg-red-500 text-white font-bold">
            {activeAlerts.filter(a => a.violations?.some(v => v.includes("helmet") || v.includes("vest"))).length} ACTIVE
          </span>
        : <span className="text-[9px] px-2 py-0.5 bg-green-500/20 text-green-400 font-bold">CLEAR</span>
      }
    </div>
    <span className="font-display-mono text-3xl text-red-400 mt-1">
      {stats?.violation_type_counts
        ? (stats.violation_type_counts["no_helmet"] ?? 0) + (stats.violation_type_counts["no_vest"] ?? 0)
        : "—"}
    </span>
    <span className="font-display-mono text-[10px] text-slate-500">
      {[
        stats?.violation_type_counts?.["no_helmet"] ? `no helmet: ${stats.violation_type_counts["no_helmet"]}` : null,
        stats?.violation_type_counts?.["no_vest"] ? `no vest: ${stats.violation_type_counts["no_vest"]}` : null,
      ].filter(Boolean).join(" · ") || "no violations recorded"}
    </span>
    <div className="h-1 w-full bg-slate-800 mt-2">
      <div className="h-full bg-red-500"
        style={{ width: `${Math.min(((stats?.violation_type_counts?.["no_helmet"] ?? 0) + (stats?.violation_type_counts?.["no_vest"] ?? 0)) * 5, 100)}%` }} />
    </div>
  </div>

  {/* Safe Workers */}
  <div className="bg-surface-container p-4 border border-outline-variant flex flex-col gap-1">
    <div className="flex justify-between items-start">
      <span className="font-label-caps text-[10px] text-slate-500 uppercase tracking-widest">Safe Workers</span>
      <span className="text-[9px] px-2 py-0.5 bg-green-500/20 text-green-400 font-bold">NOMINAL</span>
    </div>
    <span className="font-display-mono text-3xl text-green-400 mt-1">
      {typeof activeWorkers === "number"
        ? Math.max(0, activeWorkers - activeAlerts.filter(a => a.violations?.length > 0).length)
        : "—"}
    </span>
    <span className="font-display-mono text-[10px] text-slate-500">all PPE compliant</span>
    <div className="h-1 w-full bg-slate-800 mt-2">
      <div className="h-full bg-green-500" style={{ width: "100%" }} />
    </div>
  </div>

  {/* Risk Index */}
  <div className="bg-surface-container p-4 border border-outline-variant flex flex-col gap-1">
    <div className="flex justify-between items-start">
      <span className="font-label-caps text-[10px] text-slate-500 uppercase tracking-widest">Risk Index</span>
      {(() => {
        const score = stats?.average_risk_score ?? 0;
        if (score >= 60) return <span className="text-[9px] px-2 py-0.5 bg-red-500 text-white font-bold">HIGH</span>;
        if (score >= 30) return <span className="text-[9px] px-2 py-0.5 bg-amber-500 text-slate-950 font-bold">ELEVATED</span>;
        return <span className="text-[9px] px-2 py-0.5 bg-green-500/20 text-green-400 font-bold">LOW</span>;
      })()}
    </div>
    <span className={`font-display-mono text-3xl mt-1 ${
      (stats?.average_risk_score ?? 0) >= 60 ? "text-red-400" :
      (stats?.average_risk_score ?? 0) >= 30 ? "text-amber-400" : "text-green-400"
    }`}>
      {stats ? (stats.average_risk_score / 100).toFixed(2) : "—"}
    </span>
    <span className="font-display-mono text-[10px] text-slate-500">
      threshold 0.25 · {(stats?.average_risk_score ?? 0) >= 25 ? "elevated" : "nominal"}
    </span>
    <div className="h-1 w-full bg-slate-800 mt-2">
      <div className={`h-full ${(stats?.average_risk_score ?? 0) >= 60 ? "bg-red-500" : (stats?.average_risk_score ?? 0) >= 30 ? "bg-amber-500" : "bg-green-500"}`}
        style={{ width: `${Math.min(stats?.average_risk_score ?? 0, 100)}%` }} />
    </div>
  </div>

</div>

        {/* Analytics Row */}
<div className="grid grid-cols-1 lg:grid-cols-2 gap-4">

  {/* Violation Breakdown Donut — unchanged */}
  <div className="bg-surface-container border border-outline-variant p-4">
    <h3 className="font-label-caps text-slate-500 uppercase tracking-widest text-[10px] mb-4">Violation Breakdown</h3>
    <div className="flex items-center gap-8">
      <div className="relative w-32 h-32 flex-shrink-0">
        <svg className="w-full h-full -rotate-90" viewBox="0 0 36 36">
          <path d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
            fill="none" stroke="#1e293b" strokeWidth="4" />
          {donutSegs.length > 0 ? donutSegs.map((seg) => (
            <path key={seg.key}
              d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
              fill="none" stroke={seg.stroke} strokeWidth="4"
              strokeDasharray={`${seg.pct} 100`} strokeDashoffset={-seg.offset} />
          )) : (
            <path d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
              fill="none" stroke="#334155" strokeWidth="4" strokeDasharray="100 100" />
          )}
        </svg>
        <div className="absolute inset-0 flex items-center justify-center font-display-mono text-xl text-white">
          {totalViol || "—"}
        </div>
      </div>
      <div className="grid grid-cols-2 gap-x-6 gap-y-2 flex-grow">
        {donutSegs.length > 0 ? donutSegs.map((seg) => (
          <div key={seg.key} className="flex items-center gap-2">
            <div className={`w-2 h-2 flex-shrink-0 ${seg.dot}`} />
            <span className="text-xs text-slate-400">{seg.label}</span>
          </div>
        )) : (
          <p className="col-span-2 text-xs text-slate-600">No violation data yet</p>
        )}
      </div>
    </div>
  </div>

  {/* 7-Day Violation Trend — real bar chart */}
  <div className="bg-surface-container border border-outline-variant p-4">
    <div className="flex justify-between items-center mb-4">
      <h3 className="font-label-caps text-slate-500 uppercase tracking-widest text-[10px]">
        7-Day Violation Trend
      </h3>
      <div className="flex items-center gap-3 font-display-mono text-[9px]">
        <span className="flex items-center gap-1"><span className="w-2 h-2 bg-red-500 inline-block" /> PPE</span>
        <span className="flex items-center gap-1"><span className="w-2 h-2 bg-amber-500 inline-block" /> Posture</span>
        <span className="flex items-center gap-1"><span className="w-2 h-2 bg-cyan-400 inline-block" /> Zone</span>
      </div>
    </div>
    {(() => {
      const days: Record<string, { date: string; PPE: number; Posture: number; Zone: number }> = {};
      const now = new Date();
      for (let i = 6; i >= 0; i--) {
        const d = new Date(now);
        d.setDate(d.getDate() - i);
        const key = d.toISOString().split("T")[0];
        const label = d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
        days[key] = { date: label, PPE: 0, Posture: 0, Zone: 0 };
      }
      incidents.forEach((inc) => {
        const day = inc.timestamp.split("T")[0];
        if (!days[day]) return;
        inc.violation_types.forEach((v) => {
          if (v.includes("helmet") || v.includes("vest")) days[day].PPE++;
          else if (v.includes("posture") || v.includes("fall")) days[day].Posture++;
          else if (v.includes("zone")) days[day].Zone++;
        });
      });
      const chartData = Object.values(days);
      const hasData = chartData.some(d => d.PPE > 0 || d.Posture > 0 || d.Zone > 0);
      if (!hasData) {
        return (
          <div className="h-32 flex items-center justify-center text-slate-600 font-display-mono text-xs">
            No violation data yet — trigger some incidents to populate
          </div>
        );
      }
      return (
        <BarChart width={400} height={128} data={chartData} barSize={8} barGap={2}
          style={{ width: "100%" }}
          margin={{ top: 0, right: 0, left: -20, bottom: 0 }}>
          <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#64748b" }} axisLine={false} tickLine={false} />
          <YAxis tick={{ fontSize: 9, fill: "#64748b" }} axisLine={false} tickLine={false} allowDecimals={false} />
          <Tooltip
            contentStyle={{ background: "#0f172a", border: "1px solid #1e293b", fontSize: 10, color: "#e2e8f0" }}
            labelStyle={{ color: "#94a3b8" }}
            cursor={{ fill: "rgba(255,255,255,0.03)" }}
          />
          <Bar dataKey="PPE" fill="#ef4444" radius={[2, 2, 0, 0]} />
          <Bar dataKey="Posture" fill="#f59e0b" radius={[2, 2, 0, 0]} />
          <Bar dataKey="Zone" fill="#22d3ee" radius={[2, 2, 0, 0]} />
        </BarChart>
      );
    })()}
  </div>

</div>

        {/* Incident Log Table */}
        <div className="bg-surface-container border border-outline-variant rounded-sm overflow-hidden">
          <div className="p-3 bg-surface-container-high border-b border-outline-variant flex justify-between items-center">
            <div className="flex items-center gap-3">
              <h3 className="font-headline-sm text-sm uppercase tracking-wider">Incident Log</h3>
              {filterText && (
                <span className="font-display-mono text-[10px] text-cyan-400">
                  {filteredIncidents.length} / {incidents.length} shown
                </span>
              )}
            </div>
            <div className="flex items-center gap-4">
              <div className="relative">
                <span className="material-symbols-outlined absolute left-2 top-1/2 -translate-y-1/2 text-slate-500 text-sm">search</span>
                <input
                  className="bg-slate-950 border border-slate-800 text-[10px] pl-8 pr-4 py-1 focus:ring-1 focus:ring-cyan-400 outline-none w-48 text-slate-300 placeholder:text-slate-600"
                  placeholder="Filter ID/Worker/Type…"
                  type="text"
                  value={filterText}
                  onChange={(e) => setFilterText(e.target.value)}
                />
                {filterText && (
                  <button
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-500 hover:text-white"
                    onClick={() => setFilterText("")}
                  >
                    <span className="material-symbols-outlined text-xs">close</span>
                  </button>
                )}
              </div>
              <button
                onClick={exportReport}
                className="bg-cyan-400 text-slate-950 px-3 py-1 font-label-caps text-[10px] font-bold hover:bg-cyan-300 transition-colors"
              >
                EXPORT REPORT
              </button>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead className="bg-slate-950/50 text-[10px] font-label-caps text-slate-500 uppercase tracking-widest">
                <tr>
                  {["ID", "Timestamp", "Worker", "Violation Types", "Risk Score", "Snapshot", "AI Summary", ""].map((h) => (
                    <th key={h} className="p-3 border-b border-outline-variant">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="font-data-table text-xs">
                {loading && (
                  <tr>
                    <td colSpan={8} className="p-6 text-center text-slate-600 font-display-mono">Loading incidents…</td>
                  </tr>
                )}
                {!loading && filteredIncidents.length === 0 && (
                  <tr>
                    <td colSpan={8} className="p-6 text-center text-slate-600 font-display-mono">
                      {filterText ? `No incidents match "${filterText}"` : "No incidents recorded yet"}
                    </td>
                  </tr>
                )}
                {filteredIncidents.map((inc) => (
                  <tr key={inc.id} className="border-b border-outline-variant/30 hover:bg-slate-900/40 transition-colors">
                    <td className="p-3 text-cyan-400">#{inc.id}</td>
                    <td className="p-3 text-slate-400">{fmtFull(inc.timestamp)}</td>
                    <td className="p-3">
                      <span className="bg-slate-800 px-2 py-0.5 border border-slate-700">
                        {workerLbl(inc.track_id)}
                      </span>
                    </td>
                    <td className="p-3">
                      <div className="flex gap-1 flex-wrap">
                        {inc.violation_types.map((v) => (
                          <span key={v} className={`px-2 py-0.5 text-[9px] uppercase font-bold rounded-sm ${badgeCls(v)}`}>
                            {violationLbl(v)}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="p-3">
                      <div className="w-20 bg-slate-800 h-1.5 overflow-hidden">
                        <div className={`${riskBarCls(inc.risk_score)} h-full`}
                          style={{ width: `${Math.min(inc.risk_score, 100)}%` }} />
                      </div>
                      <span className="font-display-mono text-[10px] text-slate-500 mt-0.5 block">
                        {inc.risk_score.toFixed(1)}
                      </span>
                    </td>
                    <td className="p-3">
                      {inc.frame_path ? (
                        <img
                          className="w-10 h-6 object-cover border border-slate-700"
                          src={getSnapshotUrl(inc.id)}
                          alt={`Incident #${inc.id} snapshot`}
                        />
                      ) : (
                        <div className="w-10 h-6 bg-slate-800 border border-slate-700" />
                      )}
                    </td>
                    <td className="p-3 text-slate-500 max-w-xs">
                      <span className="line-clamp-2">{inc.llm_summary ?? "—"}</span>
                    </td>
                    <td className="p-3 text-right">
                      {inc.frame_path ? (
                        <a href={getSnapshotUrl(inc.id)} target="_blank" rel="noreferrer"
                          className="text-cyan-400 hover:underline">Review</a>
                      ) : (
                        <span className="text-slate-700 cursor-not-allowed">Review</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </main>

      {/* ── Footer ─────────────────────────────────────────────────────────── */}
      <footer className="fixed bottom-0 left-0 w-full z-50 flex justify-between items-center px-6 py-2 h-8 bg-slate-950 border-t border-slate-800">
        <div className="font-mono text-[10px] tracking-widest uppercase text-slate-500">
          System Health: <span className="text-green-500">NOMINAL</span>
        </div>
        <div className="flex gap-4">
          <div className="flex items-center gap-1 font-mono text-[10px] uppercase text-slate-500">
            Backend: <span className="text-cyan-400 ml-1">localhost:8000</span>
            <span className="text-green-500 ml-1">●</span>
          </div>
          <div className="flex items-center gap-1 font-mono text-[10px] uppercase text-slate-500">
            WebSocket:{" "}
            <span className={`ml-1 ${connected ? "text-cyan-400" : "text-red-400"}`}>
              {connected ? "connected" : "reconnecting"}
            </span>
            <span className={`ml-1 ${connected ? "text-green-500 animate-pulse-dot" : "text-red-500 animate-pulse"}`}>●</span>
          </div>
        </div>
        {/* FIXED: year + simplified text */}
        <div className="font-mono text-[10px] tracking-widest uppercase text-slate-500">
          © 2026 MIT-WPU Capstone Project
        </div>
      </footer>
    </div>
  );
}