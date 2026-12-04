import type { ActiveLabResponse, ImportKind, LabSummary } from "../api/types";

export const LAB_NAME_PATTERN = /^[a-z][a-z0-9-]{1,31}$/;
export const MAX_IMPORT_BYTES = 20 * 1024 * 1024;
const CONFIG_EXTENSIONS = [".cfg", ".txt", ".conf"];

export function validateLabName(raw: string): string | null {
  const name = raw.trim();
  if (!name) {
    return "Lab name is required.";
  }
  if (!LAB_NAME_PATTERN.test(name)) {
    return "Use 2-32 lowercase letters, digits, or hyphens, starting with a letter.";
  }
  return null;
}

export interface ImportFormErrors {
  name?: string;
  files?: string;
}

export function validateImportForm(input: {
  name: string;
  kind: ImportKind;
  files: File[];
}): ImportFormErrors {
  const errors: ImportFormErrors = {};
  const nameError = validateLabName(input.name);
  if (nameError) {
    errors.name = nameError;
  }

  if (input.files.length === 0) {
    errors.files =
      input.kind === "pkt"
        ? "Select a .pkt file or a .zip archive containing one."
        : "Select one or more .cfg/.txt/.conf files or a .zip archive.";
    return errors;
  }

  const totalBytes = input.files.reduce((sum, file) => sum + file.size, 0);
  if (totalBytes > MAX_IMPORT_BYTES) {
    errors.files = "Selected files exceed the 20 MB limit.";
    return errors;
  }

  const isSingleZip =
    input.files.length === 1 && input.files[0]!.name.toLowerCase().endsWith(".zip");
  if (isSingleZip) {
    return errors;
  }

  if (input.kind === "pkt") {
    if (input.files.length !== 1 || !input.files[0]!.name.toLowerCase().endsWith(".pkt")) {
      errors.files = "Packet Tracer import requires a single .pkt file or a .zip archive.";
    }
    return errors;
  }

  const invalid = input.files.filter((file) => {
    const lower = file.name.toLowerCase();
    return !CONFIG_EXTENSIONS.some((ext) => lower.endsWith(ext));
  });
  if (invalid.length > 0) {
    errors.files = `Unsupported file type: ${invalid.map((f) => f.name).join(", ")}. Use .cfg, .txt, .conf, or .zip.`;
  }

  return errors;
}

export function shouldShowOnboarding(
  activeLab: ActiveLabResponse | null,
  dismissed: boolean,
): boolean {
  if (dismissed) {
    return false;
  }
  if (!activeLab) {
    return true;
  }
  return !activeLab.running;
}

export function formatLabSourceLabel(lab: Pick<LabSummary, "example" | "source">): string {
  if (lab.example || lab.source === "example") {
    return "Example";
  }
  if (lab.source === "imported") {
    return "Imported";
  }
  return "Custom";
}

export function splitLabsByCategory(labs: LabSummary[]): {
  examples: LabSummary[];
  userLabs: LabSummary[];
} {
  const examples: LabSummary[] = [];
  const userLabs: LabSummary[] = [];
  for (const lab of labs) {
    if (lab.example || lab.source === "example") {
      examples.push(lab);
    } else {
      userLabs.push(lab);
    }
  }
  return { examples, userLabs };
}
