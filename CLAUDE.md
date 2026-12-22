# CLAUDE.md

See [AGENTS.md](AGENTS.md) for the complete operational instructions for Coding Agents working with `onto-pulse`.

## Mandatory Quick Checklist
1. **CLI & Skills**: Ensure `ontopulse` is installed (`command -v ontopulse || ./scripts/install-cli.sh`) and run `ontopulse setup` to auto-sync `onto-consume`, `onto-mine` (L1+L2), and `onto-eval` Skills.
2. **Unified Mining (L1 + L2)**: Never treat `POST /mining/run` as complete mining (L1 structural pre-scan only). Always run:
   - Stage 1 (L1): `ontopulse mine baseline --out baseline.json --json`
   - Stage 2 (L2): Deep-mine codebase, docs, and samples for state machines, validation rules/conflicts, governed metrics, read-only QueryOperators (with `sample_params`), Concept Wikis, and Playbooks.
   - Stage 3: Submit ONE unified proposal with `"mining_mode": "agent_l1_l2"` via `ontopulse proposal submit --file proposal.json --dry-run` -> `--json`.
3. **Consume & Eval**: Use `ontopulse resolve`, `schema`, `playbook`, `query object|relation|operator|metric`, `exec`, and `eval run|semantic-review|grade-trace`.
