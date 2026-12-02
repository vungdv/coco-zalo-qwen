# Extractor accuracy: spec v4, 142 cases (follow-up notes)

Model `qwen2.5:7b-instruct`, 142 synthetic fixture messages ([tests/fixtures/messages.jsonl](../tests/fixtures/messages.jsonl)), run on 2026-12-02 13:28.
Median time per message 1.9 s, slowest 6.2 s.

| Measure | Result |
|---|---|
| all correct | 142/142 (100%) |
| order vs not-an-order | 142/142 (100%) |
| orders detected (recall) | 78/78 (100%) |
| non-orders ignored | 64/64 (100%) |
| follow-ups (notes) not taken as orders | 29/29 (100%) |
| op correct on new orders (add) | 56/56 (100%) |
| op correct on changes (reduce/set/cancel) | 22/22 (100%) |
| add fully correct | 56/56 (100%) |
| qty correct on orders | 78/78 (100%) |
| date correct on orders | 78/78 (100%) |

## Misses

| # | Created | Message | Expected | Got |
|---|---|---|---|---|
| | | none | | |
