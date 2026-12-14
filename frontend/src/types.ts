export type Role = "teacher" | "student" | "admin";

export interface User {
  id: string;
  email: string;
  name: string;
  role: Role;
}

export interface AppConfig {
  provider: string;
  model: string | null;
  demo_mode: boolean;
  ocr_engine: string;
  allow_signup: boolean;
  max_upload_mb: number;
}

export interface ExamStats {
  students: number;
  uploaded: number;
  pending: number;
  not_started: number;
  queued: number;
  processing: number;
  needs_attention: number;
  evaluated: number;
  needs_review: number;
  approved: number;
  published: number;
  failed: number;
  jobs_queued: number;
  jobs_running: number;
  jobs_failed: number;
}

export interface PartialRule {
  condition: string;
  marks: number;
}

export interface Criterion {
  id?: string;
  key?: string;
  title: string;
  description: string;
  max_marks: number;
  full_credit: string;
  partial_rules: PartialRule[];
  alternatives: string;
  common_mistakes: string;
  instructions: string;
}

export interface Penalty {
  id?: string;
  key?: string;
  description: string;
  marks: number;
}

export interface Question {
  id: string;
  parent_id: string | null;
  number: string;
  order_index: number;
  text: string;
  max_marks: number;
  question_type: string;
  instructions: string;
  choice_group: string | null;
  criteria: Criterion[];
  penalties: Penalty[];
}

export interface Validation {
  ready: boolean;
  exam_errors: string[];
  exam_warnings: string[];
  questions: Record<string, { errors: string[]; warnings: string[] }>;
  questions_total: number;
  paper_total: number;
  rules: string;
}

export interface ExamSummary {
  id: string;
  name: string;
  subject: string;
  course: string;
  semester: string;
  exam_date: string | null;
  max_marks: number;
  instructions: string;
  mark_step: number;
  has_question_paper: boolean;
  has_marking_scheme: boolean;
  answer_count: number | null;
  processing_paused: boolean;
  retention_days: number;
  published_at: string | null;
  created_at: string;
  question_count: number;
  stats: ExamStats;
}

export interface ExamDetail extends ExamSummary {
  questions: Question[];
  validation: Validation;
  stale_evaluations: number;
  stale_scripts: number;
}

export interface Flag {
  code: string;
  severity: "info" | "warning" | "blocking";
  message: string;
  page?: number | null;
}

export interface StudentRef {
  id: string;
  roll_number: string;
  name: string;
  email: string | null;
  program: string | null;
  has_account: boolean;
}

export type SubmissionStatus =
  | "uploaded"
  | "queued"
  | "processing"
  | "needs_attention"
  | "evaluated"
  | "needs_review"
  | "approved"
  | "published"
  | "failed";

export interface Submission {
  id: string;
  exam_id: string;
  anon_code: string;
  original_filename: string;
  page_count: number;
  status: SubmissionStatus;
  flags: Flag[];
  is_calibration: boolean;
  attention_acknowledged: boolean;
  error: string | null;
  total_ai: number | null;
  total_final: number | null;
  student: StudentRef | null;
  stale?: boolean;
  approved_at: string | null;
  created_at: string;
}

export interface PageInfo {
  index: number;
  width: number;
  height: number;
  rotation_correction: number;
  text_source: string;
  is_blank: boolean;
  excluded: boolean;
  quality: Record<string, unknown>;
}

export interface Job {
  id: string;
  submission_id: string;
  anon_code?: string;
  stage: string;
  status: string;
  attempts: number;
  max_attempts: number;
  last_error: string | null;
  run_after: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface SubmissionDetail extends Submission {
  pages: PageInfo[];
  jobs: Job[];
}

export interface Evidence {
  id: string;
  page_index: number;
  x: number;
  y: number;
  w: number;
  h: number;
  segment_keys: string[];
  excerpt: string;
  verified: boolean;
}

export interface CriterionEval {
  id: string;
  criterion_id: string | null;
  key: string;
  title: string;
  max_marks: number;
  ai: {
    status: string;
    marks: number;
    reason: string;
    partial_rule: string | null;
    requires_review: boolean;
    review_reason: string | null;
  };
  final: { status: string; marks: number; reason: string };
  teacher_comment: string;
  overridden: boolean;
  overridden_at: string | null;
  evidence: Evidence[];
}

export interface PenaltyEval {
  id: string;
  key: string;
  description: string;
  max_marks: number;
  ai_applied: boolean;
  ai_marks: number;
  ai_reason: string;
  final_applied: boolean;
  final_marks: number;
}

export interface QuestionEval {
  id: string;
  question_id: string;
  question_number: string;
  question_text: string;
  max_marks: number;
  answer_state: string;
  provider: string;
  model: string;
  is_mock: boolean;
  ai_score: number;
  final_score: number;
  ai_feedback: string;
  final_feedback: string;
  teacher_note: string;
  requires_review: boolean;
  review_reasons: string[];
  teacher_edited: boolean;
  reviewed: boolean;
  stale: boolean;
  failed: boolean;
  criteria: CriterionEval[];
  penalties: PenaltyEval[];
  identification: {
    method: string;
    confidence: string;
    needs_review: boolean;
    notes: string;
    segment_count: number;
  } | null;
}

export interface EvaluationDetail {
  submission: Submission;
  exam: { id: string; name: string; mark_step: number; max_marks: number; rules: string | null };
  questions: QuestionEval[];
  leaf_questions: { id: string; number: string; max_marks: number }[];
  prev_id: string | null;
  next_id: string | null;
}

export interface Segment {
  key: string;
  page_index: number;
  kind: string;
  text: string;
  x: number;
  y: number;
  w: number;
  h: number;
  source: string;
  legible: boolean;
}

export interface AnnotationBox {
  basis?: "ai" | "final";
  criterion_evaluation_id: string;
  evidence_id?: string;
  marker: string;
  status: string;
  color: string;
  page_index: number;
  x: number;
  y: number;
  w: number;
  h: number;
  /** Short note shown beside the box (the first box of a criterion on a page carries it). */
  note?: { title: string; marks: string; text: string };
}

export interface Layout {
  segments: Segment[];
  assignments: {
    question_id: string;
    segment_keys: string[];
    method: string;
    confidence: string;
    needs_review: boolean;
    notes: string;
  }[];
  annotations: AnnotationBox[];
}

export interface StudentResultSummary {
  id: string;
  exam: { name: string; subject: string; course: string; semester: string; date: string | null };
  total: number;
  max_total: number;
  published_at: string;
}

export interface StudentResult {
  id: string;
  published_at: string;
  exam: { name: string; subject: string; course: string; semester: string; date: string | null };
  total: number;
  max_total: number;
  rules?: string;
  questions: {
    number: string;
    counted?: boolean;
    text: string;
    max_marks: number;
    score: number;
    feedback: string;
    criteria: {
      key: string;
      title: string;
      max_marks: number;
      marks: number;
      status: string;
      feedback: string;
      criterion_evaluation_id: string;
    }[];
    penalties: { description: string; marks: number }[];
  }[];
  pages: { index: number; width: number; height: number }[];
  annotations: AnnotationBox[];
  legend: { color: string; label: string }[];
}
