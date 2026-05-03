const API_BASE = "http://localhost:8000";

export const STREAM_URL = `${API_BASE}/api/stream`;

export async function fetchIncidents(limit = 50, offset = 0) {
  const res = await fetch(`${API_BASE}/api/incidents?limit=${limit}&offset=${offset}`);
  if (!res.ok) throw new Error("Failed to fetch incidents");
  return res.json();
}

export async function fetchStats() {
  const res = await fetch(`${API_BASE}/api/stats`);
  if (!res.ok) throw new Error("Failed to fetch stats");
  return res.json();
}

export async function fetchZones() {
  const res = await fetch(`${API_BASE}/api/zones`);
  if (!res.ok) throw new Error("Failed to fetch zones");
  return res.json();
}

export function getSnapshotUrl(incidentId: number) {
  return `${API_BASE}/api/incidents/${incidentId}/snapshot`;
}

export const WS_URL = "ws://localhost:8000/api/ws/events";
