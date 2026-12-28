# Checking a generated task

[Back to the reviewer guide](reviewer-guide.md#step-1-find-a-pr-to-review)

## The bot report

Start the code review once structural validation passes. If the report is missing or out of date, ask someone with access to run `/review-adapter`. Read the report and coverage table, including which revision and files the bot checked. A pre-parity review can identify changes the adapter contributor should make before spending time on an experiment. A post-parity review should also cover the [results and artifacts](review-parity.md#checking-the-scores). Follow each finding back to the code. Check the contributor's fix or explain in the thread why the finding does not apply.

If validation fails, let the contributor know which files are missing or formatted incorrectly and ask for another check after the fix. If only the parity results are missing, you can already compare tasks, run the oracle and help plan the experiment. Keep parity open in the [tracker](review-signoff.md#the-review-tracker) until you have reviewed the results on the final revision.

## Comparing a task with upstream

Start with the adapter README. Check how many upstream tasks the adapter includes and why any were left out. Look for changes to the prompts, tools, or environment and the contributor’s explanation of how they might affect the result. If you have to guess how a task works, ask the contributor to clarify it here.

Use the bot’s coverage table to choose a generated task and follow it back to the upstream commit the contributor pinned. Compare how the task is set up on both sides, how the agent runs it, and how its submission is graded. If the bot skipped a path or flagged a difference, check a task that takes that path.

- **Task setup.** Check that the upstream task ID maps to the right split, prompt, input files, and starting state. Compare the tools, turn or time limits, and what the agent has to submit. Can the agent do the same work with the same information? If the benchmark authors kept the expected answers, tests or other grading inputs private, check that the agent can’t see them in Harbor either.
- **Agent and oracle.** Trace what reaches the grader when the agent finishes, stops early, or fails. Then check what `solution/solve.sh` does, if the task has one. If upstream uses its script to generate a conversation and Harbor uses a separate agent for that, follow the agent instead. Compare the inputs and stopping rules on both sides. Check that the verifier receives the same kind of submission.
- **Environment.** Inspect the generated task and its startup code. Check that the files, dependencies, and services are available where the agent expects them. If the adapter simulates a service, follow one interaction the task depends on. For example, if upstream asks the agent to retry a failed request, check that the simulated service returns the same error and enforces the same wait. Suppose the adapter isolates a task that has unrestricted network access upstream. Can the agent still reach everything it needs? Ask the contributor to explain the change and any effect on the comparison in the README.
- **Verifier.** Follow the agent's submission into the grading program. Compare the criteria, weights, partial credit, and failure handling with the upstream rubric. Where upstream distinguishes a wrong answer from a judge or service outage, check both cases. Can you tell from the trial record whether the answer earned zero or grading never finished? If the bot flags a way to earn credit without doing the task, check whether the agent actually has the access the finding assumes. Also look for grading inputs or rewards the bot may have missed.
- **Separate verifier.** New tasks should use a separate verifier on the [latest stable Harbor release](https://github.com/harbor-framework/harbor/releases/latest). Check which files and state actually reach the grader. If scoring depends on live state, ask how the adapter preserves it and agree on any exception with a maintainer.
- **Readability.** Read the instructions and README as someone running the adapter for the first time. Find the command to run, the dataset revision, and any changes from upstream. Check which tasks, agents, and judges each result covers. If the oracle ran on a subset, the results table should show how many tasks it covered out of the full dataset.

An agent can help you locate upstream code, summarize a diff, explain how the code works, or trace an artifact back to its source. Open the relevant files yourself and check what the adapter does. If something looks wrong in the task setup, environment, or grading, give the contributor a task ID or a small example. Explain in your own words what upstream does in that case, what you saw in Harbor, and what result would show the fix worked.

## Checking the dataset

Compare the generated task IDs and file contents with the pinned dataset PR or registry revision. If CI compared the full dataset, check that it used the commits under review and look through the diff for missing, extra, or changed files. If you still need a comparison for those commits, you can ask the contributor for the diff or run the comparison yourself. If there’s no dataset revision to compare yet, leave that check open.

If the contributor generated the uploaded dataset with an older adapter commit, check where that commit is documented and whether the changes since then explain the diff. If the reviewed commit generates the right tasks, ask the contributor to refresh the outdated dataset. If you see the same problem in a freshly generated task, fix the adapter first.

## Running the oracle

For a quick check, use the contributor’s documented command to generate **one to five tasks** from the reviewed commit in an empty directory. Run the oracle solution on those tasks with the [latest stable Harbor CLI](https://github.com/harbor-framework/harbor/releases/latest). Pick a typical task and, if the benchmark has one, a task that uses a different grader or takes a path the bot flagged. On one of those same tasks, also try a known wrong answer. Do both scores make sense under the upstream rubric? Record the total dataset size, the task IDs, and why you picked them.

Start with the oracle’s submission and change one thing the original grader would penalize. Keep the format valid so you can tell which part of the answer the grader checked. If the grader times out and Harbor records a zero, a failed run looks like a wrong answer. Check the logs before drawing a conclusion.

Inspect each trial’s reward and errors against its expected score, including any benchmark-specific [oracle exceptions](adapters.mdx#broken-oracles-in-the-original-benchmark). Record the command, revisions, Harbor version, expected and observed scores, terminal screenshot, and raw job logs.

For coverage beyond your sample, check the [adapter contributor’s oracle evidence](adapters.mdx#after-oracle-passes) and the CI summary when available. Confirm the number of tasks graded and which judge was used. Label any subset or upstream exception next to the score. If a run stopped early, record how many tasks went ungraded. Ask for any missing evidence before signing off.

If an oracle submission gets a lower score than you expected, note the task ID and both scores. If the problem is in the adapter, fix it and rerun the affected tasks. If an oracle solution is already broken upstream or an external limitation remains, discuss it with a maintainer. Agree on which tasks the adapter supports, which will be included in parity, and how the README will explain any exclusions.

Once you’ve agreed on the scope, [plan the parity runs](review-parity.md#planning-the-runs).
