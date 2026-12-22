export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

const OFFLINE = "Can't reach the server. Check your internet connection and try again.";

export async function api<T = void>(
  method: "GET" | "POST" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
  headers: Record<string, string> = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/v1${path}`, {
      method,
      headers: body === undefined ? headers : { "Content-Type": "application/json", ...headers },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "offline", OFFLINE);
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (response.ok && data !== null) return data as T;
  const error = data?.error;
  throw new ApiError(
    response.status,
    error?.code ?? "server",
    readable(error) ?? "The server has a problem. Please try again in a minute.",
  );
}

/** The API names the field that is wrong. Only an email can get past the checks of the browser. */
function readable(error?: { code: string; message: string; fields?: { field: string }[] }) {
  if (error?.code !== "invalid_request") return error?.message;
  return error.fields?.some((f) => f.field === "email")
    ? "This email address is not valid."
    : error.message;
}

export const get = <T>(path: string) => api<T>("GET", path);

export function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
}

export type UploadLink = { method: string; url: string; headers: Record<string, string> };

/** `fetch` cannot report how much of a file was sent, so this uses the older API. */
export function upload(
  link: UploadLink,
  file: Blob,
  onProgress: (part: number) => void,
  signal: AbortSignal,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    const fail = () => reject(new ApiError(request.status, "upload", "The file could not be sent. Please try again."));
    request.open(link.method, link.url);
    for (const [name, value] of Object.entries(link.headers)) request.setRequestHeader(name, value);
    request.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    request.onload = () => (request.status >= 200 && request.status < 300 ? resolve() : fail());
    request.onerror = fail;
    request.onabort = () => reject(new DOMException("Cancelled", "AbortError"));
    signal.addEventListener("abort", () => request.abort());
    request.send(file);
  });
}
