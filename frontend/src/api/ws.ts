import type { WsJobEvent } from "./types";

export interface JobWsHandlers {
  onEvent: (event: WsJobEvent) => void;
  onError?: (err: Event) => void;
  onClose?: (ev: CloseEvent) => void;
}

export function buildJobWsUrl(jobId: string): string {
  const loc = typeof window !== "undefined" ? window.location : null;
  const protocol = loc?.protocol === "https:" ? "wss:" : "ws:";
  const host = loc?.host || "127.0.0.1:8000";
  return `${protocol}//${host}/api/v1/ws/jobs/${encodeURIComponent(jobId)}`;
}

export function subscribeJobProgress(
  jobId: string,
  handlers: JobWsHandlers
): { close: () => void } {
  const ws = new WebSocket(buildJobWsUrl(jobId));

  ws.onmessage = (msg: MessageEvent<string>) => {
    try {
      const parsed = JSON.parse(msg.data) as WsJobEvent;
      handlers.onEvent(parsed);
    } catch {
      // Ignore malformed frames
    }
  };

  ws.onerror = (ev: Event) => {
    handlers.onError?.(ev);
  };

  ws.onclose = (ev: CloseEvent) => {
    handlers.onClose?.(ev);
  };

  return {
    close: () => {
      try {
        ws.close();
      } catch {
        // Ignore close errors
      }
    },
  };
}
