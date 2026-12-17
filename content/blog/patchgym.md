---
title: "Did the Coding Agent Actually Fix the Bug?"
date: 2026-01-15
summary: "I built PatchGym to test the fixes coding agents submit. Then I gave it a calculator that thinks five divided by two is two. It passed."
tags: ["Coding Agents", "Evaluation", "LLMs"]
category: "Projects"
draft: false
---

I wrote a calculator that divides five by two and gives you two. Then I ran it through [PatchGym](https://github.com/karanjakhar7/patchgym), a tool I built to evaluate coding agents.

`RESOLVED`.

I had put the bug there deliberately. What I found amusing was that I had also written the requirements, the tests and the code that decided whether the requirements were met. Somewhere between the three, I had managed to lose half a unit.

## What does it mean to be good at coding?

Suppose I ask a language model to write a function that calculates the average order value for a shop. I tell it to divide the total revenue by the number of orders and to return `None` if there were no orders.

I can run the function on a few inputs and check the answers. This is roughly the kind of question [HumanEval](https://arxiv.org/abs/2107.03374) and [MBPP](https://arxiv.org/abs/2108.07732) help us answer. Given a description of what a small piece of code should do, can the model write it?

Now imagine the person who runs the shop raises an issue.

> We were closed on Sunday. Why does the dashboard say our average order value was ₹0? It used to show a dash.

Maybe the function I just asked the model to write is already there and works perfectly well. Somewhere on the way to the dashboard, somebody decided to display a zero whenever a value was missing.

I could fix Sunday by replacing every zero in that column with a dash. On Monday, ten people place orders using a 100% discount coupon. What should the dashboard show now?

By the time I've found the right function and told the model what it should do, I've done a fair bit of the work I wanted help with.

That's what I like about [SWE-bench](https://arxiv.org/abs/2310.06770). Its authors paired real GitHub issues with the pull requests that resolved them. You give the system the issue and the repository as it stood before the fix. It has to figure out where to make the change. You can then apply its patch and run tests to see whether it solved the problem and what else it might have broken.

## Am I evaluating the model or the agent?

Imagine two agents using the same LLM. Both run the tests. One sends the model the last ten lines of output, which happen to say that one test failed and 483 passed. The other sends it the failed assertion from the test for Monday's orders.

```text
AssertionError: expected '₹0', got '—'
```

If the second agent fixes the bug on the next attempt, I'd be inclined to give some credit to whoever decided which ten lines to keep.

The LLM decides what to try next based on what it can see. The agent is the whole system, including the model, the tools it can use, the code that feeds the results back to it and the rules for when to stop. Even [the way you let a model navigate and edit files](https://arxiv.org/abs/2405.15793) can affect how many issues it solves.

The percentage of issues an agent resolves tells me how that particular setup did. To learn what made a difference, I need to decide what to hold constant.

If I'm choosing **a model** for my agent, I'd keep the tools, instructions, tasks and time limit the same and swap the model. If I'm changing **the agent**, I might keep the model and change just one line in its instructions.

> Reproduce the bug before you start editing files.

Does that help? On which issues? Is it worth the extra time?

## Why I built PatchGym

I'd like to try both versions on bugs I've already fixed in my own projects. I know why the fix mattered, I have a working solution, and I can usually think of a few other things I'd be rather upset to see break.

I built PatchGym so I could turn an old issue into a repeatable experiment. I wanted to change one line in the agent tomorrow and give it the same starting point, the same time to work and the same tests at the end.

There's a small catch. If I give the agent my usual checkout and ask it to go back to that commit, it can also go forward. The answer is sitting in the Git history.

And quite often, when I'm fixing a bug, looking at how somebody solved a similar problem in the past is exactly what I'd do. It would be a little silly to give an agent access to the solution and then complain about its resourcefulness.

## What the agent gets to see

In PatchGym I put together a [task](https://github.com/karanjakhar7/patchgym/tree/master/examples/tiny) with the issue, a specific commit, instructions to set up the environment, a known fix and the tests I'll use to evaluate a submission.

The agent gets the problem and a working copy of the repository in a Docker container. When I [use an LLM](https://github.com/karanjakhar7/patchgym#running-a-litellm-solver), I give it one tool, a shell inside that container. It can read the code, run the ordinary tests and write its own. I keep the reference fix and the grading instructions outside the container.

For example, one of the [SWE-bench Pro tasks I included](https://github.com/karanjakhar7/patchgym/tree/master/examples/swebench-pro-navidrome) asks the agent to make a few Go clients internal to their packages in Navidrome, a music server. One of the [test changes](https://github.com/karanjakhar7/patchgym/blob/292b24e1daaa991b4cf0a773bd873c282d20fa64/examples/swebench-pro-navidrome/test.patch#L9-L10) replaces `NewClient` with `newClient`. In Go, that capital letter is what makes the name public. Show the agent the test change and you've just handed it part of the answer.

Some of the tests I want to grade it on may already be in the repository. Deleting those files is only half the job. Git is particularly good at remembering things you've deleted. So I remove the selected files, make what remains the first commit in a new history and prune the old Git objects. The agent's workspace has no network access by default.

There's a detail here that I quite like. Suppose the agent makes a fix, commits it and finishes with a clean working tree. A plain `git diff` would give me an empty patch. If I compare against the original repository instead, it'll look like the agent deleted the tests I hid from it.

So I [save the commit the agent started with](https://github.com/karanjakhar7/patchgym/blob/292b24e1daaa991b4cf0a773bd873c282d20fa64/src/patchgym/engine.py#L399-L451) and take the diff against that.

```bash
git add -A
git diff --cached --binary --full-index "$solver_base"
```

Only that patch goes into a second, fresh container. There I apply it to the original commit, add the hidden tests and run them with the network disabled.

If the agent installed a dependency by hand and forgot to add it to the project, I want to find out the same way you would if you pulled my changes on your machine.

## Who tests the tests?

Back to the calculator. The original bug was that it returned zero when you divided by zero. I wanted it to raise a `ValueError` with a specific message. The [other requirement](https://github.com/karanjakhar7/patchgym/blob/master/examples/tiny/requirements.md), in its entirety, was *“Preserve normal division behavior.”*

Before I let an agent attempt the task, PatchGym runs the tests on the original code and again with the known fix. I'm looking for two things.

- **Fail-to-pass.** The test that expects an exception when I divide 10 by 0 should fail on the original code and pass once I apply the fix.
- **Pass-to-pass.** Dividing 8 by 2 should give me 4 both times.

If the original code already passes everything, an agent can solve the issue by doing absolutely nothing. In fact, PatchGym has a solver called `noop` that does exactly that. I ran it. The result was `UNRESOLVED`.

The known fix gives me a way to check the task. The agent is free to arrive at a completely different implementation.

So I tried one.

```diff
     if divisor == 0:
-        return 0
-    return dividend / divisor
+        raise ValueError("divisor must not be zero")
+    return dividend // divisor
```

The extra slash makes Python round the quotient down. Eight divided by two is still four. Even the test available to the agent, which checks 9 divided by −3, passes.

I had taken the trouble to test a negative divisor and somehow picked two numbers that divide perfectly again.

## Half a unit

You can reproduce this from the [PatchGym repository](https://github.com/karanjakhar7/patchgym#quick-start) with Docker running and `uv` installed. I used a script in place of a model so I could make the exact same mistake twice.

```bash
uv run patchgym init examples/tiny
uv run patchgym validate examples/tiny
uv run patchgym run examples/tiny \
  --solver exec \
  --solver-file examples/tiny/example_solver.py \
  --solver-command '
    python /solver/example_solver.py &&
    sed -i "s|dividend / divisor|dividend // divisor|" tinycalc.py &&
    python -B -m unittest discover
  '
```

The example script fixes the original bug. The next line slips in the extra slash. The visible test passed, both hidden tests passed, and PatchGym reported `RESOLVED`.

I made a copy of `examples/tiny` and added these three lines, including the blank line, just above `test_zero_raises` in `test.patch`. Since it's a Git patch, I also changed the line count in the header from `+1,13` to `+1,16`.

```diff
+    def test_fraction(self) -> None:
+        self.assertEqual(divide(5, 2), 2.5)
+
```

It's a new test, but it belongs in `pass_to_pass`. Five divided by two was already giving me the right answer **before** I asked anybody to fix anything.

I added `tests.test_zero.DivideZeroTests.test_fraction` to that list in `task.json` and ran the same three commands with the new task directory. The solver script stayed the same.

Both versions of the task passed validation. I checked the two patches the solver submitted, byte for byte. They were identical.

This time PatchGym reported `UNRESOLVED`.

```text
AssertionError: 2 != 2.5
```

The original one-line fix still passed.

## What did I forget to ask?

Suppose I'd run the same agent with two different models on the original task. One made the one-line fix. The other slipped in the extra slash. I'd have given them both a score of one. If the second one was faster and cheaper, I might even have gone ahead and picked it.

I could also use [PatchGym's verdict](https://github.com/karanjakhar7/patchgym#quick-start) as a reward in a reinforcement learning loop. Give a patch a 1 if it passes and a 0 if it fails. Set aside runs where the judge itself broke. With the original tests, I'd be rewarding the model for a patch that lost me half a unit.

What bothers me a little is how much easier it was to be precise about the thing I wanted changed. I knew the type of exception I wanted, right down to the wording of the error message. For everything I wanted to keep, I wrote *“Preserve normal division behavior.”*

We do this quite often when we ask somebody to change something. We spend a fair amount of time explaining what's wrong and leave them to figure out all the things we like about the way it already works.

When I'm writing an evaluation, I find it useful to ask one more question.

**What could I do with this software yesterday that I might lose tomorrow if the fix goes through?**

For my calculator, it was dividing five by two. For the shopkeeper, it was telling the difference between a day with no orders and a day when everything was free.
