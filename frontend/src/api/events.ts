import type { AuditEventItem } from "../types";

export type ConnectionStatus = "connected" | "reconnecting" | "disconnected";

export interface EventStreamOptions {
  initialCursor: number;
  scope?: string;
  taskId?: string;
  onEvent: (event: AuditEventItem) => void;
  onStatus: (status: ConnectionStatus) => void;
}

/**
 * Connects to authenticated read-only /ws/events with cursor replay and
 * deduplication by sequence number. Automatically reconnects with backoff.
 */
export function openEventStream(opts: EventStreamOptions): () => void {
  let closed = false;
  let cursor = opts.initialCursor;
  const seen = new Set<number>();
  let ws: WebSocket | null = null;
  let retryTimer: number | null = null;
  let attempts = 0;

  const connect = () => {
    if (closed) return;
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const qs = new URLSearchParams({
      after: String(cursor),
      scope: opts.scope || "normal",
    });
    if (opts.taskId) qs.set("task_id", opts.taskId);

    opts.onStatus(attempts === 0 ? "reconnecting" : "disconnected");
    ws = new WebSocket(`${proto}//${window.location.host}/ws/events?${qs.toString()}`);

    ws.onopen = () => {
      attempts = 0;
      opts.onStatus("connected");
    };

    ws.onmessage = (ev) => {
      try {
        const parsed = JSON.parse(String(ev.data)) as AuditEventItem & { error?: string };
        if (parsed.error || typeof parsed.seq !== "number") return;
        if (seen.has(parsed.seq)) return;
        seen.add(parsed.seq);
        if (parsed.seq > cursor) cursor = parsed.seq;
        opts.onEvent(parsed);
      } catch {
        // Ignore non-JSON frame safely.
      }
    };

    ws.onclose = () => {
      if (closed) return;
      opts.onStatus("reconnecting");
      const delay = Math.min(8000, 1000 * Math.pow(1.6, attempts));
      attempts += 1;
      retryTimer = window.setTimeout(connect, delay);
    };

    ws.onerror = () => {
      ws?.close();
    };
  };

  connect();

  return () => {
    closed = true;
    if (retryTimer !== null) window.clearTimeout(retryTimer);
    if (ws) ws.close();
  };
}
