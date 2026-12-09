// Re-export the orchestration wire types from the shared lib/types module
// (single source of truth for the /api/orchestration response shape).
export type {
  OrchestrationDispatch,
  OrchestrationPayload,
} from '../lib/types';