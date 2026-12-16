# Task queue

One file per task: `T###-short-name.md` with this header, then notes appended by each agent.

```
id: T001
lane: thumbnails
tier: 1
status: todo | doing | qa | owner | done | held
owner_gate: none | send | publish | approve | spend
brief: one paragraph
```
Order of work: tier 1 first, then tier 2, then tier 3. Done tasks stay for the weekly review, then move
to queue/done/.
