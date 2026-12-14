Read the teacher's marking scheme and return one rubric per question part it covers.

The examination's parts, with their marks:
<questions>
$questions
</questions>

For each part the scheme covers, return:
- `question_number`: the part's number exactly as listed above (for example "1a", "5b").
- `criteria`: one entry per marking point, in the order written:
  - `title`: a short name for the point (a few words).
  - `max_marks`: the marks written for that point.
  - `description`: what the answer must show for that point, in the teacher's words (expand abbreviations only).
  - `partial_rules`: smaller amounts the teacher allows for that point, e.g. "(4 named = 0.5)" becomes {"condition": "At least four named without explanation", "marks": 0.5}; "0.5 each" on a 1.5-mark point becomes rules for 0.5 and 1. Empty when none are written.
  - `alternatives`: other acceptable answers the teacher wrote for that point, or "".

Also return:
- `general_notes`: marking instructions that apply to the whole paper (for example "accept equivalent answers"), one per item, in the teacher's words. Leave out the sheet's header details (exam name, date, course, time allowed, total marks) and answering rules such as "any four" or "(OR)": the application already holds those.
- `unreadable`: anything you could not read with confidence (say which part and what), or an empty list.

Worked answers, diagrams or sketches on the sheet belong to the criterion they illustrate: summarise them in that criterion's `description` (for example "CFG nodes 1-6, E = 6, N = 6, V(G) = 2").

<marking_scheme>
$scheme_text
</marking_scheme>
