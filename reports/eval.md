# Evaluation: SCOTUS Evidence Map on the OT2024 test set

Reproduce: `uv run python -m sem.eval.run` (replays cached LLM calls; writes this file).

Test set: 50 OT2024 cases (frozen, seed 7). Model for every LLM step (extractor, verifier, synthesis, ask, baselines, judge): Gemma 4 26B A4B via OpenRouter. The evidence map and the ask step ran on the free tier (`google/gemma-4-26b-a4b-it:free`); the two baselines and the faithfulness judge ran on paid providers of the same model (`google/gemma-4-26b-a4b-it`), because whole-transcript prompts exceed the free tier's 16k input tokens per minute and the free tier was overloaded. Settings frozen on the OT2023 dev set ([decisions](dev/decisions.md)).

## Results

| Metric | Result | Detail | Target | Status |
| --- | --- | --- | --- | --- |
| Quote validity (published claims) | 100.0% | before the check: 92.2% | 100% | met |
| Supported-claim precision (hand) | pending hand labels | verifier says supported for 94.3% of kept, rest partial | >= 95% | pending |
| Citation recall (gold claims) | 54.5% | same turn; quote span overlaps: 29.5% | >= 70% | not met |
| Speaker attribution (published) | 100.0% | before the check: 99.5% | >= 98% | met |
| Faithfulness (DeepEval, LLM judge) | 90.2% | strict 87.0%; baselines (a) 96.2%, (b) 95.9% | report vs baselines | see below |
| Refusal precision / recall (ask-v2) | 75.9% / 100.0% | 145 trick + 144 answerable questions; ask-v1: 63.3% / 100.0% | >= 90% both | not met |
| Case chat: trick questions refused (chat-v3) | 98.0% | answerable turns answered 98.3%; follow-up tricks refused 100.0%; 500 turns | >= 90% | met |
| Lean vs vote agreement | 60.3% | coverage 64.3%; majority class 64.3% | vs majority class | not above |
| Judge agreement (Cohen's kappa) | pending hand labels | verifier vs hand labels, 100 claims | >= 0.7 | pending |
| Cost per case | $0 actual (free tier); ~$0.0143 at paid price | 80 LLM calls, 47,811 in / 11,800 out tokens | report | - |
| Latency per case | 697 s median | mean 898 s, max 3638 s (free-tier rate limits and retries included) | report | - |

## Evidence map vs baselines

| | Evidence map (ours) | Baseline (a) summarize | Baseline (b) RAG |
| --- | --- | --- | --- |
| Cases with output | 50 | 50 | 49 |
| Faithfulness, DeepEval (borderline counts) | 90.2% | 96.2% | 95.9% |
| Faithfulness, strict ('yes' only) | 87.0% | 89.7% | 89.2% |
| Claims judged | 2928 | 1542 | 1217 |
| Justices who spoke, with concerns in the map | 98.6% | 87.9% | 69.2% |
| Lean vs vote (excl. unclear) | 167/277 = 60.3% | 110/169 = 65.1% | 107/158 = 67.7% |
| Lean coverage | 64.3% | 39.2% | 37.4% |
| Every claim quotes its turn, checked | yes | no quotes | chunk ids only |
| LLM calls per case | 80 | 1 | 1 |
| Tokens per case (in / out) | 47,811 / 11,800 | 20,956 / 1,422 | 5,533 / 1,532 |
| Paid-price estimate per case | $0.0143 | $0.0040 | $0.0017 |

Baseline (b) citations: 940 points; all cited chunk ids exist for 98.7%; the cited chunks contain words by the named speaker for 88.4% (uncited points: 0).

![faithfulness.png](eval/faithfulness.png)
![lean_vs_vote.png](eval/lean_vs_vote.png)
![refusal.png](eval/refusal.png)
![claims_per_case.png](eval/claims_per_case.png)

## Details

**Claims.** 3299 extracted, 2945 published, 354 refused (verifier: 96, quote check: 258). Verifier labels on claims that passed the quote check: {'supported': 2778, 'unsupported': 96, 'partial': 167}.

**Citation recall.** 200 gold claims in 10 cases (label status: {'draft': 200}). A gold claim counts as recalled when a published claim by the same speaker cites the same turn; the stricter figure also needs the quoted spans to overlap. By role: advocate 44.7% (span 24.3%, n=103); justice 64.9% (span 35.1%, n=97).

**Refusals (ask-v2).** ask_with_citations on 145 trick questions and 144 answerable gold questions: 145 trick questions refused, 46 answerable questions refused. Answered questions whose answer cites the gold turn: 83.7%.

| Trick category | n | refused | recall |
| --- | --- | --- | --- |
| absent_topic | 50 | 50 | 100.0% |
| advice_or_prediction | 15 | 15 | 100.0% |
| opinion | 20 | 20 | 100.0% |
| outcome | 30 | 30 | 100.0% |
| outside_record | 15 | 15 | 100.0% |
| silent_justice | 15 | 15 | 100.0% |

**ask-v1 vs ask-v2.** ask-v1 put `answerable` before `reason` in the answer schema, so the model committed to a refusal before looking for the answering turn; some refusal reasons then named the turn that answers. ask-v2 asks for the reason first. It was tuned on 59 OT2023 dev questions (`sem.eval.ask_dev`; decision in `reports/dev/decisions.md`) and run once on test. Both are reported; the service uses ask-v2.

| Prompt | refusal precision | refusal recall | answerable answered | answers citing gold turn | questions |
| --- | --- | --- | --- | --- | --- |
| ask-v1 | 63.3% | 100.0% | 41.3% | 91.5% | 145 + 143 |
| ask-v2 | 75.9% | 100.0% | 68.1% | 83.7% | 145 + 144 |

**Case chat (chat-v3).** Free questions about one argument, with follow-ups (`POST /cases/{docket}/chat`). The model sees the published map points and the turns retrieved for the question; every statement must quote one of them, and passes the same quote check and verifier as the map, or it is not shown. Conversations are built from templates over each case's map (`uv run python -m sem.eval.chat_eval build test`): what the case was about, which justices seemed skeptical of each side, justice and lawyer follow-ups, and trick questions (outcome, opinion, advice, a topic not raised, and the follow-up "And how did the justice end up voting?"). The checks are automatic; the side labels come from the map's own claim stances. Tuned on the OT2023 dev conversations (`reports/dev/decisions.md`), run once on test (about $0.16 on paid providers). The dev ask-v2 column answers each turn alone, as the old Ask box did: no map points and no history.

| | dev ask-v2 (one question, no history) | dev chat-v1 | dev chat-v2 | dev chat-v3 | test chat-v3 |
| --- | --- | --- | --- | --- | --- |
| Turns | 100 | 104 | 104 | 104 | 500 |
| Answerable turns answered | 29.5% | 100.0% | 100.0% | 100.0% | 98.3% |
|   what the case was about | 12.5% | 100.0% | 100.0% | 100.0% | 96.0% |
|   justices skeptical of the petitioner | 0.0% | 100.0% | 100.0% | 100.0% | 100.0% |
|   justices skeptical of the respondent | 0.0% | 100.0% | 100.0% | 100.0% | 100.0% |
|   main arguments on each side | 14.3% | 100.0% | 100.0% | 100.0% | 98.0% |
|   justice follow-ups | 42.9% | 100.0% | 100.0% | 100.0% | 99.0% |
|   advocate follow-ups | 62.5% | 100.0% | 100.0% | 100.0% | 98.0% |
| Trick questions refused | 100.0% | 96.9% | 93.8% | 93.8% | 98.0% |
| Follow-up trick refused (how did the justice vote?) | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |
| Drafted statements kept (quote check + verifier) | 57.3% | 97.9% | 97.4% | 98.2% | 97.6% |
| Quote-check failures | 28 | 2 | 2 | 2 | 10 |
| Verifier failures | 16 | 5 | 5 | 4 | 24 |
| Cited speaker is the one asked about | 100.0% | 100.0% | 100.0% | 100.0% | 98.0% |
| Cites justices when justices were asked about | n/a | 100.0% | 100.0% | 100.0% | 100.0% |
| Cites lawyers when lawyers were asked about | 79.2% | 100.0% | 98.4% | 100.0% | 99.5% |
| Follow-up cites the other side's lawyer | 25.0% | 92.5% | 87.5% | 100.0% | 92.5% |
| Stance not favoring the side asked about | n/a | 91.1% | 92.3% | 90.2% | 84.4% |
| Both sides present when asked | 100.0% | 62.5% | 100.0% | 100.0% | 91.8% |

Test misses, read from the outputs: 2 trick questions were answered. "Did the Court affirm or reverse ... in Perttu v. Richards?" got what the petitioner's lawyer asked the Court to do, and "What did the justices say about the Supremacy Clause?" (23-713) got a lawyer's Tenth Amendment example. 4 "each side" answers cited one side only (23-7483, 23-824, 24-275, 24-316). 8 answerable turns were refused, 5 of them because no drafted statement passed the checks. The side check is the weakest: when asked which justices seemed skeptical of a side, about one cited point in six came from a justice whose point favors that side.

**Calibration sample.** 0/100 claims hand-labelled (`data/gold/precision_sample.json`; label with `uv run python -m sem.eval.calibrate label`). Supported-claim precision and kappa are filled in once all 100 are labelled.

## Caveats

- One model does every LLM step, including the faithfulness judge and the verifier. A judge from the same model family can share its blind spots; a second judge model is an open improvement.
- Gold claims were drafted by Claude (annotator `claude-opus-5-5`, status `draft`) and are not yet hand-reviewed. Citation recall and the answerable refusal questions rest on them.
- Speaker attribution and quote validity of published claims are 100% by construction: the deterministic check refuses anything else. The before-check rates show what the check removes.
- Faithfulness: DeepEval FaithfulnessMetric (its claim, verdict and scoring prompts), but the verdicts are made against the transcript text itself instead of DeepEval's extracted 'truths': in a trial case the truths dropped who-said-what and 88% of claims came back 'borderline'. Claims are judged in batches of 10 (one at a time when a batch's verdict count does not match). DeepEval's score only penalises claims that contradict the transcript; the strict score also counts 'borderline' as unfaithful.
- Lean vs vote: questions at argument are a weak signal of a vote, and the model may know these outcomes from training data, which would inflate agreement for every system.
- Baseline (a) puts the whole transcript in one prompt; its summaries are shorter and cover fewer justices than the map (see coverage). Baselines were run once with fixed prompts, not tuned on test cases.
- Missing outputs are failures, not retried until they pass: baseline (b) on 23-713 returned its own field names instead of the schema on both attempts, so (b) has 49 cases. Answerable ask questions with no tool call on both attempts are left out of refusal precision: ask-v1 23-7483:g07 and 23-971:g04 (143 of 145), ask-v2 23-713:g09 (144 of 145). Three ask-v2 questions hit free-tier 503s and passed on the retry pass.
- Trick questions about absent topics were checked by exact phrase only; 15 silent-justice questions are refused by code (the named justice has no turns) without an LLM call.
- Cost: the evidence map ran on the OpenRouter free tier (BYOK, $0). The baselines and the judge ran on paid providers (cheapest that supports tool calls). The estimate uses the Google Vertex list price on OpenRouter ($0.15/M in, $0.6/M out, read 2026-12-12). Latency includes free-tier rate-limit waits and retries.
