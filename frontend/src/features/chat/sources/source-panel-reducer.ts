/**
 * Source Panel State Management
 * Centralized state management using useReducer pattern
 */

import type {
  SourcePanelUIState,
  SourcePanelAction,
} from '@/features/chat/sources/types'

// ============================================
// Initial State
// ============================================

export const createInitialSourcePanelState = (): SourcePanelUIState => ({
  expandedDocument: null,
  selectedChunk: null,
  clipboard: {
    id: null,
    timestamp: 0,
  },
})

// ============================================
// Reducer
// ============================================

export const sourcePanelReducer = (
  state: SourcePanelUIState,
  action: SourcePanelAction
): SourcePanelUIState => {
  switch (action.type) {
    case 'EXPAND_DOCUMENT':
      return {
        ...state,
        expandedDocument: action.payload,
        // Reset selected chunk when document changes
        selectedChunk: null,
      }

    case 'SELECT_CHUNK':
      return {
        ...state,
        selectedChunk: action.payload,
      }

    case 'COPY_TO_CLIPBOARD':
      return {
        ...state,
        clipboard: {
          id: action.payload.id,
          timestamp: action.payload.timestamp,
        },
      }

    default:
      return state
  }
}
