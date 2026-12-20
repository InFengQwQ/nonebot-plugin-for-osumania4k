import assert from "node:assert/strict";
import { test } from "node:test";
import { scoreReferences } from "../nonebot_plugin_rework/tosu_plugin/js/worker/references.mjs";

const header = (keys) => `osu file format v14
[General]
Mode: 3
[Difficulty]
CircleSize: ${keys}
OverallDifficulty: 8
[TimingPoints]
0,500,4,2,1,50,1,0
[HitObjects]
`;

function fixture(keys, shape) {
  const rows = [];
  for (let i = 0; i < 280; i++) {
    const time = 1000 + 125 * i;
    const lanes = [i % keys];
    if (shape === "chords" && i % 2 === 0) lanes.push((i + 2) % keys);
    for (const lane of lanes) {
      const x = Math.floor((2 * lane + 1) * 256 / keys);
      rows.push(shape === "holds" && i % 3 === 0
        ? `${x},192,${time},128,0,${time + 775}:0:0:0:0:`
        : `${x},192,${time},1,0,0:0:0:0:`);
    }
  }
  return header(keys) + rows.join("\n") + "\n";
}

// Frozen from the Baka toolkit gitlink d6d6d7e: estimate_sunny_result and calculate_official_sr.
const oracle = [
  [4,"chords",0.75,2.0764174217288804,"Intro 1 high",2.2545454352519374],
  [4,"chords",1,3.1705932818269433,"Reform 1 mid/low",2.8685226428635695],
  [4,"chords",1.5,5.457402533728874,"Reform 6 mid/high",4.094653580525635],
  [4,"holds",0.75,4.654697117658754,"Reform 4 high || < LN 5 mid",2.0588984984968635],
  [4,"holds",1,5.269939505916401,"Reform 6 low || LN 6 high",2.5925532026637854],
  [4,"holds",1.5,5.533810520712627,"Reform 7 low || LN 7 mid",3.6662104969026963],
  [4,"rice",0.75,1.1262673792110371,"< Intro 1 low",1.4700307445132421],
  [4,"rice",1,1.670980656261868,"Intro 1 mid/low",1.8449839637722079],
  [4,"rice",1.5,2.783886445836468,"Intro 3 mid",2.5992392812339276],
  [6,"chords",0.75,1.9396699152167791,"< Regular 0 low",2.1516888254235336],
  [6,"chords",1,2.960474420087426,"< Regular 0 low",2.7073819499148737],
  [6,"chords",1.5,5.000215290698815,"Regular 2 high",3.8168705698133523],
  [6,"holds",0.75,4.63851889512165,"Regular 2 mid/low || LN 1 low",1.9960386460934734],
  [6,"holds",1,4.9957951031518455,"Regular 2 high || LN 1 mid/high",2.4995216680406824],
  [6,"holds",1.5,5.429173073671944,"Regular 3 mid/low || LN 3 mid",3.5140870866422023],
  [6,"rice",0.75,1.1995428877532057,"< Regular 0 low",1.4014596586031463],
  [6,"rice",1,1.8059716856204404,"< Regular 0 low",1.7439293801306488],
  [6,"rice",1.5,2.9743201986723813,"< Regular 0 low",2.436526578175782],
  [7,"chords",0.75,2.016704824275894,"< Regular 0 low",2.1108685203385016],
  [7,"chords",1,2.977278847522106,"< Regular 0 low",2.6300125927693228],
  [7,"chords",1.5,4.84302136458369,"Regular 1 high",3.658134231352953],
  [7,"holds",0.75,4.133211985754529,"Regular 0 high || < LN 3 low",1.9674254700165559],
  [7,"holds",1,4.38024655474938,"Regular 1 low || < LN 3 low",2.4521543154598935],
  [7,"holds",1.5,5.013502296102517,"Regular 2 low || LN 3 mid/low",3.4310894204144105],
  [7,"rice",0.75,1.2585856976674197,"< Regular 0 low",1.3849361637832767],
  [7,"rice",1,1.8508942366551449,"< Regular 0 low",1.7177552861300356],
  [7,"rice",1.5,3.0059172356359034,"< Regular 0 low",2.39203395398127],
];

for (const [keys, shape, speedRate, sunny, label, sr] of oracle) {
  test(`${keys}K ${shape} at ${speedRate}x matches the Baka toolkit`, () => {
    const actual = scoreReferences(fixture(keys, shape), { speedRate });
    assert.ok(Math.abs(actual.sunnyRework - sunny) <= 1e-10);
    assert.equal(actual.sunnyEstDiff, label);
    assert.ok(Math.abs(actual.osuSr - sr) <= 1e-10);
  });
}

test("one object reports the legacy unavailable Sunny fields", () => {
  const chart = header(4) + "64,192,1000,1,0,0:0:0:0:\n";
  assert.deepEqual(scoreReferences(chart), { sunnyRework: null, sunnyEstDiff: null, osuSr: 0.072 });
});

test("unsupported input and options fail explicitly", () => {
  assert.throws(() => scoreReferences(fixture(8, "rice")), /4K, 6K or 7K/);
  const chart = fixture(4, "rice");
  assert.throws(() => scoreReferences(chart.replace("Mode: 3", "Mode: 0")), /Mania/);
  assert.throws(() => scoreReferences(chart, { speedRate: 0 }), /speed rate/);
  assert.throws(() => scoreReferences(chart, { odFlag: "HR" }), /OD overrides/);
  assert.throws(() => scoreReferences(chart, { cvtFlag: "IN" }), /conversions/);
  assert.throws(() => scoreReferences(chart, { modCodes: ["MR"] }), /mods/);
});
