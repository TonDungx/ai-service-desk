import { useCallback, useEffect, useRef, useState } from "react";

export type Status = "requested" | "quoted" | "approved" | "contractor_accepted" | "confirmed"
  | "completed" | "paid" | "disputed" | "cancelled";
export type Message = {
  id: number; sender: "customer" | "ai" | "staff" | "system"; body: string; created_at: string; photo_id: number | null;
  held_reason?: string | null; outbox_id?: number | null; sent_at?: string | null; attempts?: number;
  last_error?: string | null; simulated?: boolean;
};
export type Config = {
  llm: "ollama" | "gemini" | "simulated" | "off"; demo_login: boolean;
  channels: Record<"web" | "whatsapp" | "sms", "live" | "simulated" | "off">;
};

export const CATEGORY: Record<string, [en: string, vi: string]> = {
  plumbing: ["Plumbing", "Ống nước"], electrical: ["Electrical", "Điện"],
  heating_cooling: ["Heating and cooling", "Máy lạnh, sưởi"], appliance: ["Appliance", "Thiết bị gia dụng"],
  carpentry: ["Carpentry", "Đồ gỗ, cửa"], painting: ["Painting", "Sơn"], cleaning: ["Cleaning", "Vệ sinh"],
  other: ["Other", "Khác"],
};

export const money = (cents: number) => (cents / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

export async function api<T>(path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`/api${path}`, body === undefined ? { cache: "no-store" } : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError("No connection to the server. Check that it is running, then try again.", 0);
  }
  const data = await r.json().catch(() => null);
  if (!r.ok) {
    const detail = data?.detail;
    throw new ApiError(typeof detail === "string" ? detail : `The server answered with an error (${r.status}).`, r.status);
  }
  return data as T;
}

/** Fetch now, then every `ms` while the tab is visible. `path` null = off. */
export function usePoll<T>(path: string | null, ms: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const current = useRef(path);
  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api<T>(path);
      if (current.current === path) { setData(d); setError(null); } // ignore answers for a request no longer open
    } catch (e) {
      if (current.current === path) setError(e as ApiError);
    }
  }, [path]);
  useEffect(() => {
    current.current = path;
    setData(null);
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, ms);
    return () => clearInterval(t);
  }, [path, ms, load]);
  return { data, error, reload: load };
}

/** Shrink a phone photo to at most 1280px and return base64 JPEG. */
export async function shrinkPhoto(file: File): Promise<string> {
  const img = await createImageBitmap(file);
  const k = Math.min(1, 1280 / Math.max(img.width, img.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(img.width * k)); // a very long thin picture would round to nothing
  canvas.height = Math.max(1, Math.round(img.height * k));
  canvas.getContext("2d")!.drawImage(img, 0, 0, canvas.width, canvas.height);
  const data = canvas.toDataURL("image/jpeg", 0.8).split(",")[1];
  if (!data) throw new Error("the browser could not draw this picture");
  return data;
}
