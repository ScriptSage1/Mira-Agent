"""Demo exam built around a real handwritten Software Engineering answer sheet.

There is no question paper for the sheet, so the questions below are reconstructed from the answers it
contains, and the typed question paper this module generates says so. Each rubric describes a correct
answer, not this student's answer.

The sheet is handwritten with no text layer. The demo (mock) provider cannot read handwriting, so this
script stops at "needs attention" until a real model is configured; the app never invents its text.
"""
from __future__ import annotations

from pathlib import Path

ANSWER_SHEET = Path(__file__).parent / "files" / "se_answer_sheet.pdf"

EXAM = dict(
    name="SE301 Software Engineering — End-semester",
    subject="Software Engineering",
    course="B.Tech CSE",
    semester="Semester 5",
    max_marks=45,
    mark_step=0.5,
    instructions="Award marks for correct concepts even if wording differs. Accept any clear diagram notation. "
                 "Do not penalise spelling or handwriting.",
)

STUDENT = ("SE24001", "Demo Student", "student@demo.mira-agent.local")

PROGRAM_5A = ("1. input(x, y)\n2. if x > y then\n3.     z = x - y\n4. else\n       z = y - x\n   endif\n"
              "5. output(z)\n6. output('End Program')")

# number, parent, text, marks, type
QUESTIONS = [
    ("1", None, "Cohesion, coupling and object-oriented analysis.", 10, "descriptive"),
    ("1a", "1", "Define cohesion and coupling. Explain the levels of cohesion and of coupling, and the "
                "relationship between cohesion and coupling.", 5, "descriptive"),
    ("1b", "1", "What is object-oriented analysis? Explain class and object, and draw an object diagram for an "
                "ATM system and its surrounding entities.", 5, "diagram"),
    ("3", None, "Risk management and user interface design.", 10, "descriptive"),
    ("3a", "3", "What is risk management? Explain the steps of the risk management process with an example.",
     5, "descriptive"),
    ("3b", "3", "Explain the steps followed in the user interface design process.", 5, "descriptive"),
    ("4", None, "Project estimation and scheduling.", 10, "descriptive"),
    ("4a", "4", "Explain the size, effort, duration and cost parameters of software project estimation, and the "
                "order in which they are estimated.", 5, "descriptive"),
    ("4b", "4", "What is software project scheduling? Give its advantages and disadvantages.", 5, "descriptive"),
    ("5", None, "Testing.", 10, "descriptive"),
    ("5a", "5", "For the program below, draw the control flow graph, compute the cyclomatic complexity and derive "
                "one test case for each independent path.\n" + PROGRAM_5A, 5, "programming"),
    ("5b", "5", "Differentiate between verification and validation, with reference to the V-model.", 5, "diagram"),
    ("6", None, "Reliability.", 5, "mathematical"),
    ("6b", "6", "A system was in operation for a total of 10,000 hours and failed 5 times. Calculate (i) the mean "
                "time to failure (MTTF) and (ii) the failure rate.", 5, "mathematical"),
]


def _c(title, marks, description, full_credit="", partial=(), alternatives="", mistakes=""):
    return dict(title=title, max_marks=marks, description=description, full_credit=full_credit,
                partial_rules=[{"condition": c, "marks": m} for c, m in partial],
                alternatives=alternatives, common_mistakes=mistakes)


RUBRIC = {
    "1a": [
        _c("Cohesion defined", 1, "Cohesion is the degree to which the elements of one module belong together / "
           "work towards a single task.", alternatives="'measure of how focused a module is'"),
        _c("Levels of cohesion", 1.5, "Lists the levels of cohesion in order: coincidental, logical, temporal, "
           "procedural, communicational, sequential, functional (functional is best).",
           "At least six levels in the right order, with functional identified as the most desirable.",
           [("Four or five levels, or all levels without order", 1), ("Two or three levels", 0.5)]),
        _c("Coupling defined", 1, "Coupling is the degree of interdependence between modules."),
        _c("Levels of coupling", 1, "Lists the levels of coupling: content, common, external, control, stamp, "
           "data (data coupling is best / lowest).",
           partial=[("Three to five levels, or levels without saying which is best", 0.5)]),
        _c("Relationship", 0.5, "States that good design aims for high cohesion and low coupling (they are "
           "inversely related)."),
    ],
    "1b": [
        _c("OOA defined", 1, "Object-oriented analysis models the problem domain as interacting objects/classes "
           "identified from the requirements."),
        _c("Class and object", 1.5, "A class is a blueprint with attributes and operations; an object is an "
           "instance of a class with its own attribute values.",
           partial=[("Only one of class or object explained correctly", 0.5)]),
        _c("ATM object diagram", 2.5, "A diagram showing the ATM and surrounding entities (e.g. customer, bank, "
           "account) with attributes and links between them.",
           "At least three relevant entities, each with sensible attributes, and labelled links.",
           [("Relevant entities and links but attributes missing or unlabelled links", 1.5),
            ("Entities shown without links", 1)],
           alternatives="Class-diagram notation is acceptable if objects are clearly the ATM domain."),
    ],
    "3a": [
        _c("Risk and risk management defined", 1, "Risk is a potential problem that may or may not occur, "
           "measured by probability and impact; risk management identifies, analyses, plans for and monitors "
           "risks to reduce their impact."),
        _c("Steps of the process", 2.5, "Explains risk identification, risk analysis (probability and impact), "
           "risk planning (avoidance/mitigation/contingency) and risk monitoring.",
           "All four steps, each with a short explanation.",
           [("Three steps explained", 1.5), ("Steps only named, not explained", 1)]),
        _c("Example", 1.5, "Applies the process to a concrete example (e.g. data loss on power failure in an ATM).",
           partial=[("Example given for only one or two steps", 1)]),
    ],
    "3b": [
        _c("Requirement / user analysis", 1.5, "Understanding users, their tasks and the environment before "
           "designing the interface."),
        _c("Interface design / prototyping", 2, "Designing the interface (layout, navigation, interaction) and "
           "building prototypes to try it.", partial=[("Mentioned without explanation", 1)]),
        _c("Evaluation / testing", 1.5, "Validating the interface with users and iterating on the design.",
           partial=[("Testing mentioned without user evaluation or iteration", 0.5)]),
    ],
    "4a": [
        _c("Size", 1, "Size measured in KLOC or function points; the independent parameter."),
        _c("Effort", 1, "Effort in person-months, a function of size, e.g. E = a(KLOC)^b (COCOMO).",
           alternatives="Any correct COCOMO mode constants"),
        _c("Duration", 1, "Development time, a function of effort, e.g. D = c(E)^d."),
        _c("Cost", 1, "Cost is a function of effort and duration (e.g. effort × rate)."),
        _c("Order of estimation", 1, "States the order size → effort → duration → cost and why "
           "(each depends on the previous)."),
    ],
    "4b": [
        _c("Scheduling defined", 1.5, "Project scheduling orders the activities of the project over time with "
           "milestones and deliverables, and assigns resources."),
        _c("Milestones and deliverables", 1, "Explains milestones and deliverables (e.g. SRS at the end of "
           "requirements analysis)."),
        _c("Advantages", 1.5, "At least two advantages, e.g. completing on time, clear targets, tracking progress.",
           partial=[("One advantage", 0.5)]),
        _c("Disadvantages", 1, "At least one disadvantage, e.g. hard to schedule large projects up front, "
           "schedules slip."),
    ],
    "5a": [
        _c("Control flow graph", 1.5, "A control flow graph with nodes for input, the decision, both branches, "
           "the merge/output and the end, with correct edges.",
           partial=[("Graph with one wrong or missing edge", 1)]),
        _c("Cyclomatic complexity", 2, "Computes V(G) = 2, e.g. E − N + 2 or number of decisions + 1, with "
           "working shown.", "Correct value with a correct formula and counts.",
           [("Correct value without working", 1), ("Correct formula, wrong counts", 1)],
           alternatives="P + 1 = 2 (one predicate node); number of regions = 2"),
        _c("Paths and test cases", 1.5, "Two independent paths (x > y and x ≤ y), each with a test case and "
           "expected output, e.g. (10, 8) → 2 and (8, 18) → 10.",
           partial=[("Paths listed without test cases, or test cases without expected output", 0.5)]),
    ],
    "5b": [
        _c("Verification", 1.5, "Verification checks the product is built right: it meets its specification "
           "(reviews, inspections, static checks).", alternatives="'Are we building the product right?'"),
        _c("Validation", 1.5, "Validation checks the right product is built: it meets the user's needs "
           "(testing against requirements).", alternatives="'Are we building the right product?'"),
        _c("V-model", 2, "V-model diagram pairing each development phase with its test phase "
           "(requirements–acceptance, system design–system test, architecture–integration, module–unit).",
           partial=[("Diagram with only two or three correct pairings", 1)]),
    ],
    "6b": [
        _c("MTTF", 2.5, "MTTF = total operating time / number of failures = 10,000 / 5 = 2,000 hours.",
           "Formula, substitution and the answer with units.",
           [("Correct answer without the formula or units", 1.5)]),
        _c("Failure rate", 2.5, "Failure rate λ = 1 / MTTF = 1 / 2,000 = 0.0005 failures per hour.",
           "Formula and the correct value.", [("Correct formula, arithmetic error", 1.5)],
           mistakes="0.001 or 0.005 per hour"),
    ],
}


def question_paper_pdf() -> bytes:
    """A typed question paper for the demo exam, marked as reconstructed from the answer sheet."""
    import pymupdf as fitz

    doc = fitz.open()
    page = doc.new_page()
    y = 60.0

    def write(text: str, size: float = 10.5, bold: bool = False, gap: float = 6):
        nonlocal y, page
        font = "hebo" if bold else "helv"
        text = text.replace("—", "-").replace("–", "-").replace("×", "x").replace("→", "->")  # base-14 font has no glyphs for these
        box = 400.0
        if y + box > 800:  # measure first; start a new page if it would not fit
            probe = fitz.open().new_page()
            need = box - probe.insert_textbox(fitz.Rect(60, 0, 540, box), text, fontsize=size, fontname=font)
            if y + need > 800:
                page = doc.new_page()
                y = 60.0
        left = page.insert_textbox(fitz.Rect(60, y, 540, y + box), text, fontsize=size, fontname=font)
        y += box - left + gap

    write(EXAM["name"], 14, True, 2)
    write(f"{EXAM['course']} · {EXAM['semester']} · Maximum marks {EXAM['max_marks']}", 10, gap=2)
    write("Demo question paper reconstructed from the answer sheet; not an original paper.", 9, gap=14)
    for num, parent, text, marks, _ in QUESTIONS:
        if parent is None:
            write(f"{num}. {text}  [{marks} marks]", 11, True, 4)
        else:
            write(f"   ({num[-1]}) {text}  [{marks} marks]", 10.5)
    data = doc.tobytes()
    doc.close()
    return data
