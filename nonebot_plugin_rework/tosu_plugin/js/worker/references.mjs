import { calculate as calculateSunny } from "../rework/sunnyAlgorithm.js";
import { sunnyDan } from "./sunnyDan.mjs";

// Port of the legacy toolkit's algorithm/official.py, not current lazer SR.
// Source and MIT notice: WORKER.md and TOOLKIT-LICENSE in the repository root.
const maxKeys = 18;
const maxLegacySunnyKeys = 10;
const sectionLength = 400;
const integer = /^[+-]?\d+$/;
const decimal = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i;

function finiteNumber(token, pattern = decimal) {
  const raw = token?.trim();
  const value = Number(raw);
  if (!pattern.test(raw ?? "") || !Number.isFinite(value)) throw new RangeError("Malformed Mania chart.");
  return value;
}

function readLegacyObjects(chart, speedRate) {
  let keys = 4;
  let mode = 0;
  let readingHeader = "";
  let readingNotes = false;
  const notes = [];
  for (const raw of chart.split(/\r\n|\r|\n/)) {
    const line = raw.trim();
    if (line === "[HitObjects]") {
      readingNotes = true;
      continue;
    }
    if (!readingNotes) {
      if (line.startsWith("[General]")) readingHeader = "general";
      else if (line.startsWith("[Difficulty]")) readingHeader = "difficulty";
      else if (readingHeader === "general" && line.startsWith("Mode:")) mode = finiteNumber(line.split(":")[1], integer);
      else if (readingHeader === "difficulty" && line.startsWith("CircleSize:")) keys = Math.trunc(finiteNumber(line.split(":")[1]));
      continue;
    }
    if (!line) continue;
    const fields = line.split(",");
    if (fields.length < 5) continue;
    const x = finiteNumber(fields[0], integer);
    const startMs = finiteNumber(fields[2]);
    const start = startMs / speedRate;
    const type = finiteNumber(fields[3], integer);
    const end = type & 128 ? finiteNumber(fields[5]?.split(":")[0]) / speedRate : start;
    if (!Number.isFinite(start) || !Number.isFinite(end)) throw new RangeError("Invalid Mania timing.");
    const lane = Math.min(keys - 1, Math.max(0, Math.floor(x * keys / 512)));
    notes.push({start, end, lane, startMs});
  }
  if (mode !== 3 || (keys < 1 || keys > maxKeys) || !notes.length) {
    throw new RangeError("Reference scoring requires a nonempty Mania chart with 1–18 keys.");
  }
  notes.sort((a, b) => a.start - b.start);
  return { keys, notes };
}

function scoreOsuSr({ keys, notes }) {
  const strains = Array(keys).fill(0);
  const previousByLane = Array(keys).fill(null);
  const peaks = [];
  let overall = 1;
  let peak = 0;
  let previousStart = notes[0].start;
  let sectionEnd = Math.ceil(previousStart / sectionLength) * sectionLength;
  for (const { start, end, lane } of notes) {
    if (start > sectionEnd) {
      peaks.push(peak);
      peak = 0;
      // Any intervening sections contribute only trailing zeros after sorting.
      sectionEnd = Math.ceil(start / sectionLength) * sectionLength;
    }

    const elapsed = (start - previousStart) / 1000;
    const individualDecay = 0.125 ** elapsed;
    for (let i = 0; i < keys; i++) strains[i] *= individualDecay;
    overall *= 0.30 ** elapsed;

    let overlapping = false;
    let closest = Math.abs(end - start);
    let holdFactor = 1;
    for (const prev of previousByLane) {
      if (!prev) continue;
      const startedLater = start > prev.start + 1;
      if (startedLater && prev.end > end + 1) holdFactor = 1.25;
      if (startedLater && prev.end > start + 1 && end > prev.end + 1) overlapping = true;
      closest = Math.min(closest, Math.abs(end - prev.end));
    }
    strains[lane] += 2 * holdFactor;
    overall += (1 + (overlapping ? 1 / (1 + Math.exp(0.27 * (30 - closest))) : 0)) * holdFactor;
    peak = Math.max(peak, Math.max(...strains) + overall);
    previousStart = start;
    previousByLane[lane] = { start, end };
  }
  peaks.push(peak);

  let difficulty = 0;
  let weight = 1;
  for (const value of peaks.sort((a, b) => b - a)) {
    difficulty += value * weight;
    weight *= 0.9;
  }
  return difficulty * 0.018;
}

export function calculateOsuSr(chart, speedRate = 1) {
  if (!Number.isFinite(speedRate) || speedRate <= 0) throw new RangeError("Invalid speed rate.");
  return scoreOsuSr(readLegacyObjects(chart, speedRate));
}

function keepsAllSunnyColumns({ keys, notes }, speedRate) {
  // The Python scorer drops the first scaled (time, column) pair, then indexes
  // all columns. Missing columns make its Sunny result unavailable.
  const scale = 1 / speedRate;
  const counts = Array(keys).fill(0);
  let firstTime = Infinity;
  let firstLane = keys;
  for (const { startMs, lane } of notes) {
    const time = Math.floor(Math.trunc(startMs) * scale);
    if (time < firstTime || (time === firstTime && lane < firstLane)) {
      firstTime = time;
      firstLane = lane;
    }
    counts[lane]++;
  }
  counts[firstLane]--;
  return !counts.includes(0);
}

// Raw reference values; rounding and labels on the image belong to the caller.
export function scoreReferences(chart, { speedRate = 1, odFlag = null, cvtFlag = null, modCodes = [] } = {}) {
  if (odFlag !== null || cvtFlag !== null || !Array.isArray(modCodes) || modCodes.length) {
    throw new RangeError("Reference scoring does not yet support OD overrides, mods or conversions.");
  }
  if (!Number.isFinite(speedRate) || speedRate <= 0) throw new RangeError("Invalid speed rate.");
  const parsed = readLegacyObjects(chart, speedRate);
  const osuSr = scoreOsuSr(parsed);
  // The pinned Python Sunny coefficient matrix stops at 10K. Its JS counterpart
  // can estimate higher key counts, but the legacy reference reports those as unavailable.
  if (parsed.notes.length === 1 || parsed.keys > maxLegacySunnyKeys || !keepsAllSunnyColumns(parsed, speedRate)) {
    return { sunnyRework: null, sunnyEstDiff: null, osuSr };
  }
  try {
    const result = calculateSunny(chart, speedRate);
    if (Array.isArray(result) && Number.isFinite(result[0])) {
      const [sunnyRework, lnRatio, keys] = result;
      return { sunnyRework, sunnyEstDiff: sunnyDan(sunnyRework, lnRatio, keys), osuSr };
    }
  } catch {
    // A legacy Sunny failure leaves the independently calculated OsuSR visible.
  }
  return { sunnyRework: null, sunnyEstDiff: null, osuSr };
}
