# Extractor accuracy: spec v4, after PR #4 review fixes

Model `qwen2.5:7b-instruct`, 149 synthetic fixture messages ([tests/fixtures/messages.jsonl](../tests/fixtures/messages.jsonl)), run on 2026-12-03 08:10.
Median time per message 1.9 s, slowest 9.0 s.

| Measure | Result |
|---|---|
| all correct | 149/149 (100%) |
| order vs not-an-order | 149/149 (100%) |
| orders detected (recall) | 83/83 (100%) |
| non-orders ignored | 66/66 (100%) |
| follow-ups (notes) not taken as orders | 30/30 (100%) |
| op correct on new orders (add) | 61/61 (100%) |
| op correct on changes (reduce/set/cancel) | 22/22 (100%) |
| add fully correct | 61/61 (100%) |
| qty correct on orders | 83/83 (100%) |
| date correct on orders | 83/83 (100%) |

## Misses

| # | Created | Message | Expected | Got |
|---|---|---|---|---|
| | | none | | |
