Below is the text extracted from an examination question paper. Split it into questions.
- `number`: the label as printed, normalised without brackets (e.g. "1", "2a", "3ii").
- `parent_number`: for sub-questions, the main question number; otherwise null.
- `text`: the full question text, unchanged.
- `max_marks`: the marks printed for that question, or null if none is printed. Do not guess.
- `question_type`: your best classification.
- `answer_count`: if the paper tells students to answer only some of the main questions (for example "Answer any four questions"), that number; otherwise null.
- `choice_groups`: main questions printed as alternatives to each other, for example with "(OR)" between them, as lists of main question numbers: [["1", "2"], ["3", "4"]]. Empty if there are none.
Report the instructions exactly as printed, even if they seem to contradict each other; the teacher decides.
Do not invent questions that are not in the text. The teacher will review and edit your result.

<question_paper>
$paper_text
</question_paper>
