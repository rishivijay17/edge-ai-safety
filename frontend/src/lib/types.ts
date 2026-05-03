export interface Incident {
  id: number;
  timestamp: string;
  track_id: number | null;
  violation_types: string[];
  risk_score: number;
  confidence: number;
  bbox: [number, number, number, number] | null;
  frame_path: string | null;
  llm_summary: string | null;
}

export interface Stats {
  total_incidents: number;
  last_24h: number;
  average_risk_score: number;
  violation_type_counts: Record<string, number>;
}

export interface Zone {
  id: string;
  name: string;
  polygon: [number, number][];
  type: string;
}

export type LiveEvent =
  | { type: "incident"; track_id: number | null; risk_score: number; violations: string[]; timestamp: string; frame_path: string }
  | { type: "risk_update"; track_id: number | null; risk_score: number; violations: string[]; timestamp: string }
  | { type: "ping" };
