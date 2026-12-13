/**
 * REST + SSE client for the Agentic Coding FastAPI backend.
 */

export class ApiError extends Error {
  constructor(status, message, detail = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function request(path, options = {}) {
  const resp = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  const text = await resp.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { raw: text };
    }
  }

  if (!resp.ok) {
    const detail = data?.detail || data?.raw || `HTTP ${resp.status}`;
    throw new ApiError(resp.status, String(detail), data);
  }
  return data;
}

export function healthz() {
  return request("/healthz");
}

export function createSession(fake = false) {
  const flag = fake ? "true" : "false";
  return request(`/api/sessions?fake=${flag}`, { method: "POST" });
}

export function listSessions() {
  return request("/api/sessions");
}

export function deleteSession(sessionId) {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
}

export function clearSession(sessionId) {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/clear`, {
    method: "POST",
  });
}

export function getSessionStats(sessionId) {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/stats`);
}

export function getSessionMcp(sessionId) {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/mcp`);
}

export function saveSession(sessionId) {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/save`, {
    method: "POST",
  });
}

export function listSavedSessions() {
  return request("/api/sessions/saved");
}

export function deleteSavedSession(savedSessionId) {
  return request(`/api/sessions/saved/${encodeURIComponent(savedSessionId)}`, {
    method: "DELETE",
  });
}

export function getSessionMessages(sessionId) {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/messages`);
}

export function resumeSession(savedSessionId) {
  return request("/api/sessions/resume", {
    method: "POST",
    body: JSON.stringify({ session_id: savedSessionId }),
  });
}

export function createCheckpoint(sessionId) {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/checkpoint`, {
    method: "POST",
  });
}

export function restoreCheckpoint(sessionId, checkpointId) {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/restore`, {
    method: "POST",
    body: JSON.stringify({ checkpoint_id: checkpointId }),
  });
}

export function listTools(sessionId = null) {
  const qs = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : "";
  return request(`/api/tools${qs}`);
}

export function getConfig(sessionId) {
  return request(`/api/config?session_id=${encodeURIComponent(sessionId)}`);
}

export function patchConfig(sessionId, patch) {
  return request(`/api/config?session_id=${encodeURIComponent(sessionId)}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export function approveAction(sessionId, approvalId, approved, comment = "") {
  return request("/api/approve", {
    method: "POST",
    body: JSON.stringify({
      session_id: sessionId,
      approval_id: approvalId,
      approved: Boolean(approved),
      comment: comment || "",
    }),
  });
}

/**
 * Consume SSE frames from GET /api/chat/stream.
 * Yields { event: string, data: object }.
 */
export async function* streamChat(sessionId, message, { signal } = {}) {
  const url =
    `/api/chat/stream?session_id=${encodeURIComponent(sessionId)}` +
    `&message=${encodeURIComponent(message)}`;

  const resp = await fetch(url, { signal });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = await resp.json();
      if (body?.detail) detail = body.detail;
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(resp.status, String(detail));
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let eventName = "message";

  const parseLine = (rawLine) => {
    const line = rawLine.replace(/\r$/, "");
    if (line === "") {
      eventName = "message";
      return null;
    }
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
      return null;
    }
    if (line.startsWith("data:")) {
      const raw = line.slice(5).trim();
      let data;
      try {
        data = JSON.parse(raw);
      } catch {
        data = { raw };
      }
      return { event: eventName, data };
    }
    return null;
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let nl;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const frame = parseLine(buf.slice(0, nl));
      buf = buf.slice(nl + 1);
      if (frame) yield frame;
    }
  }

  buf += decoder.decode();
  if (buf.length > 0) {
    for (const part of buf.split("\n")) {
      const frame = parseLine(part);
      if (frame) yield frame;
    }
  }
}
