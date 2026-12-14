/**
 * Centralized API Base URL configuration for Resume Skill Gap Analyzer.
 * Defaults to empty string, preserving relative `/api` paths for same-origin
 * and reverse-proxy production deployments.
 * Set `VITE_API_BASE_URL` in `.env` only if deploying frontend and backend
 * to separate cross-origin domains.
 */
export const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");

export function apiUrl(endpoint) {
  if (!endpoint) return "";
  const path = endpoint.startsWith("/") ? endpoint : `/${endpoint}`;
  return API_BASE ? `${API_BASE}${path}` : path;
}

/**
 * Safely parses JSON or non-JSON HTTP responses without throwing SyntaxError on
 * HTML/empty error payloads, while preserving HTTP status codes and server detail.
 */
export async function parseApiResponse(response, fallbackMessage = "Request failed.") {
  const rawText = await response.text();
  const trimmed = rawText ? rawText.trim() : "";

  let data = null;
  if (trimmed) {
    try {
      data = JSON.parse(trimmed);
    } catch {
      data = null;
    }
  }

  if (!response.ok) {
    let detailMessage = "";
    if (typeof data?.detail === "string") {
      detailMessage = data.detail.trim();
    } else if (Array.isArray(data?.detail) && data.detail.length > 0) {
      detailMessage = data.detail
        .map((item) => item?.msg || (typeof item === "string" ? item : ""))
        .filter(Boolean)
        .join("; ");
    } else if (typeof data?.message === "string") {
      detailMessage = data.message.trim();
    } else if (trimmed && !/^<!doctype|^<html/i.test(trimmed)) {
      detailMessage = trimmed.slice(0, 240);
    }

    const err = new Error(detailMessage || fallbackMessage);
    err.status = response.status;
    err.data = data;
    throw err;
  }

  return data;
}
