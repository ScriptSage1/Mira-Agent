<questions>
$questions_block
</questions>

<answer_sheet script="$anon_code">
Each line is one located segment, in page order: [segment-id] (page) text.
$segments_block
</answer_sheet>

<automatic_label_detection>
A simple label detector produced this first guess (it can be wrong, e.g. with numbered lists inside an answer):
$heuristic_block
</automatic_label_detection>

Assign the answer sheet's segments to the questions they answer.
- Students may answer out of order, skip questions, continue an answer on a later page ("contd.", "see page 4"), or write numbered points inside an answer — a numbered point is not a new question.
- A segment belongs to at most one question. Header content (name, roll number, instructions) and rough work belong in `unassigned_segment_ids`.
- Only use question numbers from the list above, written exactly as listed. Leave out questions with no answer.
- Only use segment ids that appear in square brackets above, copied exactly (e.g. `p3-s2`). Never invent an id.
- Use confidence `low` when the mapping is a guess, and explain in `note`.
$repair_note
Return the JSON object.
