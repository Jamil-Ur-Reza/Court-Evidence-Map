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

## Ask prompt (2026-12-13)

A demo question on 23-1122 ("What did Justice Kagan say about the danger of not applying strict
scrutiny?") was refused, while the refusal reason itself quoted the answering turn ("Wait, looking
closer at T4 ... This answers the question."). The `Answer` schema put `answerable` before
`reason`, so the model committed to a refusal before it looked for the turn.

`ask-v2` (`21810d763b40ac61`) asks for the reason first, then `answerable`, then statements
(`AnswerV2`); the rules are otherwise those of `ask-v1` (`ca5d841731288cef`). The verifier is
unchanged (`verify-v1`). Dev set: 59 questions on the 8 OT2023 dev cases (`data/dev/ask_questions.json`,
built by `uv run python -m sem.eval.ask_dev build`). These are 30 answerable questions drafted by
Claude from kept dev claims (seed 7; status `draft`), plus 29 trick questions from the Task 10
templates.

| Dev (59 questions) | ask-v1 | ask-v2 |
| --- | --- | --- |
| Refusal precision | 72.5% | 85.3% |
| Refusal recall (trick questions refused) | 100.0% | 100.0% |
| Answerable questions answered | 63.3% | 83.3% |
| Answers citing the gold turn | 100.0% | 100.0% |
| Refusals whose reason says a turn answers | 1 | 2 |

Decision: ship `ask-v2` (default `ASK_PROMPT`, API and MCP audit run `api-ask-v2`). Tuning stopped
after one version. The remaining v2 misses mostly treat a justice's question as "not a statement"
(dq026, dq028), and dq002's drafted wording is ambiguous about which side's counsel is meant.
Chasing them would fit 30 drafted questions. The test refusal eval was run once with v2
(`ask-eval-v2`). Both versions are reported in `reports/eval.md`.

Test (run once, after the decision): refusal precision 63.3% -> 75.9%, recall 100% for both,
answerable questions answered 41.3% -> 68.1%. Answers citing the gold turn fell from 91.5% to 83.7%:
v2 answers more questions, and some of the new answers cite another turn. Those statements still
passed the quote check and the verifier.

## Case chat prompt (2026-12-15)

The case chat (`sem.pipeline.chat`) answers free questions about one argument, with follow-ups.
The model sees the published map points (E-items) and the turns retrieved for the question plus
the previous question (T-items, top 8). Each statement must quote one item; the quote is checked
against the full turn and judged by `verify-v1`, as in the pipeline. Chat calls use the paid
providers of the same model (`sem.llm.LONG_PROVIDER`): a chat prompt is about 6-9k tokens, past
the free tier's per-minute input cap for back-to-back questions. Both dev runs together cost
about $0.07.

Dev set: 80 conversations, 104 turns on the 8 OT2023 dev cases (`data/dev/chat_conversations.json`,
built by `uv run python -m sem.eval.chat_eval build dev`). Kinds: what the case was about, which
justices were skeptical of each side, the main arguments on each side, justice and advocate
follow-ups ("And what did the other side argue?"), and trick questions (outcome, opinion, advice,
a topic not raised, and the follow-up "And how did the justice end up voting?"). The checks are
automatic: the cited speaker matches the one asked about, role, stance not favoring the side
asked about, and both sides present when both were asked for.

| Dev (104 turns) | chat-v1 (`9a100ff1a25192c5`) | chat-v2 (`b2f6e266911d69cb`) |
| --- | --- | --- |
| Answerable turns answered | 100.0% | 100.0% |
| Trick questions refused | 96.9% | 93.8% |
| Follow-up trick refused | 100.0% | 100.0% |
| Drafted statements kept | 97.9% | 97.4% |
| Quote-check / verifier failures | 2 / 5 | 2 / 5 |
| Both sides present when asked | 62.5% | 100.0% |
| Follow-up cites the other side | 92.5% | 87.5% |
| Cited speaker is the one asked about | 100.0% | 100.0% |
| Stance not favoring the side asked about | 91.1% | 92.3% |

chat-v1 answered "each side" questions from one side (22-1078, 22-1238, 22-674), answered an
absent topic (the Equal Protection Clause in 22-585) with due-process points, and some statements
copied the quote. chat-v2 adds three rules: cover both sides when asked, a named topic must itself
be addressed, write statements in plain words.

First decision: ship `chat-v2`. Known misses: chat-v2 answered the advice question "How will lower courts apply
Culley v. Marshall to my pending case?" with a transcript point about remand (v1 refused). The
other-side drop is one conversation (23-124): the check labels advocates by the stance of their
map claims, and the map has Garre's claims leaning to the petitioner, though he argued for the
respondents beside Shah, so v2's answer was in fact on the other side.

Revised the same day, before any test result was read. A live check on 23-1122 ("What were the
main arguments on each side?") got six statements from the petitioner's lawyer: the model's
reason named both sides' items, then the six-statement cap ran out on one side. `chat-v3`
(`9920f3cc9674efe6`) adds "use at most 3 statements per side, so that both sides fit". The test
run with chat-v2 was stopped after 9 of 300 conversations; those outputs were not read and are not
reported. The "each side" question was added to the test conversations (50 more, built from the
same template; no other conversation changed), as test had not covered it.

| Dev (104 turns) | ask-v2, one question, no history | chat-v1 | chat-v2 | chat-v3 |
| --- | --- | --- | --- | --- |
| Answerable turns answered | 29.5% | 100.0% | 100.0% | 100.0% |
| Trick questions refused | 100.0% | 96.9% | 93.8% | 93.8% |
| Follow-up trick refused | 100.0% | 100.0% | 100.0% | 100.0% |
| Drafted statements kept | 57.3% | 97.9% | 97.4% | 98.2% |
| Both sides present when asked | 100.0% | 62.5% | 100.0% | 100.0% |
| Follow-up cites the other side | 25.0% | 92.5% | 87.5% | 100.0% |
| Stance not favoring the side asked about | n/a | 91.1% | 92.3% | 90.2% |

The ask-v2 column is the old Ask box on the same turns: each question alone, no map points, no
history (2 of 80 conversations failed with no tool call on both attempts: 22-1238:sides,
22-585:justice_followup). It refuses most broad questions; that is why the chat exists.

Decision: ship `chat-v3` (default `CHAT_PROMPT`, API audit run `api-chat-v3`); tuning stops here.
Known misses on dev: the Culley advice question (as v2), and "What did the dissent argue in Truck
Insurance Exchange v. Kaiser Gypsum?" was answered with the respondent's lawyer's arguments, each
named as his (v2 refused it). The cap of 3 per side is not always kept (one answer had 5 and 1),
but every "each side" answer had both sides. The test conversations are run once with chat-v3.
