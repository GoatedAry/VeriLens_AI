export interface HotspotSpec {
  id: string;
  index: string;
  shortLabel: string;
  title: string;
  subsystem: string;
  summary: string;
  technology: string;
  role: string;
  output: string;
  /** Hotspot coordinate on the inspection canvas (percentage of frame) */
  x: number;
  y: number;
  /** Subtle camera transform focusing this subsystem */
  focusScale: number;
  focusOriginX: number;
  focusOriginY: number;
}

export interface EvidenceTab {
  id: 'retrieve' | 'verify' | 'synthesize';
  index: string;
  label: string;
  kicker: string;
  title: string;
  description: string;
  telemetryLabel: string;
  modeColor: string;
  modules: string[];
}

export interface TransmissionFrame {
  index: string;
  kicker: string;
  lines: [string, string];
  cta: string;
}

export interface ArchivePlate {
  id: string;
  src: string;
  alt: string;
  cardLabel: string;
  caption: string;
  plateCode: string;
}

export const LANDING_ASSETS = {
  heroBgChamber: '/landing-assets/hero-bg-chamber.jpg',
  heroHorizonStructure: '/landing-assets/hero-horizon-structure.jpg',
  heroRobot: '/landing-assets/hero-robot.png',
  section02Observatory: '/landing-assets/section-02-observatory.jpg',
  section03RobotPortrait: '/landing-assets/section-03-robot-portrait.png',
  archive01EvidenceMatrix: '/landing-assets/archive-01-evidence-matrix.jpg',
  archive02LensCore: '/landing-assets/archive-02-lens-core.jpg',
} as const;

export const HERO_UNIT_SCAN = {
  eyebrow: 'Autonomous unit scan / VL-01',
  name: 'VERILENS\nSENTINEL',
  description:
    'An evidence-first investigation system designed to inspect claims, articles, URLs, and images without assumption.',
  specs: [
    { label: 'Architecture', value: 'LangGraph + MCP' },
    { label: 'Inference', value: 'DeBERTa NLI' },
    { label: 'Status', value: 'Optics calibrated' },
  ],
} as const;

export const ROBOT_HOTSPOTS: HotspotSpec[] = [
  {
    id: 'optical-forensics',
    index: '01',
    shortLabel: 'Optical Forensics',
    title: 'Optical Forensics',
    subsystem: 'Primary Aperture Array',
    summary:
      'Inspects submitted images for AI-generated manipulation signatures while extracting embedded text from screenshots, posters, and documents.',
    technology: 'AI-Generated Image Detection · EasyOCR',
    role: 'Visual authenticity & text extraction',
    output: 'Forensic signals + OCR transcript',
    x: 81.8,
    y: 61.5,
    focusScale: 1.24,
    focusOriginX: 80,
    focusOriginY: 60,
  },
  {
    id: 'semantic-intelligence',
    index: '02',
    shortLabel: 'Semantic Intelligence',
    title: 'Semantic Intelligence',
    subsystem: 'Upper Gimbal Encoder',
    summary:
      'Transforms textual claims, excerpts, and source passages into dense vector embeddings so related evidence aligns by meaning rather than keyword overlap.',
    technology: 'SentenceTransformer Embeddings',
    role: 'Dense semantic representation',
    output: 'Vectorized claim & evidence index',
    x: 43.2,
    y: 27.5,
    focusScale: 1.22,
    focusOriginX: 43,
    focusOriginY: 28,
  },
  {
    id: 'nli-engine',
    index: '03',
    shortLabel: 'Natural Language Inference',
    title: 'Natural Language Inference',
    subsystem: 'Dual-Axis Verification Core',
    summary:
      'Compares each claim directly against retrieved passages to classify logical relationships: support, contradiction, or insufficient context.',
    technology: 'DeBERTa-based NLI',
    role: 'Entailment & contradiction analysis',
    output: 'Structured stance signals',
    x: 56.5,
    y: 31.8,
    focusScale: 1.22,
    focusOriginX: 57,
    focusOriginY: 32,
  },
  {
    id: 'evidence-retrieval',
    index: '04',
    shortLabel: 'Evidence Retrieval',
    title: 'Evidence Retrieval',
    subsystem: 'Concentric Archive Ring',
    summary:
      'Indexes collected sources inside a vector database so retrieval-augmented generation stays anchored to inspectable, traceable evidence.',
    technology: 'ChromaDB · RAG Pipeline',
    role: 'Persistent semantic lookup',
    output: 'Grounded evidence passages',
    x: 48.8,
    y: 45.2,
    focusScale: 1.22,
    focusOriginX: 49,
    focusOriginY: 45,
  },
  {
    id: 'mcp-research',
    index: '05',
    shortLabel: 'MCP-Powered Research',
    title: 'MCP-Powered Research',
    subsystem: 'Articulated Probe Assembly',
    summary:
      'Dispatches structured external research and fact-checking calls through Model Context Protocol tooling to widen the evidentiary record.',
    technology: 'MCP Research & Fact-Checking Tools',
    role: 'External source discovery',
    output: 'Structured source dossiers',
    x: 61.0,
    y: 74.0,
    focusScale: 1.22,
    focusOriginX: 61,
    focusOriginY: 73,
  },
  {
    id: 'ai-reasoning',
    index: '06',
    shortLabel: 'AI Reasoning Core',
    title: 'AI Reasoning Core',
    subsystem: 'Central Synthesis Chassis',
    summary:
      'Coordinates multi-step investigation workflows and synthesizes collected signals into a confidence-based verdict with a downloadable report.',
    technology: 'LangGraph · Groq LLM Reasoning',
    role: 'Workflow orchestration & synthesis',
    output: 'Confidence verdict + report',
    x: 68.5,
    y: 53.5,
    focusScale: 1.22,
    focusOriginX: 69,
    focusOriginY: 54,
  },
];

export const EVIDENCE_TABS: EvidenceTab[] = [
  {
    id: 'retrieve',
    index: '01',
    label: 'Retrieve',
    kicker: 'Semantic grounding',
    title: 'Connect signals by meaning.',
    description:
      'Claims, URLs, and articles are embedded via SentenceTransformers, indexed in ChromaDB, and enriched through MCP-powered research so every inquiry begins with retrievable context.',
    telemetryLabel: 'CHROMADB / VECTOR RETRIEVAL ACTIVE',
    modeColor: '#7fd4ec',
    modules: ['SentenceTransformers', 'ChromaDB', 'MCP Research'],
  },
  {
    id: 'verify',
    index: '02',
    label: 'Verify',
    kicker: 'Multi-modal inspection',
    title: 'Test every layer of the claim.',
    description:
      'DeBERTa-based natural language inference evaluates whether gathered passages entail or contradict the statement, while image authenticity analysis and EasyOCR inspect visual evidence.',
    telemetryLabel: 'DEBERTA NLI / OPTICAL FORENSICS',
    modeColor: '#a8d8ea',
    modules: ['DeBERTa NLI', 'Image Authenticity', 'EasyOCR'],
  },
  {
    id: 'synthesize',
    index: '03',
    label: 'Synthesize',
    kicker: 'Traceable conclusion',
    title: 'Evidence converging to a verdict.',
    description:
      'LangGraph orchestrates each investigation step and Groq-powered LLM reasoning consolidates the structured evidence into a confidence-based verdict and downloadable report.',
    telemetryLabel: 'LANGGRAPH / REPORT SYNTHESIS',
    modeColor: '#c9e9f5',
    modules: ['LangGraph', 'Groq LLM', 'Downloadable Report'],
  },
];

export const TRANSMISSION_FRAMES: TransmissionFrame[] = [
  {
    index: '01 / 03',
    kicker: 'Investigation briefing / 001',
    lines: ['Information moves faster', 'than the context behind it.'],
    cta: 'Continue briefing',
  },
  {
    index: '02 / 03',
    kicker: 'Investigation briefing / 002',
    lines: ['Every claim, URL, and image', 'leaves a verifiable trace.'],
    cta: 'Continue briefing',
  },
  {
    index: '03 / 03',
    kicker: 'Investigation briefing / 003',
    lines: ['Replace assumption', 'with structured evidence.'],
    cta: 'Examine the system',
  },
];

export const ARCHIVE_PLATES: ArchivePlate[] = [
  {
    id: 'evidence-matrix',
    src: LANDING_ASSETS.archive01EvidenceMatrix,
    alt: 'Robotic optical scanner arm projecting a pale ice-blue scan plane across layered translucent evidence glass plates',
    cardLabel: '001 / Optical evidence matrix',
    caption: '001 — Layered photographic & textual claim extraction under optical scan alignment.',
    plateCode: 'PLATE VL-E01',
  },
  {
    id: 'optical-core',
    src: LANDING_ASSETS.archive02LensCore,
    alt: 'Extreme macro view of the obsidian titanium multi-element forensic optical lens array with ice-blue aperture ring',
    cardLabel: '002 / Primary optical core',
    caption: '002 — Multi-element sapphire lens assembly calibrated for authenticity & OCR inspection.',
    plateCode: 'PLATE VL-E02',
  },
];

export const CHAPTER_INDEX = [
  { id: 'examination', index: '01', label: 'Examination' },
  { id: 'evidence', index: '02', label: 'Intelligence' },
  { id: 'technology', index: '03', label: 'Technology' },
  { id: 'archive', index: '04', label: 'The archive' },
] as const;

export const EXAMINATION_PILLARS = [
  { index: '01', text: 'Claims, articles, URLs & images' },
  { index: '02', text: 'Traceable, evidence-first analysis' },
  { index: '03', text: 'Downloadable investigation reports' },
] as const;
