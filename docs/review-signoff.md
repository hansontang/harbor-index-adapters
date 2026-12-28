# Reviewing the final revision

[Back to the reviewer guide](reviewer-guide.md#step-4-leave-feedback-and-check-the-fixes)

## Final review

Once three distinct community reviewers have approved and there are no outstanding requests for changes, a core reviewer should make the final call. See the [review labels](../REVIEW_LABELS.md) for how approvals are counted.

Check which commits the approvals and runs cover. If the adapter contributor has pushed changes since then, follow the diff and revisit the affected checks. A README typo alone shouldn’t require another run.

- **Does the adapter do what upstream asks?** Pick a representative task and compare its setup and grading with upstream. Revisit any discrepancy reviewers flagged and check the fix or agreed scope. Confirm that structural validation passed and each bot and human finding has been addressed, including any way the agent could receive credit without completing the task.
- **Did the oracle submission and the wrong answer get the scores you expected?** Open the trial records for an oracle submission and a known wrong answer. Compare expected and observed scores. Check the dataset revision, the number of tasks run, and the IDs and explanations for any exceptions.
- **Do the parity numbers support this scope?** Open the linked artifacts and compare the upstream and Harbor scores side by side for each reported group. Check the agent and judge, task counts, repetitions, and treatment of retries. Confirm that the results apply to the revision being merged.
- **Is the dataset PR ready to publish?** After parity passes, open the latest `harbor-datasets` PR commit. If it and the adapter commit still match the ones from the [dataset comparison](review-tasks.md#checking-the-dataset), reuse that comparison. Otherwise, compare the final task IDs and files again. Check the task digests in `dataset.toml` and make sure its parity summary uses the scores you just reviewed. Ask for a fresh export if the files are stale. If task behavior changed, [check whether to regrade or rerun](review-parity.md#regrading-or-rerunning). Record both commits and the outcome in the tracker.
- **Would someone new to the benchmark know how to run it?** Read the task instructions, README, parity table, and linked run instructions yourself. Find the command to reproduce one result and the tasks and settings it covers. Ask for an edit if the reader has to piece that together from the review thread.

Approve when the evidence supports the documented scope. If a fix, run, or clarification is still needed, leave a short comment naming it and who should follow up. Record the decision and commit in the tracker. If a later commit changes a prompt, environment, or grading rule, revisit the affected checks before merge.

## The review tracker

If you maintain the tracker, add a row for each incoming adapter PR, including work in progress. Find the row by repository and PR number. Record the benchmark, stage, reviewers, reviewed commit, evidence links, decision and who owns the next action. Update that row when the PR changes hands. Leave parity open until you’ve reviewed the results on the final revision.
