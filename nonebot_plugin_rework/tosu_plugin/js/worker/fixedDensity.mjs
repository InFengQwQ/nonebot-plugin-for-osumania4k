import {
  calculateFixedDensity,
  fixedDensityLnLabel,
  fixedDensityRcLabel,
} from "../fixedDensity/index.js";
import { OsuFileParser } from "../parser/osuFileParser.js";

const supportedKeys = new Set([4, 6, 7]);

// Numeric adapter for the pinned scorer. It does not render a Rework card.
export function scoreFixedDensity(chart) {
  const parser = new OsuFileParser(chart);
  parser.process();
  const { columnCount: keys, status, noteStarts } = parser.getParsedData();
  if (status !== "OK" || !supportedKeys.has(keys) || noteStarts.length === 0) {
    throw new RangeError("Fixed Density requires a nonempty 4K, 6K or 7K Mania chart.");
  }
  const { rcValue: rc, lnValue: ln } = calculateFixedDensity(parser);
  if (!Number.isFinite(rc) || !Number.isFinite(ln)) throw new RangeError("Fixed Density returned a non-finite score.");
  return { rc, ln, rcLabel: fixedDensityRcLabel(rc, keys), lnLabel: fixedDensityLnLabel(ln, keys) };
}
