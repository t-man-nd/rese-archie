# Stage 1: Discover

Goal: a question worth answering, with evidence that it has not been answered already.

## Steps

1. **Intake.** Ask in one message for whatever is not already known: topic, field, who would use the result, data or equipment available, deadline, candidate venue, paper language. The answers rule out more ideas than any scoring does.

2. **First search.** `RP lit search "<topic>" --max 300`, then `RP lit list --top 40`. Use two or three differently worded queries; add English ones if the topic was given in Vietnamese. If arxivLM is not running, the command prints how to start it. Any other scholarly search is an acceptable fallback, but log which one was used.

3. **Map the field.** From titles first, then `RP lit show <n> ...` for about 20 abstracts. Write down what is agreed, what is contested, and what authors themselves list as open.

4. **Brainstorm.** Ask the user for their own ideas first. Then offer 3 to 5 candidate questions, labelled as yours, each coming from a different kind of gap:
   - conflicting findings
   - an untested population, setting or language
   - a method never applied to this problem
   - a practical need that nobody has measured
   - an assumption everyone makes and nobody tests

5. **Try to kill each idea.** For every candidate still standing, run a search whose aim is to find the paper that already did it. Record the closest prior work and the exact difference. "Nobody has studied X" is not a gap until you can also say why X matters.

6. **Choose.** Compare candidates on five points, one line of reasoning each, without adding up scores: feasible with the user's data and time, novel against the closest prior work, useful to a named group, ethical, interesting if the result is negative. The user chooses.

7. **Core papers.** `RP lit add <n> ...` for the 8 to 20 papers the study rests on. The user obtains full texts for the 3 to 5 closest ones; read those properly.

## Write

`brief.md`: question; 2 or 3 sub-questions; in and out of scope; contribution in one sentence; who uses the result and for what decision; hypotheses if any; target venue with word limit, structure and citation style; paper language; what result would show the idea is wrong.

`core.md`: the searches run (query, date, source, count), then a table: key, what it found, how it differs from this study, read as fulltext or abstract.

`notes.md`: one section per core paper, in this form. Later stages load single sections, so keep each under 120 words.

```
## smith2024
read: fulltext
Finding: ... (p. 6)
Method and sample: ...
Limits: ...
Use for: introduction, comparison in discussion
```

## Gate 1

Show the question, the closest prior work and the difference, the user of the result, and the biggest risk to feasibility. State the limit of the search: abstracts from five sources, on a given date. Do not claim "the first study to ..."; write "we found no study that ... in <sources> as of <date>".
