# Dev metrics (OT2023)

Dev cases (seed 7): `22-1078`, `22-1079`, `22-1238`, `22-585`, `22-674`, `22-888`, `23-124`, `23-411`.

| Metric | Config A | Config B | Config C |
| --- | --- | --- | --- |
| Prompts | extract-v2 / verify-v1 / synth-v1 | extract-v3 / verify-v1 / synth-v2 | extract-v2 / verify-v1 / synth-v2 |
| Cases | 8 | 8 | 8 |
| Claims extracted | 540 | 509 | 540 |
| Quote validity before check | 91.3% | 92.1% | 91.3% |
| Quote validity after check (published) | 100.0% | 100.0% | 100.0% |
| Speaker attribution before check | 100.0% | 100.0% | 100.0% |
| Verifier: supported / partial / unsupported | 446 / 30 / 17 | 425 / 26 / 18 | 446 / 30 / 17 |
| Kept (published) claims | 476 (88.1%) | 451 (88.6%) | 476 (88.1%) |
| Kept claims cited to the quote's lines | 90.5% | 90.5% | 90.5% |
| Lean vs SCDB vote, any confidence | 38/43 = 88.4% (cov. 61.4%) | 37/54 = 68.5% (cov. 77.1%) | 42/50 = 84.0% (cov. 71.4%) |
| Lean vs SCDB vote, medium+ confidence | 38/42 = 90.5% (cov. 60.0%) | 37/54 = 68.5% (cov. 77.1%) | 42/50 = 84.0% (cov. 71.4%) |
| Lean vs SCDB vote, high confidence | 33/37 = 89.2% (cov. 52.9%) | 37/54 = 68.5% (cov. 77.1%) | 41/49 = 83.7% (cov. 70.0%) |
| Majority-class baseline (all justices) | petitioner 58.6% | petitioner 58.6% | petitioner 58.6% |
| LLM calls per case | 82 | 78 | 82 |
| Tokens per case (in+out) | 61,778 | 63,443 | 62,674 |
| Seconds per case (uncached) | 1819 | 2140 | 115 |
| Cost per case | $0 (free tier) | $0 (free tier) | $0 (free tier) |

Verifier labels come from the model itself, not from hand labels. Lean agreement excludes
'unclear' leans; coverage is the share of justices given a lean. The model may know these
outcomes from training data. Prompt texts and hashes: [prompts.md](prompts.md).
