import { useEffect, useState } from "react";
import { fetchStats } from "../lib/api";
import type { Stats } from "../lib/types";

export function useStats(refreshInterval = 5000) {
  const [stats, setStats] = useState<Stats | null>(null);
  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const data = await fetchStats();
        if (alive) setStats(data);
      } catch (e) {
        console.error("[useStats]", e);
      }
    };
    load();
    const id = setInterval(load, refreshInterval);
    return () => { alive = false; clearInterval(id); };
  }, [refreshInterval]);
  return stats;
}
