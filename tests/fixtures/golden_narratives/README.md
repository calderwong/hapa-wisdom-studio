# Golden narrative fixtures

These are public, synthetic quality oracles for Hapa Wisdom Studio. They are
not demonstrations of current semantic capability. They define the evidence
that future distillation, Card reasoning, storyboard, and rewrite work must
preserve or recover.

- `third-bell-short-scene` is a compact causal-ambiguity and voice case.
- `salt-lines-multi-chapter` spans three chapters, aliases, relationships,
  discourse/story order, promises, and a bounded rewrite.
- `glass-orchard-novel-scale` is generated deterministically from a reviewed
  recipe. It expands to 66,663 words without committing an opaque private
  manuscript or a large generated artifact.

Every oracle records source metrics, exact half-open quote offsets and SHA-256
digests, identities, relationships, causality, chronology, Wisdom Card
evidence and ambiguity, storyboard beats, protected voice, and bounded rewrite
expectations. `loader.py` is the Python validator; `loader.mjs` is the shared
browser/Node loader. `manifest.json` is the stable fixture-set index.

The fixtures are CC0-1.0 and classified `SYNTHETIC_PUBLIC`. Validation rejects
absolute paths, contact details, credential-shaped text, digest drift,
fabricated anchors, dangling identities, and unknown Card identities.
