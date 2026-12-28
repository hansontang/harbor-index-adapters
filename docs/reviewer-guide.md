# Reviewing an adapter PR

As a reviewer, you’re helping us check that the adapter gives the agent the same task and grades it by the same rules as the original benchmark. If the agent gets different inputs or the grader scores the same answer differently, we’d like to catch that before the adapter contributor spends time and money running parity.

## Step 1. Find a PR to review

If you’re looking for a PR to review, [these adapters still need reviewers](https://github.com/search?q=repo%3Aharbor-index%2Fadapters+repo%3Aharbor-framework%2Fadapters+is%3Apr+is%3Aopen+draft%3Afalse+label%3A%221+reviewer+needed%22%2C%222+reviewers+needed%22%2C%223+reviewers+needed%22&type=pullrequests). Once the PR passes structural validation, read the adapter README and the task instructions. Take a look at the bot report and the discussion to see what others have already checked.

<details>
<summary>Where should I start?</summary>

If the bot report is missing or out of date, ask someone with access to run `/review-adapter`. If the original benchmark grades some tasks by exact match and sends others to a judge, try one of each. The bot’s coverage table can help you find examples. If the benchmark authors kept the expected answers or tests private, check that the agent can’t see them in Harbor either.

See [how to read the bot report](review-tasks.md#the-bot-report) and [what to compare with upstream](review-tasks.md#comparing-a-task-with-upstream).

</details>

## Step 2. Check a task and its score

Pick a task and follow it from the instructions the agent sees to the score it gets. Does the agent have the same information and tools it would have in the original benchmark?

Run the oracle solution to check that the grader accepts a correct answer. A grader that gives every answer full credit would pass that check too. Try making a mistake that would cost you points in the original benchmark. Does the score go down in Harbor?

<details>
<summary>How do I come up with a wrong answer?</summary>

Start with the answer the oracle submitted. Keep the format the same and change one thing you know the grader should catch. For example, if the task asks for an exact count and the correct answer is 12, submit 13. If the task gives partial credit, work out how many points that change should cost.

Check the trial log, too. If the grader timed out and Harbor recorded a zero, you still don’t know whether it caught the mistake.

See [how to run the checks and record the results](review-tasks.md#running-the-oracle) and [what to do if the generated tasks differ from the dataset](review-tasks.md#checking-the-dataset).

</details>

## Step 3. Review the parity experiment

For parity, the adapter contributor runs the same agent on the same tasks in Harbor and in the original benchmark. Before the contributor requests an API key, ask them to confirm the plan with at least one core team member. Plan for at least three runs on each side and discuss any exceptions with the core team before starting.

<details>
<summary>What should we agree on before the runs start?</summary>

If the full benchmark is expensive to run, the contributor can propose a representative subset and explain how they picked it. Agree on the task IDs or sampling seed and [which settings to use on both sides](review-parity.md#planning-the-runs) in the PR.

</details>

Once the results are in, read the parity notes and check the scores against the run logs. If there’s a gap, it helps to look at a task the agent solved on one side but missed on the other.

<details>
<summary>What if the scores don’t match?</summary>

Did the agent get the same prompt and tools? Did both sides count failed attempts and retries the same way? Check [the saved runs](review-parity.md#where-to-find-the-evidence) and [how the scores were calculated](review-parity.md#checking-the-scores).

If only the grader changed, the contributor may be able to [regrade the saved submissions](review-parity.md#regrading-or-rerunning) without paying for another run.

</details>

## Step 4. Leave feedback and check the fixes

If something looks off, give the adapter contributor a task ID and explain what you expected to happen and what you saw instead. If someone’s already raised the issue, please follow up in that thread with anything you have to add.

If you use AI, say how you used it. Verify each finding yourself and make sure the contributor can understand your comment on the first read.

<details>
<summary>How much detail should I include in a comment?</summary>

A short follow-up is often enough. For example, “I reran task 42 after your fix. The grader picks up the answer file now, but I still get full credit if I change the count from 12 to 13.”

Quote at most two short lines. For anything longer, link to the original. See [how to write a review comment](review-comments.md). If you’re working with an agent, you can give it the [review comment skill](../skills/write-review-comment/SKILL.md).

Repeated instances of spamming, posting duplicate comments, or submitting low-quality reviews may affect your eligibility for co-authorship. The core team may remove or fold comments or restrict a reviewer’s access to the repository if it detects such behavior.

</details>

Before approving, check that the fixes work and the results still apply to the latest commit. Could you reproduce a result from the README and the linked instructions? Once three different community reviewers have approved and no requests for changes remain open, a core reviewer makes the final call.

<details>
<summary>Who handles the final review?</summary>

The core reviewers are XiangningLin, audreina17 and crystalxyz. See [how approvals count](../REVIEW_LABELS.md), [what to check before merging](review-signoff.md#final-review) and [which row to update in the tracker](review-signoff.md#the-review-tracker).

</details>
