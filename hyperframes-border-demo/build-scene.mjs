import { readFile, writeFile } from "node:fs/promises";

const DATA_URL =
  "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson";
const TEMPLATE_PATH = new URL("./index.template.html", import.meta.url);
const OUTPUT_PATH = new URL("./index.html", import.meta.url);

const WIDTH = 1080;
const HEIGHT = 1920;
const BOUNDS = { west: -9.25, east: -3.75, south: 34.51, north: 44.29 };
const LABEL = { name: "BADAJOZ", lon: -6.9707, lat: 38.8794 };

function project(lon, lat) {
  return {
    x: ((lon - BOUNDS.west) / (BOUNDS.east - BOUNDS.west)) * WIDTH,
    y: ((BOUNDS.north - lat) / (BOUNDS.north - BOUNDS.south)) * HEIGHT,
  };
}

function geometryPolygons(geometry) {
  if (!geometry) return [];
  if (geometry.type === "Polygon") return [geometry.coordinates];
  if (geometry.type === "MultiPolygon") return geometry.coordinates;
  return [];
}

function closeEnough(a, b) {
  return Math.abs(a[0] - b[0]) < 1e-5 && Math.abs(a[1] - b[1]) < 1e-5;
}

function segmentKey(a, b) {
  const point = (p) => [Number(p[0].toFixed(5)), Number(p[1].toFixed(5))];
  const pa = point(a);
  const pb = point(b);
  const ka = pa.join(",");
  const kb = pb.join(",");
  return ka < kb ? `${ka}|${kb}` : `${kb}|${ka}`;
}

function collectSegments(feature) {
  const result = new Map();
  for (const polygon of geometryPolygons(feature.geometry)) {
    const outerRing = polygon[0] ?? [];
    for (let i = 0; i < outerRing.length - 1; i += 1) {
      const a = outerRing[i];
      const b = outerRing[i + 1];
      result.set(segmentKey(a, b), [a, b]);
    }
  }
  return result;
}

function isInView(lon, lat) {
  return lon >= BOUNDS.west && lon <= BOUNDS.east &&
    lat >= BOUNDS.south && lat <= BOUNDS.north;
}

function ringToPath(ring) {
  const points = ring.filter(([lon, lat]) =>
    Number.isFinite(lon) && Number.isFinite(lat));
  if (points.length < 4) return "";
  const projected = points.map(([lon, lat]) => project(lon, lat));
  return "M" + projected.map((p) => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join("L") + "Z";
}

function featureToPath(feature) {
  const paths = [];
  for (const polygon of geometryPolygons(feature.geometry)) {
    // Draw exterior rings only; the map's land silhouette remains based on Natural Earth.
    const path = ringToPath(polygon[0] ?? []);
    if (path) paths.push(path);
  }
  return paths.join("");
}

function buildBorderPath(portugal, spain) {
  const a = collectSegments(portugal);
  const b = collectSegments(spain);
  const shared = [];
  for (const [key, segment] of a) {
    if (!b.has(key)) continue;
    const [p1, p2] = segment;
    if (!isInView(p1[0], p1[1]) && !isInView(p2[0], p2[1])) continue;
    const q1 = project(p1[0], p1[1]);
    const q2 = project(p2[0], p2[1]);
    shared.push(`M${q1.x.toFixed(2)},${q1.y.toFixed(2)}L${q2.x.toFixed(2)},${q2.y.toFixed(2)}`);
  }
  if (shared.length === 0) {
    throw new Error("Natural Earth data did not yield a shared Portugal–Spain border segment in the selected map bounds.");
  }
  return shared.join("");
}

const response = await fetch(DATA_URL, {
  headers: { "User-Agent": "StrangeBorders-HyperFrames-Demo/1.0" },
});
if (!response.ok) {
  throw new Error(`Natural Earth download failed: HTTP ${response.status} ${response.statusText}`);
}
const geojson = await response.json();
if (!Array.isArray(geojson.features)) {
  throw new Error("Natural Earth GeoJSON has no features array.");
}

const byAdmin = new Map(geojson.features.map((feature) => [
  String(feature.properties?.ADMIN ?? "").toLowerCase(),
  feature,
]));
const portugal = byAdmin.get("portugal");
const spain = byAdmin.get("spain");
if (!portugal || !spain) {
  throw new Error("Could not find both Portugal and Spain in Natural Earth country data.");
}

const visibleLand = geojson.features.filter((feature) => {
  const [west, south, east, north] = feature.bbox ?? [];
  if ([west, south, east, north].every(Number.isFinite)) {
    return east >= BOUNDS.west && west <= BOUNDS.east &&
      north >= BOUNDS.south && south <= BOUNDS.north;
  }
  return ["Portugal", "Spain", "France", "Morocco"].includes(feature.properties?.ADMIN);
});

const landPaths = visibleLand.map(featureToPath).filter(Boolean);
if (landPaths.length < 2) {
  throw new Error("Natural Earth produced too few land shapes for the demo viewport.");
}
const borderPath = buildBorderPath(portugal, spain);
const label = project(LABEL.lon, LABEL.lat);
const labelTextX = Math.min(label.x + 34, WIDTH - 280);
const labelTextY = Math.max(220, label.y - 35);

const template = await readFile(TEMPLATE_PATH, "utf8");
const html = template
  .replace("__LAND_PATHS__", landPaths.map((path) => `<path d="${path}"/>`).join("\n        "))
  .replace("__BORDER_PATH__", borderPath)
  .replaceAll("__LABEL_X__", label.x.toFixed(2))
  .replaceAll("__LABEL_Y__", label.y.toFixed(2))
  .replaceAll("__LABEL_TEXT_X__", labelTextX.toFixed(2))
  .replaceAll("__LABEL_TEXT_Y__", labelTextY.toFixed(2));

await writeFile(OUTPUT_PATH, html, "utf8");
console.log(`Natural Earth features in view: ${visibleLand.length}`);
console.log(`Portugal–Spain shared border segments in view: ${(borderPath.match(/M/g) ?? []).length}`);
console.log(`Place label: ${LABEL.name} (${LABEL.lat}, ${LABEL.lon})`);
console.log(`Generated: ${OUTPUT_PATH.pathname}`);
