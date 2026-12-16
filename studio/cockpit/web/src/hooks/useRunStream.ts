import { useEffect, useRef, useState } from "react";

export function useRunStream(
  threadId: string | null,
  isRunning: boolean,
  onSnapshot: () => void,
): { liveEvents: string[] } {
  const [liveEvents, setLiveEvents] = useState<string[]>([]);
  const cbRef = useRef(onSnapshot);
  cbRef.current = onSnapshot;

  useEffect(() => {
    setLiveEvents([]);
    if (!threadId || !isRunning) return;

    let closed = false;
    const pollTimer = window.setInterval(() => {
      if (!closed) cbRef.current();
    }, 2500);

    const es = new EventSource(`/api/runs/${encodeURIComponent(threadId)}/stream`);
    es.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        const line = msg.event || msg.message || msg.node || JSON.stringify(msg);
        setLiveEvents((prev) => [...prev.slice(-150), String(line)]);
      } catch {
        setLiveEvents((prev) => [...prev.slice(-150), ev.data]);
      }
      cbRef.current();
    };
    es.onerror = () => {
      es.close();
      if (!closed) cbRef.current();
    };

    return () => {
      closed = true;
      window.clearInterval(pollTimer);
      es.close();
    };
  }, [threadId, isRunning]);

  return { liveEvents };
}
