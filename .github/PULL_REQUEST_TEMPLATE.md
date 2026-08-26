<!-- Thanks for contributing to VeriForge! Please read CONTRIBUTING.md before submitting. -->

## Summary

<!-- One or two sentences: what does this PR change and why? -->

## Linked issue

<!-- e.g. Fixes #123 -->

## Checklist

- [ ] `python -m pytest tests/ -q` passes
- [ ] `ruff check veriforge tests` is clean
- [ ] `veriforge eval` passes if this PR touches retrieval, agents, or prompts (see CONTRIBUTING.md)
- [ ] Docs updated (`README.md`, `docs/`, CLI help) where behavior changed
- [ ] No edited published prompt template versions — new versions added as `v{n+1}.yaml` instead
- [ ] No credentials, PII, or private documents included

## Evaluation report

<!-- Required when retrieval, agent, or prompt behavior changed; otherwise write "n/a".
     Paste the gate summary from `veriforge eval` (or the report stored by the eval run), e.g.:

     recall_at_5=1.00 mrr=0.93 ndcg_at_5=0.95 empty_retrieval_rate=0
     faithfulness=1.00 citation_precision=1.00 abstention_precision=1.00
     abstention_recall=1.00 contradiction_f1=1.00 status_accuracy=1.00
     forbidden_violations=0 — gates_passed: 11/11
-->
