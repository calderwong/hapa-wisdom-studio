const INDEX_TOKEN = /\{\{index\}\}/g;
const PADDED_TOKEN = /\{\{index_padded\}\}/g;

export function expandRecipe(recipe) {
  if (recipe?.schemaVersion !== "hapa.synthetic-narrative-recipe.v1") {
    throw new Error("unsupported golden narrative recipe");
  }
  return recipe.segments.map((segment) => {
    if (segment.kind === "literal") return segment.text;
    if (segment.kind !== "numbered") throw new Error(`unsupported segment kind: ${segment.kind}`);
    const values = [];
    for (let index = segment.start; index < segment.start + segment.count; index += 1) {
      values.push(segment.template
        .replace(INDEX_TOKEN, String(index))
        .replace(PADDED_TOKEN, String(index).padStart(3, "0")));
    }
    return values.join("");
  }).join("");
}

export function locateAnchor(text, quote, occurrence = 1) {
  let start = -1;
  let cursor = 0;
  for (let current = 0; current < occurrence; current += 1) {
    start = text.indexOf(quote, cursor);
    if (start < 0) throw new Error(`anchor occurrence ${occurrence} not found`);
    cursor = start + quote.length;
  }
  return { start, end: start + quote.length };
}

export function validateExpected(text, expected) {
  if (expected?.schemaVersion !== "hapa.golden-narrative-expected.v1") {
    throw new Error("unsupported golden narrative expectation");
  }
  const anchors = expected.anchors || {};
  for (const [anchorId, anchor] of Object.entries(anchors)) {
    const matches = [];
    let cursor = 0;
    while (true) {
      const start = text.indexOf(anchor.quote, cursor);
      if (start < 0) break;
      matches.push(start);
      cursor = start + Math.max(1, anchor.quote.length);
    }
    const start = matches[anchor.occurrence - 1];
    if (matches.length !== anchor.expectedOccurrences || start !== anchor.start || start + anchor.quote.length !== anchor.end) {
      throw new Error(`golden anchor mismatch: ${anchorId}`);
    }
  }
  return {
    fixtureId: expected.fixtureId,
    anchors: Object.keys(anchors).length,
    identities: expected.identities?.length || 0,
    cardEvidence: expected.cardEvidence?.length || 0,
    storyboardBeats: expected.storyboardBeats?.length || 0,
    rewriteExpectations: expected.rewriteExpectations?.length || 0,
  };
}

export async function loadGoldenFixture(baseUrl, fixtureId, fetchImpl = fetch) {
  const root = String(baseUrl).replace(/\/$/, "");
  const manifest = await fetchImpl(`${root}/manifest.json`).then(response => {
    if (!response.ok) throw new Error("golden fixture manifest unavailable");
    return response.json();
  });
  const entry = manifest.fixtures.find(item => item.fixtureId === fixtureId);
  if (!entry) throw new Error(`unknown golden fixture: ${fixtureId}`);
  const expected = await fetchImpl(`${root}/${entry.expectedPath}`).then(response => response.json());
  let text;
  if (entry.generated) {
    const recipe = await fetchImpl(`${root}/${entry.sourcePath}`).then(response => response.json());
    text = expandRecipe(recipe);
  } else {
    text = await fetchImpl(`${root}/${entry.sourcePath}`).then(response => response.text());
  }
  return {entry, expected, text, summary: validateExpected(text, expected)};
}
