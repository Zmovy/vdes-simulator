import type { WsJobEvent } from "./types";

export interface JobWsHandlers {
  onEvent: (event: WsJobEvent) => void;
  onError?: (err: Event) => void;
  onClose?: (ev: CloseEvent) => void;
}

export interface WsLocationLike {
  protocol: string;
  host: string;
}

export function buildJobWsUrl(
  jobId: string,
  locationLike?: WsLocationLike | null
): string {
  const loc =
    locationLike !== undefined
      ? locationLike
      : typeof window !== "undefined"
        ? window.location
        : null;
  const encodedId = encodeURIComponent(jobId);
  const host = loc?.host?.trim() ?? "";
  if (!host) {
    return `/api/v1/ws/jobs/${encodedId}`;
  }
  const protocol = loc?.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${host}/api/v1/ws/jobs/${encodedId}`;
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
