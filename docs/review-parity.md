# Reviewing a parity experiment

[Back to the reviewer guide](reviewer-guide.md#step-3-review-the-parity-experiment)

## Planning the runs

The adapter contributor runs the experiment. Ask them to confirm the plan with at least one core team member before requesting an API key. Plan to run the agreed set of tasks at least three times on each side. Discuss exceptions with the core team before starting.

Agree in the PR on the task IDs or sampling seed, upstream and Harbor revisions, agent, model, prompts, tools, judge, repetitions, budget, and metric. Apply the same settings on both sides. If failed attempts or retries come up during the run, agree with the adapter contributor on how to count them, keep the original attempts, and use the same rule on both sides. If the contributor also tries a CLI agent such as Codex only on Harbor, give that result its own row. A comparison with upstream needs a run of the same agent there.

## Where to find the evidence

After the run, the contributor should link the evidence in the adapter PR.

- **Hugging Face.** Upload the run config, upstream and Harbor run outputs, oracle outputs, and per-run result JSONs in the [documented directory layout](adapters.mdx#step-7-upload-parity-results). Keep the original submissions, agent execution logs, and per-task grades so a reviewer can follow one result end to end. Open or update a dataset PR on [harborframework/parity-experiments](https://huggingface.co/datasets/harborframework/parity-experiments). If the full logs or submissions live in the contributor's fork, include a link to that exact revision in the dataset PR.
- **Adapter PR.** Under `src/<adapter-name>/`, record benchmark and coverage metadata in `adapter_metadata.json`. Put experiment settings, raw run scores, metrics, and the Hugging Face PR URL (`parity_pr`) in `parity_experiment.json`. Summarize both sides in the README table and link the dataset and parity PRs. See the [results schema](adapters.mdx#step-6-record-parity-results).

## Checking the scores

Open the artifacts for both sides and match task IDs, attempts, and denominators to the agreed scope. Verify the README and JSON numbers against the raw run scores. Check the mean, sample standard error (SEM), and whether the two run-score ranges overlap. You can use an agent to recompute a run's score from its individual task records, especially if a total or denominator looks wrong. Investigate material gaps using the [parity diagnostics](../skills/review-adapter/references/parity-diagnostics.md).

Keep a published score or a pilot separate from the matched runs. You can’t estimate the sample standard error from a single run. See the [reporting instructions](adapters.mdx#step-6-record-parity-results) and check with the core team before accepting an exception.

## Regrading or rerunning

If the contributor changes the verifier after parity has run, first check whether the agent saw the same task and whether the saved submissions contain everything the updated verifier needs. If only grading changed and you have what you need, you can regrade the saved submissions and update the results. If the prompt, tools, or agent-visible environment changed, or a required piece of state was lost, rerun the affected tasks with the agent.
