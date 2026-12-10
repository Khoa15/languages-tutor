export type Level = 'A1' | 'A2' | 'B1' | 'B2' | 'C1' | 'C2'
export const LEVELS: Level[] = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2']
export const LEVEL_LABELS: Record<Level, string> = {
  A1: 'A1 – Mới bắt đầu',
  A2: 'A2 – Sơ cấp',
  B1: 'B1 – Trung cấp',
  B2: 'B2 – Trung cấp trên',
  C1: 'C1 – Cao cấp',
  C2: 'C2 – Thành thạo',
}

export interface Me {
  id: string
  email: string
  display_name: string | null
  ai_consent: boolean
  onboarding_completed: boolean
  languages: { code: string; level: Level }[]
}

export interface Profile {
  display_name: string | null
  native_language: string
  interests: string[]
  sessions_per_week: number
  minutes_per_session: number
  onboarding_completed: boolean
  languages: { code: string; self_level: Level | null; test_level: Level | null; level: Level }[]
  last_placement_test_at: string | null
}

export interface Goal {
  id: string
  title: string
  description: string | null
  target_level: Level | null
  deadline: string | null
  status: 'active' | 'achieved' | 'dropped'
}

export interface PlacementQuestion {
  index: number
  type: 'mcq' | 'writing'
  passage: string | null
  prompt: string
  options: string[] | null
}

export interface PlacementTest {
  id: string
  status: 'in_progress' | 'completed' | 'abandoned'
  self_level: Level
  answered: number
  total: number
  current_question: PlacementQuestion | null
  result_level: Level | null
  final_level: Level | null
}

export interface VoiceSettings {
  voice: string
  speed: number
  autoplay: boolean
}

export interface ChatSession {
  id: string
  title: string
  language: string
  created_at: string
  last_message_at: string | null
}

export interface ConversationCard {
  kind: 'conversation'
  id: string
  status: 'active' | 'finished'
  title: string
  scenario: string
  level: Level
  your_role: string
  tutor_role: string
  setting: string
  goals: string[]
  key_phrases: string[]
  opening_line: string
  summary?: string | null
}

export interface QuestionCard {
  kind: 'question'
  id: string
  type: 'mcq' | 'fill' | 'short_answer'
  skill: string
  level: Level
  topic: string
  prompt: string
  options: string[] | null
  result: { correct: boolean; feedback: string; correct_answer: string | null } | null
}

export type ChartType = 'line' | 'bar' | 'pie' | 'table' | 'mixed' | 'process' | 'map'

/** Chart spec v1 sent by the backend: the same data is used to grade the learner's answer. */
export interface ChartSpec {
  version: 1
  chart_type: ChartType
  title: string
  description: string
  unit: string
  x_label: string | null
  y_label: string | null
  categories: string[]
  series: { name: string; values: number[]; mark: 'line' | 'bar' | null }[]
  stacked: boolean
  table: { columns: string[]; rows: { label: string; values: (number | null)[] }[] } | null
  stages: { label: string; detail: string }[]
  cyclic: boolean
  maps: {
    label: string
    features: { name: string; kind: string; x: number; y: number; w: number; h: number }[]
  }[]
  note: string
}

export type Task1Criterion =
  | 'task_achievement'
  | 'coherence_cohesion'
  | 'lexical_resource'
  | 'grammatical_range_accuracy'

export interface Task1Submission {
  id: string
  essay: string
  created_at: string
  scores: Record<Task1Criterion, number>
  overall: number
  feedback: Record<Task1Criterion, string>
  word_count: number
  overview_present: boolean
  covered_features: string[]
  missed_features: string[]
  figures: { matched: string[]; unmatched: string[] }
  method: 'llm' | 'heuristic'
  inaccurate_figures?: string[]
  improvements?: string[]
  model_overview?: string | null
}

export interface IeltsTask1Card {
  kind: 'ielts_task1'
  id: string
  chart_type: ChartType
  level: Level
  topic: string
  prompt: string
  spec: ChartSpec
  min_words: number
  time_minutes: number
  attempts: number
  submission: Task1Submission | null
}

export type Card = ConversationCard | QuestionCard | IeltsTask1Card

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant' | 'event'
  content: string
  modality: 'text' | 'voice'
  interrupted: boolean
  cards: Card[]
  tools: string[]
  rating: number | null
  created_at: string
  pending?: boolean
}

export type OrbState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'interrupted' | 'error'

export interface RoadmapStep {
  id: string
  index: number
  skill: string
  topic: string
  level: Level
  activity: 'lesson' | 'conversation' | 'quiz' | 'reading'
  scenario: string | null
  objectives: string[]
  status: 'todo' | 'in_progress' | 'done'
  cefr_description?: string | null
}

export interface Milestone {
  id: string
  index: number
  title: string
  target_level: Level
  due_date: string | null
  criteria: string | null
  steps: RoadmapStep[]
}

export interface Roadmap {
  roadmap_id: string
  version: number
  trigger: string
  reason: string
  rationale: string
  created_at: string
  milestones: Milestone[]
}

export interface RoadmapSnapshot {
  status: 'none' | 'pending' | 'ready' | 'failed'
  roadmap: Roadmap | null
  next_step: RoadmapStep | null
  version: number | null
  error: string | null
  fetched_at: string | null
}

export interface VersionSummary {
  version: number
  trigger: string
  reason: string
  rationale: string
  created_at: string
}

export type DocumentStatus = 'uploading' | 'uploaded' | 'processing' | 'ready' | 'failed' | 'deleting'

export interface DocumentItem {
  id: string
  kind: 'personal' | 'knowledge'
  title: string
  filename: string
  ext: 'pdf' | 'docx' | 'txt' | 'md'
  size_bytes: number
  status: DocumentStatus
  stage: string | null
  progress: number
  error_code: string | null
  error_message: string | null
  chunk_count: number
  tutor_enabled: boolean
  required: boolean
  language: string | null
  level: Level | null
  doc_type: string | null
  topics: string[]
  created_at: string
}

export interface KnowledgeItem {
  id: string
  kind: 'style' | 'role' | 'rule'
  title: string
  content: string
  enabled: boolean
}

export type QualityGrade = 'good' | 'fair' | 'poor' | 'unknown'

export interface DocumentQuality {
  document_id: string
  title: string
  self_test: {
    found: number
    total: number
    mrr: number
    grade: QualityGrade
    method: 'llm' | 'heuristic'
    questions: { q: string; rank: number | null; found: boolean }[]
    checked_at: string
  } | null
  self_test_pending: boolean
  warnings: (
    | 'scan_suspected'
    | 'empty_pages'
    | 'little_text'
    | 'images_not_read'
    | 'images_vision_off'
    | 'images_failed'
    | 'images_over_limit'
  )[]
  stats: {
    pages?: number
    chars?: number
    empty_pages?: number
    tables?: number
    chunks: number
    images_found?: number
    images_kept?: number
    images_described?: number
    images_failed?: number
    images_not_read?: number
    images_small?: number
    images_duplicate?: number
    images_over_limit?: number
    images_unreadable?: number
    vision_status?: VisionStatus
    vision_provider?: VisionProviderId | null
    vision_model?: string | null
  }
  uses_30d: number
  last_used: string | null
  answers: { count: number; faithfulness: number | null }
}

export interface QualitySummary {
  overview: {
    documents: number
    retrieval: { found: number; total: number; rate: number | null }
    faithfulness: number | null
    answer_relevancy: number | null
    context_precision: number | null
    answers_evaluated: number
    ratings: { up: number; down: number }
  }
  documents: DocumentQuality[]
  low_answers: { message_id: string; question: string | null; faithfulness: number; created_at: string }[]
}

export type VisionProviderId = 'local' | 'openrouter' | 'openai' | 'nim' | 'mock'
export type VisionStatus =
  | 'none'
  | 'ok'
  | 'partial'
  | 'unavailable'
  | 'timeout'
  | 'disabled'
  | 'no_consent'
  | 'no_key'
  | 'not_configured'

export interface VisionSettings {
  enabled: boolean
  provider: Exclude<VisionProviderId, 'mock'>
  model: string | null
  effective_model: string
  local_endpoint: string | null
  has_api_key: boolean
  api_key_hint: string | null
  cloud_consent: boolean
  cloud_consent_at: string | null
  options: {
    local_endpoints: string[]
    providers: { id: Exclude<VisionProviderId, 'mock'>; label: string; cloud: boolean; default_model: string; server_key: boolean }[]
  }
}
