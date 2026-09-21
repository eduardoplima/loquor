import { PronunciationError } from "./api";
import { t } from "./i18n";

export function pronunciationErrorMessage(error: unknown): string {
  const messages: Record<string, string> = {
    models_unavailable: "Pronunciation models are unavailable. Check the local model installation.",
    invalid_duration: "Recordings must last between 0.25 and 300 seconds.",
    alignment_unavailable: "The transcript and word timings cannot safely split this recording.",
    processing_failed: "Pronunciation processing failed. The previous assessment has been preserved.",
  };
  if (error instanceof PronunciationError) return t(messages[error.code] ?? messages.processing_failed);
  return t("Could not reach the pronunciation service. Check the server and try again.");
}
