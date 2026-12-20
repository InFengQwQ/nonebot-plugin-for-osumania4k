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
    if (keys > 1 && shape === "chords" && i % 2 === 0) lanes.push((i + (keys > 2 ? 2 : 1)) % keys);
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
  [1,"holds",0.75,5.114591287823294,"Unsupported",2.457855857339283],
  [1,"holds",1,6.791954297575785,"Unsupported",3.1507877781699065],
  [1,"holds",1.5,9.876888666568568,"Unsupported",4.532464925639962],
  [1,"rice",0.75,3.164949068694722,"Unsupported",2.2191438628032922],
  [1,"rice",1,4.9690315446883755,"Unsupported",2.860759333224091],
  [1,"rice",1.5,8.427693643923106,"Unsupported",4.138327461841677],
  [2,"chords",0.75,3.4011792854089093,"Unsupported",2.7636597848277638],
  [2,"chords",1,5.258280866875182,"Unsupported",3.5532054751700577],
  [2,"chords",1.5,8.980207699593432,"Unsupported",5.125817326395444],
  [2,"holds",0.75,3.797021885752493,"Unsupported",2.0304146916330748],
  [2,"holds",1,4.481632047229238,"Unsupported",2.573267068997805],
  [2,"holds",1.5,5.003406501932331,"Unsupported",3.658215414513672],
  [2,"rice",0.75,1.3039025016979484,"Unsupported",1.7100295036922446],
  [2,"rice",1,2.079704147017358,"Unsupported",2.17607611828515],
  [2,"rice",1.5,3.1081157446656644,"Unsupported",3.1071579974957433],
  [5,"chords",0.75,1.912411469734783,"< Pal 0 low",2.1576577951348357],
  [5,"chords",1,2.8241996161054317,"< Pal 0 low",2.7066971586470956],
  [5,"chords",1.5,4.750695562557481,"Pal 3 low",3.7966538956846847],
  [5,"holds",0.75,4.671483378012754,"Pal 2 high",2.0255574449306044],
  [5,"holds",1,5.270865052779613,"Pal 3 high",2.541571394587988],
  [5,"holds",1.5,5.413432448444224,"Pal 4 low",3.5771083878749566],
  [5,"rice",0.75,1.150753818168639,"< Pal 0 low",1.427336342300257],
  [5,"rice",1,1.7025054080283462,"< Pal 0 low",1.7830309000722129],
  [5,"rice",1.5,2.876161428187114,"< Pal 0 low",2.50066126660066],
  [8,"chords",0.75,2.061945456262516,"Unsupported",2.1105461961156617],
  [8,"chords",1,3.035115612100635,"Unsupported",2.6365948966084227],
  [8,"chords",1.5,5.086942297569196,"Unsupported",3.685927110420172],
  [8,"holds",0.75,4.391760252519127,"Unsupported",1.9614023338721107],
  [8,"holds",1,4.97755113355916,"Unsupported",2.4426234445200863],
  [8,"holds",1.5,5.507762255191979,"Unsupported",3.4125017367804493],
  [8,"rice",0.75,1.3347736062771463,"Unsupported",1.3740312336399227],
  [8,"rice",1,1.9185785633964163,"Unsupported",1.6995380015154216],
  [8,"rice",1.5,3.193676381964858,"Unsupported",2.3598112398234665],
  [9,"chords",0.75,2.152707193241699,"Intro 5",2.091544099772959],
  [9,"chords",1,3.1720789411483152,"Intro 9",2.595000188092633],
  [9,"chords",1.5,5.151811461751988,">Regular 1 high",3.5889182982329495],
  [9,"holds",0.75,4.24782929178172,">Regular 1 high",1.952560524228355],
  [9,"holds",1,4.924102075032275,">Regular 1 high",2.4277496186125056],
  [9,"holds",1.5,5.940950614952889,">Regular 1 high",3.388061727583258],
  [9,"rice",0.75,1.354753117185607,"Intro 2",1.36667680729679],
  [9,"rice",1,2.007232403114335,"Intro 4",1.6865117290655647],
  [9,"rice",1.5,3.279681161051737,"Intro 9",2.3356955559689037],
  [10,"chords",0.75,2.219679689899648,"Unsupported",2.0919656597002882],
  [10,"chords",1,3.295326576973156,"Unsupported",2.600683712081297],
  [10,"chords",1.5,5.338764476375812,"Unsupported",3.61322144056734],
  [10,"holds",0.75,4.114716600477197,"Unsupported",1.9434578656939803],
  [10,"holds",1,4.721047625439444,"Unsupported",2.4091906534080336],
  [10,"holds",1.5,5.810899445888653,"Unsupported",3.34902372987181],
  [10,"rice",0.75,1.4561194044218297,"Unsupported",1.3616442067738024],
  [10,"rice",1,2.110876351788321,"Unsupported",1.6770174535048483],
  [10,"rice",1.5,3.4114528834850684,"Unsupported",2.317226646513233],
  [16,"chords",0.75,null,null,2.076664057598129],
  [16,"chords",1,null,null,2.5637076464585316],
  [16,"chords",1.5,null,null,3.5224607535888857],
  [16,"holds",0.75,null,null,1.9331673062105321],
  [16,"holds",1,null,null,2.3854902869194863],
  [16,"holds",1.5,null,null,3.2929015431109634],
  [16,"rice",0.75,null,null,1.3514431361895753],
  [16,"rice",1,null,null,1.6538290825961144],
  [16,"rice",1.5,null,null,2.2640539138806908],
  [18,"chords",0.75,null,null,2.075603170214716],
  [18,"chords",1,null,null,2.5599795930518567],
  [18,"chords",1.5,null,null,3.5099383506013795],
  [18,"holds",0.75,null,null,1.9326347427678772],
  [18,"holds",1,null,null,2.3839738748115367],
  [18,"holds",1.5,null,null,3.2893377890288273],
  [18,"rice",0.75,null,null,1.3507358777385476],
  [18,"rice",1,null,null,1.6514911261988923],
  [18,"rice",1.5,null,null,2.2567156083373328],
];

for (const [keys, shape, speedRate, sunny, label, sr] of oracle) {
  test(`${keys}K ${shape} at ${speedRate}x matches the Baka toolkit`, () => {
    const actual = scoreReferences(fixture(keys, shape), { speedRate });
    if (sunny === null) assert.equal(actual.sunnyRework, null);
    else assert.ok(Number.isFinite(actual.sunnyRework) && Math.abs(actual.sunnyRework - sunny) <= 1e-10);
    assert.equal(actual.sunnyEstDiff, label);
    assert.ok(Math.abs(actual.osuSr - sr) <= 1e-10);
  });
}

test("one object reports the legacy unavailable Sunny fields", () => {
  const chart = header(4) + "64,192,1000,1,0,0:0:0:0:\n";
  assert.deepEqual(scoreReferences(chart), { sunnyRework: null, sunnyEstDiff: null, osuSr: 0.072 });
});

test("unsupported input and options fail explicitly", () => {
  assert.throws(() => scoreReferences(fixture(19, "rice")), /1–18 keys/);
  const chart = fixture(4, "rice");
  assert.throws(() => scoreReferences(chart.replace("Mode: 3", "Mode: 0")), /Mania/);
  assert.throws(() => scoreReferences(chart, { speedRate: 0 }), /speed rate/);
  assert.throws(() => scoreReferences(chart, { odFlag: "HR" }), /OD overrides/);
  assert.throws(() => scoreReferences(chart, { cvtFlag: "IN" }), /conversions/);
  assert.throws(() => scoreReferences(chart, { modCodes: ["MR"] }), /mods/);
});

test("Sunny availability follows occupied columns after dropping the earliest note", () => {
  const sparse = fixture(4, "rice").split("\n")
    .filter(row => !/^\d+,192,/.test(row) || row.startsWith("64,"))
    .join("\n");
  const firstOnly = fixture(5, "rice").split("\n")
    .filter(row => !row.startsWith("51,") || row.startsWith("51,192,1000,"))
    .join("\n");
  const firstTie = header(2) + "384,192,1000,1,0,0:0:0:0:\n128,192,1000,1,0,0:0:0:0:\n";
  const sparseScore = scoreReferences(sparse);
  assert.equal(sparseScore.sunnyRework, null);
  assert.equal(sparseScore.sunnyEstDiff, null);
  assert.ok(Math.abs(sparseScore.osuSr - 0.9542487004749486) <= 1e-10);
  assert.equal(scoreReferences(firstOnly).sunnyRework, null);
  assert.ok(Math.abs(scoreReferences(firstOnly).osuSr - 1.5964604420633508) <= 1e-10);
  const keepsBoth = scoreReferences(firstTie + "128,192,1400,1,0,0:0:0:0:\n");
  assert.ok(Math.abs(keepsBoth.sunnyRework - 0.0038565188149174553) <= 1e-10);
  assert.equal(keepsBoth.sunnyEstDiff, "Unsupported");
  const dropsEarlierLane = scoreReferences(firstTie + "384,192,1400,1,0,0:0:0:0:\n");
  assert.equal(dropsEarlierLane.sunnyRework, null);
  assert.equal(dropsEarlierLane.sunnyEstDiff, null);
  assert.ok(Math.abs(keepsBoth.osuSr - 0.18403115606997045) <= 1e-10);
  assert.equal(dropsEarlierLane.osuSr, keepsBoth.osuSr);
});
