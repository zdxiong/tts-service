// 统一 HTTP 客户端：所有后端错误都转换为带用户可读消息的 ApiError。
export class ApiError extends Error {
  constructor(message, status = 0, payload = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

function errorMessage(payload, fallback) {
  const detail = payload?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map(item => item?.msg || String(item)).join("；");
  }
  return fallback;
}

async function request(url, options = {}) {
  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    throw new ApiError("无法连接后端服务", 0, error);
  }

  const contentType = response.headers.get("content-type") || "";
  const payload = contentType.includes("application/json")
    ? await response.json().catch(() => null)
    : null;

  if (!response.ok) {
    throw new ApiError(
      errorMessage(payload, `请求失败（HTTP ${response.status}）`),
      response.status,
      payload,
    );
  }
  return payload;
}

export const api = Object.freeze({
  health: () => request("/api/health"),
  speakers: () => request("/api/speakers"),
  doubaoConfig: () => request("/api/doubao/config"),
  languages: () => request("/api/languages"),
  docs: () => request("/api/docs", { cache: "no-store" }),
  creationConfig: () => request("/api/creation/config", { cache: "no-store" }),
  createScript: (payload, options = {}) => request("/api/creation/script", {
    ...options,
    method: "POST",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    body: JSON.stringify(payload),
  }),
  projectTree: () => request("/api/project/tree", { cache: "no-store" }),
  projectFile: path => request("/api/project/file?" + new URLSearchParams({ path }), { cache: "no-store" }),
  generate: (formData, options = {}) => request("/api/tts/generate", {
    ...options,
    method: "POST",
    body: formData,
  }),
  listAudio: ({ query = "", mode = "", page = 1, pageSize = 10 } = {}) => {
    const params = new URLSearchParams({
      q: query,
      mode,
      page: String(page),
      page_size: String(pageSize),
    });
    return request(`/api/audio?${params}`);
  },
  renameAudio: (id, name) => request(`/api/audio/${encodeURIComponent(id)}/rename`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  }),
  deleteAudio: id => request(`/api/audio/${encodeURIComponent(id)}`, {
    method: "DELETE",
  }),
  deleteAudioBatch: ids => request("/api/audio/delete-batch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids }),
  }),
  audioUrl: (id, download = false) => {
    const suffix = download ? "?download=true" : "";
    return `/api/audio/${encodeURIComponent(id)}/file${suffix}`;
  },
});
