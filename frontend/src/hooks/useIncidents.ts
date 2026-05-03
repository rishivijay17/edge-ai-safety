import { useEffect, useState } from "react";
import { fetchIncidents } from "../lib/api";
import type { Incident } from "../lib/types";

export function useIncidents(refreshInterval = 5000) {
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const data = await fetchIncidents(50, 0);
        if (alive) setIncidents(data.incidents || []);
      } catch (e) {
        console.error("[useIncidents]", e);
      } finally {
        if (alive) setLoading(false);
      }
    };
    load();
    const id = setInterval(load, refreshInterval);
    return () => { alive = false; clearInterval(id); };
  }, [refreshInterval]);
  return { incidents, loading };
}
