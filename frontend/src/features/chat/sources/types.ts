/**
 * Source Panel Types and Interfaces
 * Defines all data structures for the source panel component system
 */


// ============================================
// Core Source Data Types
// ============================================

/** Where a citation sits on a PDF page, in PDF points (origin top-left). */
export interface CitationBox {
  page: number;
  bbox: [number, number, number, number];
}

export interface SourceChunk {
  id: string;
  snippet: string;
  page?: number;
  score: number;
  boxes?: CitationBox[];
}

export interface Source {
  id: string;
  document_id: string | null;
  title: string;
  type: SupportedFileType;
  snippet: string;
  page?: number;
  score: number;
}

// ============================================
// Grouped Source Types
// ============================================

export interface GroupedSource {
  document_id: string | null;
  title: string;
  type: SupportedFileType;
  maxScore: number;
  chunks: SourceChunk[];
}

// ============================================
// UI State Types
// ============================================

export type SupportedFileType = "pdf" | "docx" | "web";

export interface SourcePanelUIState {
  expandedDocument: string | null;
  selectedChunk: string | null;
  clipboard: {
    id: string | null;
    timestamp: number;
  };
}

export interface SourceCardProps {
  group: GroupedSource;
  index: number;
  isSelected: boolean;
  activeSourceId?: string | null;
  onExpand: (key: string) => void;
  onPreview: (documentId: string, filename: string) => void;
}

// ============================================
// Action Types for State Management
// ============================================

export type SourcePanelAction =
  | { type: "EXPAND_DOCUMENT"; payload: string | null }
  | { type: "SELECT_CHUNK"; payload: string | null }
  | { type: "COPY_TO_CLIPBOARD"; payload: { id: string; timestamp: number } };
