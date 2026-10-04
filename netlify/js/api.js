const jsonHeaders = {"Content-Type": "application/json"};
const apiBase = String(window.FIXAR_API_BASE || "").replace(/\/$/, "");

// 화면의 로딩 창에서 '취소'를 누르거나 시간이 너무 오래 걸리면 진행 중인 요청을 끊을 수
// 있도록, 지금 진행 중인 작업의 AbortSignal을 모든 요청에 붙인다(app.js의 task 참고).
let activeSignal = null;
export function setActiveSignal(signal) { activeSignal = signal; }

async function request(path, options = {}) {
  const response = await fetch(`${apiBase}${path}`, {...(activeSignal ? {signal: activeSignal} : {}), ...options});
  const type = response.headers.get("content-type") || "";
  const body = type.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const message = body?.detail?.message || body?.detail || body?.message || body || `요청 실패 (${response.status})`;
    throw new Error(typeof message === "string" ? message : JSON.stringify(message));
  }
  return body;
}

// 드래그앤드롭 등에서 파일 종류가 비거나 application/octet-stream으로 잡히는 경우가
// 있어, 확장자로 알 수 있으면 그 종류로 다시 감싸서 보낸다.
const EXTENSION_TYPES = {pdf: "application/pdf", png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg"};
function withExtensionType(file) {
  const type = EXTENSION_TYPES[String(file.name || "").split(".").pop().toLowerCase()];
  return type && type !== file.type ? new Blob([file], {type}) : file;
}

export const api = {
  config: () => request("/api/config"),
  countries: () => request("/api/countries"),
  banks: country => request(`/api/banks?country=${encodeURIComponent(country)}`),
  ocr(file) { const data = new FormData(); data.append("file", withExtensionType(file), file.name); return request("/api/ocr", {method: "POST", body: data}); },
  confirm: payload => request("/api/transactions/confirm", {method: "POST", headers: jsonHeaders, body: JSON.stringify(payload)}),
  analyze: payload => request("/api/analysis", {method: "POST", headers: jsonHeaders, body: JSON.stringify(payload)}),
  recommendReason: payload => request("/api/reason-codes/recommend", {method: "POST", headers: jsonHeaders, body: JSON.stringify(payload)}),
  confirmReason: (id, code, manual = false) => request(`/api/transactions/${id}/reason-code`, {method: "PUT", headers: jsonHeaders, body: JSON.stringify({code, manual})}),
  regulation: payload => request("/api/regulations/search", {method: "POST", headers: jsonHeaders, body: JSON.stringify(payload)}),
  procedure: payload => request("/api/payment-procedure", {method: "POST", headers: jsonHeaders, body: JSON.stringify(payload)}),
  documents: (id, checked, notApplicable = {}) => request(`/api/transactions/${id}/documents`, {method: "PUT", headers: jsonHeaders, body: JSON.stringify({checked, not_applicable: notApplicable})}),
  swift: (code, country) => request(`/api/swift/${encodeURIComponent(code)}${country ? `?country=${encodeURIComponent(country)}` : ""}`),
  complete: (id, payload) => request(`/api/transactions/${id}/complete`, {method: "POST", headers: jsonHeaders, body: JSON.stringify(payload || {})}),
  logs: query => request(`/api/logs?q=${encodeURIComponent(query || "")}`),
  customers: (query, type) => request(`/api/customers?q=${encodeURIComponent(query || "")}&customer_type=${encodeURIComponent(type || "")}`),
  reasons: query => request(`/api/reason-codes?q=${encodeURIComponent(query || "")}`),
  purposes: query => request(`/api/purpose-codes?q=${encodeURIComponent(query || "")}`),
  adminLogin: password => request("/api/admin/login", {method: "POST", headers: jsonHeaders, body: JSON.stringify({password})}),
  adminList: (type, token) => request(`/api/admin/${type}`, {headers: {Authorization: `Bearer ${token}`}}),
  adminCreate: (type, payload, token) => request(`/api/admin/${type}`, {method: "POST", headers: {...jsonHeaders, Authorization: `Bearer ${token}`}, body: JSON.stringify(payload)}),
  adminUpdate: (type, id, payload, token) => request(`/api/admin/${type}/${id}`, {method: "PUT", headers: {...jsonHeaders, Authorization: `Bearer ${token}`}, body: JSON.stringify(payload)}),
};
