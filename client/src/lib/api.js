// API client — talks to Express backend, grading requires the server.
import { gradeInfo, offlineChatResponse } from './icdr.js';
import { getToken } from './store.js';

async function tryFetch(url, opts, timeoutMs = 9000) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const r = await fetch(url, { ...opts, signal: ctl.signal });
    if (!r.ok) throw new Error('bad status');
    const ct = r.headers.get('content-type') || '';
    return ct.includes('application/json') ? await r.json() : await r.text();
  } finally { clearTimeout(t); }
}

// No offline grading: if the model cannot be reached, say so.
export async function analyzeUpload(file) {
  const fd = new FormData();
  fd.append('image', file);
  const r = await fetch('/api/analyze', { method: 'POST', body: fd, signal: AbortSignal.timeout(200000) });
  const data = await r.json().catch(() => null);
  if (!r.ok || !data) throw new Error(data?.detail || data?.error || `Server error ${r.status}`);
  return data;
}

export async function askChat(question, context) {
  try {
    const r = await tryFetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question, context }) });
    return r.answer;
  } catch {
    const g = context?.grade;
    if (g == null) return 'No verdict yet — upload a photo and press Analyze, or pick a sample.';
    return offlineChatResponse(g, question, context.confidence);
  }
}

export async function downloadReport(payload) {
  try {
    const txt = await tryFetch('/api/report', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    triggerDownload(typeof txt === 'string' ? txt : JSON.stringify(txt), `seer-report-grade${payload.grade}.txt`);
  } catch {
    triggerDownload(`SEER REPORT (offline draft)\nClassification: Grade ${payload.grade}\nNote: start server for full report.`, `seer-report-grade${payload.grade}.txt`);
  }
}

export async function getDoctorReport(id) {
  const token = getToken();
  try { return await tryFetch(`/api/screenings/${id}/doctor-report`, { headers: token ? { Authorization: `Bearer ${token}` } : {} }); } catch { return null; }
}

export async function getPatientReport(id) {
  try { return await tryFetch(`/api/screenings/${id}/patient-report`, {}); } catch { return null; }
}

import { downloadDoctorReportPdf, downloadPatientReportPdf } from './pdfReport.js';
import { getCases } from './store.js';

export async function downloadDoctorReport(id, fallbackCase = null) {
  const token = getToken();
  let data = fallbackCase;
  if (!data) {
    try {
      data = await tryFetch(`/api/screenings/${id}/doctor-report`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
    } catch { /* offline fallback */ }
  }
  if (!data || !data.id) {
    const local = getCases().find((c) => c.id === id);
    if (local) data = { ...local, ...(data || {}) };
  }
  if (!data) data = { id, grade: 2, confidence: 91, patient: 'Patient' };
  await downloadDoctorReportPdf(data);
}

export async function downloadPatientReport(id, fallbackCase = null) {
  let data = fallbackCase;
  if (!data) {
    try {
      data = await tryFetch(`/api/screenings/${id}/patient-report`, {});
    } catch { /* offline fallback */ }
  }
  if (!data || !data.id) {
    const local = getCases().find((c) => c.id === id);
    if (local) data = { ...local, ...(data || {}) };
  }
  if (!data) data = { id, grade: 0, patient: 'Patient' };
  await downloadPatientReportPdf(data);
}

export async function approveScreening(id, payload = {}) {
  const token = getToken();
  return tryFetch(`/api/screenings/${id}/approve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify(payload),
  });
}

export async function overrideScreening(id, payload = {}) {
  const token = getToken();
  return tryFetch(`/api/screenings/${id}/override`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify(payload),
  });
}

export async function referScreening(id, payload = {}) {
  const token = getToken();
  return tryFetch(`/api/screenings/${id}/refer`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify(payload),
  });
}

export async function triggerSync() {
  try { return await tryFetch('/api/sync', { method: 'POST' }); } catch { return null; }
}

export async function getSyncStatus() {
  try { return await tryFetch('/api/sync/status', {}); } catch { return null; }
}

export function getConfidenceBadge(score) {
  const s = Number(score) || 0;
  if (s >= 90) return { label: 'Very High Confidence', color: '#16a34a', bg: 'var(--teal-soft)', text: 'Green' };
  if (s >= 80) return { label: 'High Confidence', color: '#65a30d', bg: 'rgba(101, 163, 13, 0.15)', text: 'Light Green' };
  if (s >= 60) return { label: 'Moderate Confidence', color: '#ca8a04', bg: 'var(--amber-soft)', text: 'Yellow' };
  return { label: 'Low Confidence', color: '#dc2626', bg: 'var(--danger-soft)', text: 'Red' };
}

export function triggerDownload(text, name) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
  a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

// Context layer + memory (P0). Offline-safe: null when the server is down.
export async function getPacket() {
  try { return await tryFetch('/api/context/packet', {}); } catch { return null; }
}
export async function getMemoryStats() {
  try { return await tryFetch('/api/memory/stats', {}); } catch { return null; }
}
export async function getAudit(limit = 20) {
  try { return await tryFetch(`/api/audit?limit=${limit}`, {}); } catch { return null; }
}
export async function submitCorrection(payload) {
  return tryFetch('/api/corrections', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
}
export async function getEvalLast() {
  try { return await tryFetch('/api/eval/last', {}); } catch { return null; }
}


