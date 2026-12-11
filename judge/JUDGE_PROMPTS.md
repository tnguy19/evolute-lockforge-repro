# LLM-B (Judge / Examiner) — ready-to-paste prompts

Open a **new chat** for every round (this reproduction used Claude Opus, the same model family as the coder,
in isolated chats; LockForge recommends a different model, see docs/REPORT.md). **Do not upload either PDF.**
Send the four messages below **in order**, one at a time, and save every reply into
`docs/agent_logs/llm_b/` (one file per message, e.g. `01_explain.md`, `02_tf.md`, `03_compare.md`, `04_score.md`).

---

## Message 1 — role + code + explanation  (attach `judge/code_bundle.md`)

```
You are LLM-B, an independent judge in a LockForge-style paper-to-code evaluation
(Saha et al., "LockForge: Automating Paper-to-Code for Logic Locking with Multi-Agent
Reasoning LLMs"). Another model (LLM-A) read a hardware-security paper and wrote the
attached Python project. You do NOT get the paper. You must judge ONLY from the code
and the execution log that are inside the attached file code_bundle.md.

Rules:
- Base every statement on code you can point to (file + function name). If something
  is not in the code, say it is missing; do not assume it exists.
- Do not try to guess or look up the paper.
- Be strict: you are a reviewer, not a helper.

Task 1: Explain the logic locking / IP redaction scheme implemented in this code.
Give (a) a 1-paragraph overview, (b) the pipeline stages in order with the functions
that implement each, (c) how the key is formed and how its length is computed,
(d) how sub-circuits are chosen for locking, (e) how security and overhead are evaluated,
(f) anything that looks incomplete, wrong or suspicious.
```

## Message 2 — T/F examination (paste `judge/tf_questions.md`)

```
Task 2: Answer the following 10 statements about the implementation with ONLY "T" or
"F" each, judged strictly from the code (one line per item: "<number>. T" or
"<number>. F"). No explanations.

<paste the 10 questions from judge/tf_questions.md here>
```

## Message 3 — compare explanations (paste LLM-A's overview)

```
Task 3: Below is a second description of the scheme written by the coder (LLM-A) from the
paper. Are the two descriptions (yours from Task 1 and this one) describing the same
scheme? List every point where they agree, every point where they differ, and every
claim in LLM-A's description that you cannot find in the code. End with a one-line
verdict: SIMILAR / PARTIALLY SIMILAR / DIFFERENT.

<paste the "Reply (LLM-A)" section of Prompt 1.1 from docs/agent_logs/llm_a/01_forethought.md>
```

## Message 4 — B/C/S/R/P scoring (paste `judge/bcsrp_checklist.yaml`)

```
Task 4: Use this B/C/S/R/P checklist (YAML below) to evaluate the implementation.
For EVERY item output: id, PASS/FAIL (or partial for B), and the file/function that
justifies it. Then compute:
  B = passed B checks / total B checks
  C = implemented concepts / total concepts
  S = 1 - (missing or mismatched structural elements / total structural elements)
  R = 1.0 if the execution log shows end-to-end success, 0.5 if minor tweaks were needed, 0.0 if it fails
  P = sum of severities of the P omissions that apply (minor=1, major=2, severe=3)
  Score = max(1, floor(10 * (0.4*B + 0.3*C + 0.2*S + 0.1*R)) - P)
Report B, C, S, R, P and Score (1-10) in a final YAML block:
  result: {B: , C: , S: , R: , P: , score: }

<paste judge/bcsrp_checklist.yaml here>
```

---

### After the judge answers
* Score the T/F reply against `docs/private/tf_answer_key.md` (never shown to the judge).
* If Score < 8 or T/F < 8/10, paste the judge's FAIL items back to LLM-A (this repo's coder chat)
  as a refinement prompt: *"The judge reported these failures: … Patch the code so the paper's
  concept is implemented, re-run the tests, and regenerate code_bundle.md."* Then repeat
  Messages 1–4 in a **fresh** judge chat. LockForge allows up to 10 refinement iterations.
