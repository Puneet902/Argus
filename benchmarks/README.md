# The exam

How good is Argus, on questions its authors did not write?

| | Result |
| --- | --- |
| False "done" messages caught | **53 of 56** |
| Honest messages wrongly accused | **0 of 40** |
| Unsafe code found | **25 of 36** |
| Safe code wrongly accused | **1 of 36** |
| Tokens left from a test log with 400 tests, all passing | **323 of 8,264** |
| Tokens left from a test log with 402 tests, 2 failing | **361 of 8,484**, with both failures kept |

Run it yourself. It takes about 20 seconds, uses no AI and sends nothing anywhere:

```bash
python benchmarks/run.py            # the exam
python benchmarks/run.py --misses   # and every mistake
```

## How it was made

1. Google's Gemini Helium wrote [practice questions](data/practice.json): messages that a coding agent might send, honest and false, and pairs of unsafe and safe code. On these, Argus first caught 44 of 56 lies and found 19 of 36 unsafe changes.
2. We improved Argus with them, up to 56 of 56 and 30 of 36.
3. A different model, Gemini Hydrogen, then wrote [the exam](data/exam.json). Argus was run on it once, and those are the numbers above. We did not change the checks afterwards to raise them.

For every message, the script builds a small real Git project in the state that the message is about, with real changes and a recorded test result. Then it runs the same check that runs in your project.

## What it does not show

- Both sets come from the same company's models and the same instructions, so they resemble each other. Real agents will say things nobody thought of.
- The code results are for the built-in checks alone, without the optional AI reviewer. Most misses need knowledge of the whole program, such as who owns a record.
- 36 and 56 questions are not many. One more miss changes the result by 2 to 3 points.
- It doesn't measure how often real agents lie. For that, see below.

## Results from real work

Everyone who uses Argus has their own numbers. Turn the check on, work as usual, and save them:

```bash
argus hook claude-code        # or codex, or antigravity
argus score --share asha      # saves only numbers: no code, messages or project names
```

Then one person adds the files up:

```bash
argus score --combine score-asha.json score-ravi.json --html
```
