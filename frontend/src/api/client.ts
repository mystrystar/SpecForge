import type { Catalog, Limits } from "../types/catalog";

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(path, options);
  if (!response.ok || !response.headers.get("content-type")?.includes("application/json")) {
    const error: unknown = await response.json().catch(() => null);
    if (
      error &&
      typeof error === "object" &&
      "detail" in error &&
      typeof error.detail === "string"
    ) {
      throw new Error(error.detail);
    }
    throw new Error("Unable to reach the catalog service. Check the connection and retry.");
  }
  return response.json() as Promise<T>;
}
export const health = () =>
  request<Limits>("/api/health", { signal: AbortSignal.timeout(6000) });
export function ingest(files: File[]): Promise<Catalog> {
  const body = new FormData();
  for (const file of files) body.append("files", file);
  return request<Catalog>("/api/ingest", { method: "POST", body });
}

export async function download(job: Catalog): Promise<void> {
  const response = await fetch(job.download_url);
  if (!response.ok)
    throw new Error(
      "Download unavailable. The link may have expired. Generate the workbook again.",
    );
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = job.filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 30000);
}
