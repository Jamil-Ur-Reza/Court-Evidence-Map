# Dev decisions (Task 8)

Dev set: 8 OT2023 cases (seed 7), built with the same ingest as the test set. ConvoKit's
`supreme-2023` is not on its download server (newest file: `supreme-2019`), so it is not used.
Numbers: [metrics.md](metrics.md). Prompt texts and hashes: [prompts.md](prompts.md).

## Frozen for the test run (Task 9)

| Setting | Value | Why |
| --- | --- | --- |
| Extraction prompt | `extract-v2` (`6623db79e8927b82`) | `extract-v3` did not help: quote validity 92.1% vs 91.3%, and its stance rule pushed leans toward the respondent (lean agreement 68.5% vs 88.4%; 22-1079 fell to 1/6). |
| Verifier prompt | `verify-v1` (`7ce3fdef5f76f85b`) | Only one version tried. |
| Synthesis prompt | `synth-v1` (`1fcf776ab030da35`) | `synth-v2` (C) gave more leans (71% vs 61% coverage) but more wrong ones (8 vs 5 wrong; 84.0% vs 88.4%). The gap is a few justices, within noise; v1 is kept because it errs toward "unclear", and its confidence levels vary (v2 says "high" for 63 of 70). |
| Fuzzy quote minimum | 92 (unchanged) | The sweep is flat: 85 adds 3 claims over 92 for config A, 95 drops 5. |
| Verifier "partial" | kept, flagged in the map | Refusing partial too would drop 30 of 476 kept claims (6%). Keep it and report it. |
| Lean confidence floor | none | A medium+ floor removes 1 of 43 leans. |

## Caveats

- Verifier labels are the model's own. Supported-claim precision needs the hand-judged sample
  (Task 11).
- Speaker attribution is 100% by construction: extraction runs per speaker on that speaker's
  retrieved turns only, so a wrong-speaker cite cannot happen.
- Lean agreement (A: 38/43, majority-class baseline 58.6%) is far above the spike's 13/22. These
  are decided OT2023 cases the model may know from training, so this is likely inflated.
- "Seconds per case (uncached)" for C only covers the synthesis calls; extraction and verification
  were replayed from A's cache. Free-tier latency was very uneven (7 to 97 minutes per case).
- Extractor and verifier are the same model (`google/gemma-4-26b-a4b-it`), with different prompts.

## Eval route (Task 11, 2026-12-13)

| Setting | Value | Why |
| --- | --- | --- |
| Baselines (a), (b) and faithfulness judge | paid OpenRouter providers of `google/gemma-4-26b-a4b-it`, Google AI Studio ignored, `require_parameters`, cheapest first (`sem.llm.LONG_PROVIDER`) | Whole-transcript prompts (a) exceed the free tier's 16k input tokens per minute (38 of 50 cases). On the free tier, 30 of 50 (b) calls failed with 503 or 504. Same weights, so the comparison with the evidence map holds. |
| Evidence map and ask | free tier (`:free`, BYOK) | Unchanged from the full run. |
