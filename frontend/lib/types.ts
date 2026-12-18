export type Persona = "1.0" | "2.0";
export type ClassicBehaviourId =
  | "classic_gentleman"
  | "friendly_companion"
  | "professional_assistant"
  | "playful_companion"
  | "calm_mentor";
export interface ClassicBehaviourMeta {
  id: ClassicBehaviourId;
  name: string;
  description: string;
  icon: string;
  preview_text: string;
  voice: { rate: number; pitch: number };
}
export type CoreState = "IDLE" | "LISTENING" | "THINKING" | "PROCESSING" | "SEARCHING" | "READING_FILE"
  | "EXECUTING_TASK" | "SPEAKING" | "ACTIVATING" | "DEACTIVATING" | "ERROR" | "COMPLETED";
export interface Source { title: string; url: string; site: string; published: string | null }
export interface Message { id: string; role: "user" | "assistant"; content: string; created_at?: string;
  meta: { sources?: Source[]; documents?: { name: string; location: string }[]; model?: string; provider?: string; stopped?: boolean } }
export interface Conversation { id: string; persona: Persona; title: string; pinned: boolean; archived: boolean; updated_at: string }
export interface Run { state: CoreState; text: string; tools: { name: string; status: string }[]; notice?: string; error?: string }
export interface PersonaSettings { provider: string; model: string; temperature: number | null; max_tokens: number;
  fallback_provider: string; fallback_model: string; voice_name: string; rate: number; pitch: number }
export interface Settings { classic_behaviour: ClassicBehaviourId; classic_behaviours?: ClassicBehaviourMeta[];
  language: string; volume: number; autoplay: boolean; voice_engine: "browser" | "server";
  memory_enabled: boolean; memory_auto_save: boolean; web_enabled: boolean; cinematic: boolean; transition_seconds: number;
  reduced_motion: boolean; file_retention_days: number; personas: Record<Persona, PersonaSettings> }
