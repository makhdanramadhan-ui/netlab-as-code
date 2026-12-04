import { useCallback, useEffect, useRef, useState } from "react";
import { api, buildWsUrl, formatFriendlyApiError } from "../api/client";
import type { StateSnapshotEvent } from "../api/types";

export type WsConnectionState = "connecting" | "connected" | "disconnected";

export interface UseLabStateResult {
  snapshot: StateSnapshotEvent | null;
  loading: boolean;
  error: string | null;
  wsState: WsConnectionState;
  refresh: () => Promise<void>;
}

export function useLabState(): UseLabStateResult {
  const [snapshot, setSnapshot] = useState<StateSnapshotEvent | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [wsState, setWsState] = useState<WsConnectionState>("connecting");
  const reconnectTimerRef = useRef<number | null>(null);

  const refresh = useCallback(async () => {
    try {
      const lab = await api.getLab();
      setSnapshot((prev) => ({
        running: lab.running,
        nodes: lab.nodes,
        links: lab.links,
        neighbors: prev?.neighbors ?? [],
      }));
      setError(null);
    } catch (err) {
      setError(formatFriendlyApiError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let disposed = false;
    let socket: WebSocket | null = null;

    void refresh();

    const connect = () => {
      if (disposed) {
        return;
      }
      setWsState("connecting");
      socket = new WebSocket(buildWsUrl("/ws/state"));

      socket.onopen = () => {
        if (!disposed) {
          setWsState("connected");
          setError(null);
        }
      };

      socket.onmessage = (event: MessageEvent<string>) => {
        if (disposed) {
          return;
        }
        try {
          const data = JSON.parse(event.data) as StateSnapshotEvent;
          setSnapshot(data);
          setLoading(false);
          setError(null);
        } catch {
          setError("Received malformed state update from server.");
        }
      };

      socket.onerror = () => {
        if (!disposed) {
          setWsState("disconnected");
        }
      };

      socket.onclose = () => {
        if (disposed) {
          return;
        }
        setWsState("disconnected");
        reconnectTimerRef.current = window.setTimeout(connect, 2000);
      };
    };

    connect();

    return () => {
      disposed = true;
      if (reconnectTimerRef.current !== null) {
        window.clearTimeout(reconnectTimerRef.current);
      }
      if (socket && socket.readyState <= WebSocket.OPEN) {
        socket.close();
      }
    };
  }, [refresh]);

  return { snapshot, loading, error, wsState, refresh };
}
