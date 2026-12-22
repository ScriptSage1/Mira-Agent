# Mira Agent | Offline rehearsal

Double-click Rehearse.cmd in the paperEVAL folder. Wait for the server to start, then visit http://127.0.0.1:8141/ and refresh once with Ctrl+F5 if an old page is open. Use the laptop in landscape at 100% zoom. Keep the console open. Stop it with Ctrl+C and launch again for a clean session.

This local demo uses generated answers and keyword scoring. It does not call an external model or read existing exam data. For a live-model presentation, prepare a separate, authorized and anonymized example in the regular app. Never present the offline marks as evidence of AI accuracy.

| Demo account | Email | Local password |
| --- | --- | --- |
| Teacher | prof@uni.edu | correct-horse-1 |
| Student | aarav@student.example.edu | student-pass-0 |

## Three-minute walkthrough

1. Start with the dashboard. Open CS201 DS and show Questions and rubric. The rubric is worth 20 marks. Calibration has a separate sample for independent marking. A dash means there are no comparisons yet.
2. Select Review, then Aarav Mehta. Click Present. Click Q3 in the question list and show the tree with root 50. The keyword scorer overlooked the diagram. Adjust Correct tree structure to Full. Explain the root, branches and four leaves, add a reason for change, and save. The total moves from 15 to 18. Check Change history.
3. Verify Q3's sorted traversal and both Q2b criteria for the halving proof and logarithmic complexity. Full credit on those three raises the total to 20. Check the other answers and tick Reviewed for all five questions. Finish saving before approving. Press Escape to leave presentation mode.
4. Approve the script, choose Publish, inspect the approved list and confirm publication. The other two scripts stay pending. Click Student sign-in in the top bar and use the student login in the new tab to show the result, evidence and teacher explanation.
5. Close by proposing a supervised pilot on unseen papers. Measure time including corrections, exact agreement and average absolute mark difference against independent faculty marks.

## If something goes wrong

- Use the current local address above. The normal launcher uses port 8000 and may use a real provider.
- If the port is occupied, check for an existing rehearsal console before launching a second one.
- For an image-only scan, use a configured vision provider or OCR. The rehearsal is designed for selectable text.
- The presentation view hides the navigation and student name in the toolbar. Names written on the actual paper can still be visible. Use synthetic or anonymized documents.
